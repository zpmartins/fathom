"""Plugins (core/plugins.py): enable and disable write and take out MCP
servers, approval rules, agents and config; CLI and web. Offline: no MCP
server is started."""

# ruff: noqa: F811
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from test_mcp_agents import fathom_env as base_env  # noqa: F401
from typer.testing import CliRunner

from fathom.cli.app import app
from fathom.core import plugins
from fathom.core.config import load_config
from fathom.core.policy import load_policy
from fathom.core.secrets import Secrets
from fathom.core.settings import save_mcp_server, user_agents_dir
from fathom.web.app import create_app

TOKEN = "test-token-123456"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def env(base_env):
    for name in ("talk", "tracker", "docs"):
        save_mcp_server(base_env.home, name, {"command": "x"}, create=True)
    return base_env


@pytest.fixture
def own(env, tmp_path, monkeypatch):
    """A plugin that brings its own MCP server, settings and secrets."""
    root = tmp_path / "plugins"
    (root / "desk" / "agents").mkdir(parents=True)
    (root / "desk" / "plugin.yaml").write_text(
        """title: Desk
description: A service desk.
settings:
  url: {help: Its address}
  second_url: {help: Another, optional: true}
secrets:
  DESK_TOKEN: {help: Its token}
  SECOND_TOKEN: {help: Another, optional: true}
servers:
  desk:
    command: uvx
    args: [desk-mcp]
    env: {URL: "{{url}}", TOKEN: "${DESK_TOKEN}", URL2: "{{second_url}}", TOKEN2: "${SECOND_TOKEN}"}
rules:
  - {source: "mcp:desk", tool: "*get*", decision: allow}
agents: [desk]
"""
    )
    (root / "desk" / "agents" / "desk.yaml").write_text(
        "name: desk\ndescription: d\ntools: ['mcp:desk']\nprompt: p\n"
    )
    monkeypatch.setattr(plugins, "_root", lambda: root)
    return env


def servers(env) -> dict:
    return json.loads((env.home / "mcp.json").read_text())["mcpServers"]


def rules(env) -> list[tuple]:
    from fathom.core.policy_edit import _path

    _path(env.home)  # the shipped defaults, as a new home gets them
    return [
        (r.source, r.tool, r.decision)
        for r in load_policy(env.home / "approvals.yaml").rules
    ]


def test_every_shipped_plugin_is_valid():
    found = plugins.available()
    assert set(found) == {"chat", "code", "work-tracker"}
    for p in found.values():
        assert p.title and p.description and p.agents
        assert not p.servers  # the owner's own MCP servers do the work
        values = dict.fromkeys(p.settings, "srv")
        for r in plugins._filled_rules(p, values):
            assert r["source"] == "mcp:srv"
        for agent in p.agents:
            data, prompt = plugins._agent_files(p, agent, values)
            assert data["name"] == agent and prompt.strip()
            assert "{{" not in prompt + data["description"] + "".join(data["tools"])
        # deleting is never allowed without asking
        assert not [
            r for r in p.rules if "delete" in r["tool"] and r["decision"] == "allow"
        ]


def test_nothing_names_an_outside_service():
    """ADR-0018: the shipped code, agents and screens name no work platform.
    Only the upgrade from 0.1.0 still knows the old names."""
    names = re.compile(
        r"jira|confluence|atlassian|microsoft|office.?365|outlook|sharepoint"
        r"|onedrive|ms teams|gmail",
        re.IGNORECASE,
    )
    root = Path(__file__).resolve().parent.parent
    upgrade = {"src/fathom/core/upgrade.py", "src/fathom/resources/upgrade/from-0.1.0.yaml"}
    found = []
    for folder, kinds in (("src/fathom", (".py", ".yaml", ".md", ".json")), ("web/src", (".ts", ".tsx", ".css"))):
        for p in sorted((root / folder).rglob("*")):
            rel = p.relative_to(root).as_posix()
            if p.suffix not in kinds or rel in upgrade or "/static/" in rel or "/test/" in rel:
                continue
            if m := names.search(p.read_text(encoding="utf-8")):
                found.append(f"{rel}: {m[0]}")
    assert found == []


def test_enable_change_and_disable(env):
    before = rules(env)
    out = plugins.enable(env.home, "chat", {"server": "talk"})
    assert out["servers"] == [] and out["agents"] == ["chat"] and out["rules"] == 3
    assert ("mcp:talk", "*delete*|*remove*", "deny") in rules(env)
    agent = user_agents_dir(env.home) / "chat"
    assert yaml.safe_load((agent / "agent.yaml").read_text())["tools"][-1] == "mcp:talk"
    assert "`talk` MCP server" in (agent / "prompt.md").read_text()
    assert load_config(env.home).plugins == {"chat": {"server": "talk"}}

    # another server: the rules and the agent follow it
    plugins.enable(env.home, "chat", {"server": "docs"})
    assert "mcp:docs" in (agent / "agent.yaml").read_text()
    sources = {r[0] for r in rules(env)}
    assert "mcp:docs" in sources and "mcp:talk" not in sources

    assert plugins.disable(env.home, "chat")["agents"] == ["chat"]
    assert set(servers(env)) == {"talk", "tracker", "docs"}  # yours stay
    assert not agent.exists() and load_config(env.home).plugins == {}
    assert rules(env) == before
    with pytest.raises(plugins.PluginError, match="not on"):
        plugins.disable(env.home, "chat")


def test_an_empty_setting_leaves_its_rules_and_tools_out(env):
    with pytest.raises(plugins.PluginError, match="needs issues"):
        plugins.enable(env.home, "work-tracker")
    with pytest.raises(plugins.PluginError, match="no MCP server named 'nope'"):
        plugins.enable(env.home, "work-tracker", {"issues": "nope"})
    path = user_agents_dir(env.home, create=True) / "work-tracker" / "agent.yaml"

    def tools() -> list[str]:
        return [t for t in yaml.safe_load(path.read_text())["tools"] if "mcp" in t]

    assert plugins.enable(env.home, "work-tracker", {"issues": "tracker"})["rules"] == 3
    assert tools() == ["mcp:tracker"]
    # one server for both: each rule and tool once
    both = {"issues": "tracker", "wiki": "tracker"}
    assert plugins.enable(env.home, "work-tracker", both)["rules"] == 3
    assert tools() == ["mcp:tracker"]
    two = {"issues": "tracker", "wiki": "docs"}
    assert plugins.enable(env.home, "work-tracker", two)["rules"] == 6
    assert tools() == ["mcp:tracker", "mcp:docs"]


def test_a_plugin_with_its_own_server_and_secrets(own):
    with pytest.raises(plugins.PluginError, match="needs url"):
        plugins.enable(own.home, "desk")
    with pytest.raises(plugins.PluginError, match="no setting"):
        plugins.enable(own.home, "desk", {"colour": "red"})
    with pytest.raises(plugins.PluginError, match="no secret"):
        plugins.enable(own.home, "desk", {"url": "https://d"}, {"NOPE": "x"})
    out = plugins.enable(
        own.home, "desk", {"url": "https://d"}, {"DESK_TOKEN": "tok-123456789"}
    )
    assert out["missing_secrets"] == [] and out["servers"] == ["desk"]
    # what is optional and not given is left out
    assert servers(own)["desk"]["env"] == {"URL": "https://d", "TOKEN": "${DESK_TOKEN}"}
    plugins.disable(own.home, "desk")
    assert "desk" not in servers(own)
    assert Secrets(own.home).get("DESK_TOKEN") == "tok-123456789"  # secrets stay


def test_hand_made_server_or_agent_is_not_replaced_unless_asked(own):
    save_mcp_server(own.home, "desk", {"command": "mine"}, create=True)
    with pytest.raises(plugins.PluginError, match="already exists in mcp.json"):
        plugins.enable(own.home, "desk", {"url": "u"})
    assert servers(own)["desk"]["command"] == "mine"  # nothing half-done
    agent = user_agents_dir(own.home, create=True) / "desk"
    agent.mkdir(parents=True)
    (agent / "agent.yaml").write_text("name: desk\n")
    plugins.enable(own.home, "desk", {"url": "u"}, replace=True)
    assert servers(own)["desk"]["command"] == "uvx"
    # a hand-made agent of the same name is never removed by disable
    (agent / plugins.MARKER).unlink()
    plugins.disable(own.home, "desk")
    assert agent.exists()
    with pytest.raises(plugins.PluginError, match="agent named 'desk'"):
        plugins.enable(own.home, "desk", {"url": "u"})


def test_unknown_plugin(env):
    with pytest.raises(plugins.PluginError, match="no plugin named"):
        plugins.enable(env.home, "slack")


def test_cli(env):
    run = CliRunner().invoke
    r = run(app, ["plugins", "list"])
    assert r.exit_code == 0 and "off  work-tracker" in r.output
    r = run(app, ["plugins", "show", "chat"])
    assert r.exit_code == 0 and "Setting server" in r.output
    r = run(app, ["plugins", "enable", "chat", "--set", "server=talk"])
    assert r.exit_code == 0, r.output
    assert "chat is on: 3 approval rules; agents chat." in r.output
    assert "on   chat" in run(app, ["plugins", "list"]).output
    assert run(app, ["plugins", "enable", "chat", "--set", "nokey"]).exit_code != 0
    r = run(app, ["plugins", "disable", "chat"])
    assert r.exit_code == 0 and "agents chat" in r.output


def test_cli_missing_secret(own):
    r = CliRunner().invoke(app, ["plugins", "enable", "desk", "--set", "url=u"])
    assert r.exit_code == 0 and "fathom secret set DESK_TOKEN" in r.output
    r = CliRunner().invoke(app, ["plugins", "list"])
    assert "missing secrets: DESK_TOKEN" in r.output


def test_web(env):
    with TestClient(create_app(env.home, TOKEN)) as c:
        c.headers.update(AUTH)
        data = c.get("/api/settings/plugins").json()["plugins"]
        assert {p["name"] for p in data} == {"chat", "code", "work-tracker"}
        url = "/api/settings/plugins/chat"
        assert c.post(url, json={"settings": {"server": "talk"}}).status_code == 200
        assert c.post(url, json={"settings": {"server": "nope"}}).status_code == 422
        assert c.post("/api/settings/plugins/nope", json={}).status_code == 422
        assert c.post("/api/settings/plugins/x", json={"colour": 1}).status_code == 422
        assert c.delete(url).status_code == 200
        assert c.delete(url).status_code == 422
