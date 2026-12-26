"""Dummy mode: Fathom runs with no model profile, no key and no MCP server.
Offline by construction: the dummy model and embeddings never use the network."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool
from typer.testing import CliRunner

from fathom.cli.app import app
from fathom.core import doctor, dummy, models
from fathom.core.config import check_config, load_config
from fathom.core.mcp_config import McpServerCfg
from fathom.core.mcp_hub import McpHub
from fathom.core.secrets import Secrets
from fathom.core.vault import Vault
from fathom.web.app import create_app

runner = CliRunner()
TOKEN = "dummy-token-1234567"


@pytest.fixture
def home(tmp_path, monkeypatch):
    # restored at teardown, whatever a --dummy flag sets meanwhile
    monkeypatch.setenv(dummy.ENV, "0")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    h = tmp_path / "home"
    h.mkdir(mode=0o700)
    vault = tmp_path / "vault"
    Vault(vault).init()
    # no model profile at all, as before any model is set up
    (h / "config.yaml").write_text(f"vault: {vault}\nmodels: {{}}\n", encoding="utf-8")
    monkeypatch.setenv("FATHOM_HOME", str(h))
    return h


@tool
def lookup(query: str) -> str:
    """Look something up."""
    return f"found {query}"


def test_enabled_reads_the_environment(monkeypatch):
    for value, on in (
        ("1", True),
        ("true", True),
        ("yes", True),
        ("0", False),
        ("", False),
    ):
        monkeypatch.setenv(dummy.ENV, value)
        assert dummy.enabled() is on


def test_placeholder_reply_names_the_tools():
    m = dummy.DummyChatModel().bind_tools([lookup])
    out = m.invoke([HumanMessage("what is new?")])
    assert out.content.startswith("(dummy)")
    assert "what is new?" in out.content and "lookup" in out.content
    assert not out.tool_calls


def test_call_line_asks_for_that_tool_then_reports_its_answer():
    m = dummy.DummyChatModel().bind_tools([lookup])
    out = m.invoke([HumanMessage('please\ncall lookup {"query": "atlas"}')])
    assert out.tool_calls[0]["name"] == "lookup"
    assert out.tool_calls[0]["args"] == {"query": "atlas"}
    done = m.invoke(
        [
            HumanMessage("x"),
            out,
            ToolMessage(
                "found atlas", tool_call_id=out.tool_calls[0]["id"], name="lookup"
            ),
        ]
    )
    assert isinstance(done, AIMessage) and "found atlas" in done.content
    assert not done.tool_calls  # never loops


def test_unknown_tool_or_bad_json_is_a_plain_reply():
    m = dummy.DummyChatModel().bind_tools([lookup])
    assert not m.invoke([HumanMessage("call nosuch {}")]).tool_calls
    bad = m.invoke([HumanMessage("call lookup {oops}")])
    assert not bad.tool_calls and "not JSON" in bad.content


def test_dummy_embeddings_are_stable_and_close_for_same_words():
    e = dummy.DummyEmbeddings()
    a, b, c = e.embed_documents(["budget cut", "budget cut", "hiring plan"])
    assert a == b and a != c
    assert abs(sum(x * x for x in a) - 1) < 1e-9


def test_config_needs_no_model_in_dummy_mode(home, monkeypatch):
    assert check_config(home)  # "no model profiles defined"
    monkeypatch.setenv(dummy.ENV, "1")
    assert check_config(home) == []
    cfg = load_config(home)
    assert isinstance(
        models.chat_model_for(cfg, "main", Secrets(home), home), dummy.DummyChatModel
    )
    monkeypatch.setattr(models, "EMBEDDINGS_OVERRIDE", None)
    emb, model_id = models.embeddings_for(cfg, Secrets(home))
    assert isinstance(emb, dummy.DummyEmbeddings) and model_id == "dummy"


def test_mcp_servers_are_not_started(monkeypatch):
    monkeypatch.setenv(dummy.ENV, "1")
    hub = McpHub({"tracker": McpServerCfg(command="no-such-binary")}, Secrets(".nowhere"))
    try:
        assert hub.tools("tracker") == []
        assert "dummy mode" in hub.errors["tracker"]
    finally:
        hub.close()


def test_cli_ask_answers_with_no_model_and_no_key(home):
    result = runner.invoke(app, ["--dummy", "ask", "what is here?"])
    assert result.exit_code == 0, result.output
    assert "(dummy)" in result.output


def test_cli_ask_can_drive_a_tool(home):
    result = runner.invoke(app, ["--dummy", "ask", 'call ls {"path": "/vault/wiki"}'])
    assert result.exit_code == 0, result.output
    assert (
        "The tool ls answered" in result.output
        and "/vault/wiki/index.md" in result.output
    )


def test_doctor_and_first_run_know_dummy_mode(home, monkeypatch):
    monkeypatch.setenv(dummy.ENV, "1")
    checks = doctor.run_checks(home)
    ids = {c.id for c in checks}
    assert "dummy" in ids and not any(i.startswith("model:") for i in ids)
    s = doctor.summary(checks)
    assert s["ready"] and s["dummy"]
    result = runner.invoke(app, ["first-run"])
    assert result.exit_code == 1 and "Dummy mode is on" in result.output


def test_web_health_reports_dummy_mode(home, monkeypatch):
    monkeypatch.setenv(dummy.ENV, "1")
    with TestClient(create_app(home, TOKEN)) as client:
        r = client.get("/api/health", headers={"Authorization": f"Bearer {TOKEN}"})
    assert r.json() == {"ok": True, "dummy": True, "model_ready": True}
