"""Choosing models: profiles, the default, one per agent, plugins. Offline."""

# ruff: noqa: F811
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from test_mcp_agents import fathom_env as base_env  # noqa: F401
from typer.testing import CliRunner

from fathom.cli.app import app as cli
from fathom.core import plugins
from fathom.core import settings as st
from fathom.core.config import load_config
from fathom.core.factory import agent_search_path
from fathom.core.registry import discover_agents
from fathom.web.app import create_app

TOKEN = "test-token-123456"
SECRET = "s3cr3t-value-98765"


@pytest.fixture
def env(base_env):
    return base_env


@pytest.fixture
def client(env):
    with TestClient(create_app(env.home, TOKEN)) as c:
        c.headers.update({"Authorization": f"Bearer {TOKEN}"})
        yield c


def profiles(client) -> dict:
    return {m["name"]: m for m in client.get("/api/settings/models").json()["models"]}


def add_fast(client) -> None:
    r = client.post(
        "/api/settings/models",
        json={"name": "fast", "provider": "anthropic", "model": "claude-haiku-5-5"},
    )
    assert r.status_code == 200, r.text


def test_add_edit_and_remove_a_profile(env, client):
    add_fast(client)
    fast = profiles(client)["fast"]
    assert fast["model"] == "claude-haiku-5-5" and fast["kind"] == "chat"
    assert fast["key_env"] == "ANTHROPIC_API_KEY" and fast["used_by"] == []
    assert (
        "fast: {provider: anthropic, model: claude-haiku-5-5}"
        in (env.home / "config.yaml").read_text()
    )
    assert "providers" in client.get("/api/settings/models").json()

    # a second one of the same name, a bad name, a key in place of its name
    again = {"name": "fast", "provider": "anthropic", "model": "y"}
    assert client.post("/api/settings/models", json=again).status_code == 422
    bad = {"name": "Fast!", "provider": "anthropic", "model": "y"}
    assert client.post("/api/settings/models", json=bad).status_code == 422
    r = client.put(
        "/api/settings/models/fast",
        json={"provider": "anthropic", "model": "y", "api_key_env": "sk-ant 123"},
    )
    assert r.status_code == 422 and "NAME" in r.json()["detail"]

    # an OpenAI-compatible server needs an address
    local = {"name": "local", "provider": "openai-compatible", "model": "qwen3:32b"}
    r = client.post("/api/settings/models", json=local)
    assert r.status_code == 422 and "base_url" in r.json()["detail"]
    local["base_url"] = "http://localhost:11434/v1"
    local["api_key_env"] = "OLLAMA_KEY"
    assert client.post("/api/settings/models", json=local).status_code == 200
    assert profiles(client)["local"]["key_env"] == "OLLAMA_KEY"

    # editing keeps the price
    client.put("/api/settings/models/fast/price", json={"input": 1, "output": 5})
    r = client.put(
        "/api/settings/models/fast",
        json={"provider": "anthropic", "model": "claude-haiku-6"},
    )
    assert r.status_code == 200, r.text
    fast = profiles(client)["fast"]
    assert fast["model"] == "claude-haiku-6" and fast["price"]["input"] == 1

    assert client.delete("/api/settings/models/local").status_code == 200
    assert "local" not in profiles(client)
    assert client.delete("/api/settings/models/local").status_code == 422
    assert (
        client.put(
            "/api/settings/models/nope", json={"provider": "anthropic", "model": "x"}
        ).status_code
        == 422
    )


def test_editing_keeps_the_comments_in_config_yaml(env):
    path = env.home / "config.yaml"
    path.write_text(
        path.read_text().replace(
            "  main: {provider: anthropic, model: x}",
            "  main: {provider: anthropic, model: x}   # the big one",
        )
    )
    st.save_model_profile(env.home, "main", {"provider": "anthropic", "model": "z"})
    text = path.read_text()
    assert "# the big one" in text and "model: z" in text


def test_choose_a_model_per_agent_and_the_default(env, client):
    add_fast(client)
    r = client.put("/api/settings/agents/librarian", json={"model": "fast"})
    assert r.status_code == 200 and r.json()["model"] == "fast"
    cfg = load_config(env.home)
    found = {
        a.name: a for a in discover_agents(agent_search_path(cfg, env.home)).agents
    }
    assert found["librarian"].model == "fast"
    assert profiles(client)["fast"]["used_by"] == ["agent librarian"]
    assert profiles(client)["main"]["used_by"] == ["default"]

    # in use: neither removed nor turned into an embedding model
    r = client.delete("/api/settings/models/fast")
    assert r.status_code == 422 and "agent librarian" in r.json()["detail"]
    r = client.put(
        "/api/settings/models/fast",
        json={"provider": "anthropic", "model": "e", "kind": "embedding"},
    )
    assert r.status_code == 422

    # the default
    r = client.put("/api/settings/default-model", json={"name": "fast"})
    assert r.status_code == 200, r.text
    assert load_config(env.home).orchestrator.model == "fast"
    assert {m["name"]: m["default"] for m in r.json()["models"]} == {
        "fast": True,
        "main": False,
    }
    assert client.get("/api/settings/agents").json()["default_model"] == "fast"
    assert (
        client.put("/api/settings/default-model", json={"name": "nope"}).status_code
        == 422
    )

    # back to the default
    r = client.put("/api/settings/agents/librarian", json={"model": None})
    assert r.json()["model"] is None
    assert client.delete("/api/settings/models/main").status_code == 200


def test_embedding_profiles_stay_out_of_chat(env, client):
    r = client.post(
        "/api/settings/models",
        json={
            "name": "embedding",
            "provider": "openai-compatible",
            "base_url": "http://localhost:11434/v1",
            "model": "nomic-embed-text",
            "kind": "embedding",
        },
    )
    assert r.status_code == 200, r.text
    assert profiles(client)["embedding"]["used_by"] == ["search"]
    r = client.put("/api/settings/agents/librarian", json={"model": "embedding"})
    assert r.status_code == 422 and "chat model" in r.json()["detail"]
    r = client.post("/api/settings/agents", json={"name": "emb", "model": "embedding"})
    assert r.status_code == 422
    r = client.put("/api/settings/default-model", json={"name": "embedding"})
    assert r.status_code == 422
    # search needs it as an embedding model
    r = client.put(
        "/api/settings/models/embedding",
        json={"provider": "openai", "model": "gpt-x", "kind": "chat"},
    )
    assert r.status_code == 422 and "search" in r.json()["detail"]
    assert client.delete("/api/settings/models/embedding").status_code == 422


def test_a_masked_value_in_a_profile_is_kept(env, client):
    client.post("/api/secrets", json={"name": "PROXY_TOKEN", "value": SECRET})
    st.save_model_profile(
        env.home,
        "gw",
        {
            "provider": "openai-compatible",
            "model": "m",
            "base_url": f"https://gw.example/{SECRET}/v1",
        },
        create=True,
    )
    shown = profiles(client)["gw"]
    assert SECRET not in shown["base_url"]
    r = client.put(
        "/api/settings/models/gw",
        json={
            "provider": "openai-compatible",
            "model": "m2",
            "base_url": shown["base_url"],
        },
    )
    assert r.status_code == 200, r.text
    assert (
        load_config(env.home).models["gw"].base_url == f"https://gw.example/{SECRET}/v1"
    )


def test_plugin_agents_keep_their_model_when_enabled_again(env):
    st.save_model_profile(
        env.home, "fast", {"provider": "anthropic", "model": "h"}, create=True
    )
    st.save_mcp_server(env.home, "talk", {"command": "x"}, create=True)
    plugins.enable(env.home, "chat", {"server": "talk"})
    st.save_agent(env.home, "chat", {"model": "fast"})
    plugins.enable(env.home, "chat", {"server": "talk"})  # new settings, an update
    agent = (st.user_agents_dir(env.home) / "chat" / "agent.yaml").read_text()
    assert "model: fast" in agent
    # a profile that has gone is not kept
    st.save_agent(env.home, "chat", {"model": None})
    path = st.user_agents_dir(env.home) / "chat" / "agent.yaml"
    path.write_text(path.read_text() + "model: gone\n")
    plugins.enable(env.home, "chat", {"server": "talk"})
    assert "model:" not in path.read_text()


def test_cli_models_default_and_agent_model(env):
    runner = CliRunner()
    st.save_model_profile(
        env.home, "fast", {"provider": "anthropic", "model": "h"}, create=True
    )
    r = runner.invoke(cli, ["agents", "model", "librarian", "fast"])
    assert r.exit_code == 0, r.output
    assert "librarian now uses fast" in r.output
    assert runner.invoke(cli, ["agents", "model", "librarian"]).output.strip() == "fast"
    r = runner.invoke(cli, ["config", "models"])
    assert r.exit_code == 0 and "agent librarian" in r.output
    r = runner.invoke(cli, ["config", "default-model", "fast"])
    assert r.exit_code == 0 and load_config(env.home).orchestrator.model == "fast"
    assert runner.invoke(cli, ["config", "default-model"]).output.strip() == "fast"
    r = runner.invoke(cli, ["agents", "model", "librarian", "default"])
    assert "the default (fast)" in r.output
    r = runner.invoke(cli, ["agents", "model", "librarian", "nope"])
    assert r.exit_code == 1 and "unknown model profile" in r.output
    r = runner.invoke(cli, ["agents", "model", "nobody", "fast"])
    assert r.exit_code == 1
