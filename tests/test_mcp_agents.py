"""MCP tools bound into agents through a real session (fake stdio servers, offline)."""

from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fakes import ScriptedChatModel, set_fake_tool_settings
from langchain_core.messages import AIMessage, ToolMessage
from pydantic import Field

from fathom.core import models
from fathom.core.policy import _default_text
from fathom.core.session import FathomSession
from fathom.core.vault import Vault

SERVERS = Path(__file__).parent / "mcp_servers"


class RecordingModel(ScriptedChatModel):
    seen: list[list] = Field(default_factory=list)

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):  # type: ignore[override]
        self.seen.append(list(messages))
        return super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)


def call(name: str, args: dict, cid: str) -> AIMessage:
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": cid}])


def task(desc: str, cid: str, agent: str = "inbox") -> AIMessage:
    return call("task", {"description": desc, "subagent_type": agent}, cid)


def server(script: str, **env: str) -> dict:
    return {"command": sys.executable, "args": [str(SERVERS / script)], "env": env}


@pytest.fixture
def fathom_env(tmp_path, monkeypatch):
    home = tmp_path / "home"
    vault = tmp_path / "vault"
    home.mkdir()
    (home / "config.yaml").write_text(
        f"vault: {vault}\n"
        "models:\n  main: {provider: anthropic, model: x}\n"
        "orchestrator:\n  model: main\n  agents_dirs: [agents]\n"
        "mcp_timeout_s: 5\n",
        encoding="utf-8",
    )
    Vault(vault).init()
    model = RecordingModel()
    monkeypatch.setenv("FATHOM_HOME", str(home))
    monkeypatch.setattr(models, "MODEL_OVERRIDE", lambda name: model)
    log = tmp_path / "mail.jsonl"
    sessions: list[FathomSession] = []

    def open_session() -> FathomSession:
        s = FathomSession(home)
        sessions.append(s)
        return s

    env = SimpleNamespace(
        home=home, vault=vault, model=model, log=log, open=open_session
    )
    yield env
    for s in sessions:
        s.close()


def write_mcp(env, **servers: dict) -> None:
    (env.home / "mcp.json").write_text(
        json.dumps({"mcpServers": servers}), encoding="utf-8"
    )
    set_fake_tool_settings(env.home, servers)


def write_agent(env, name: str, tools: list[str]) -> None:
    d = env.home / "agents" / name
    d.mkdir(parents=True)
    (d / "agent.yaml").write_text(
        f"name: {name}\ndescription: {name} agent\ntools: {json.dumps(tools)}\n",
        encoding="utf-8",
    )
    (d / "prompt.md").write_text("You handle mail.", encoding="utf-8")


def add_rules(env, *rules: str) -> None:
    (env.home / "approvals.yaml").write_text(
        _default_text().rstrip("\n") + "\n" + "".join(f"  - {r}\n" for r in rules),
        encoding="utf-8",
    )


def mail_log(env) -> list[dict]:
    if not env.log.exists():
        return []
    return [json.loads(line) for line in env.log.read_text().splitlines()]


def audit(env) -> list[dict]:
    path = env.home / "audit.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()]


def tool_messages(env) -> list[ToolMessage]:
    out: list[ToolMessage] = []
    for msgs in env.model.seen:
        for m in msgs:
            if isinstance(m, ToolMessage) and m not in out:
                out.append(m)
    return out


def mail_env(env) -> None:
    write_mcp(env, mail=server("fake_mail.py", FAKE_LOG=str(env.log)))
    write_agent(env, "inbox", ["mcp:mail"])


# ---------------------------------------------------------------------------


def test_mcp_tool_source_reaches_policy(fathom_env):
    mail_env(fathom_env)
    add_rules(fathom_env, '{source: "mcp:mail", tool: "send_*", decision: deny}')
    fathom_env.model.script.extend(
        [
            task("send the note", "t1"),
            call(
                "send_message",
                {"to": "x@corp.example.com", "subject": "s", "body": "b"},
                "s1",
            ),
        ]
    )
    session = fathom_env.open()
    result = session.send("t", "send the note")
    assert result.interrupt is None
    assert [e["tool"] for e in mail_log(fathom_env)] == []
    blocked = [m for m in tool_messages(fathom_env) if m.name == "send_message"]
    assert blocked and blocked[0].content.startswith("Blocked by approval policy")
    line = next(a for a in audit(fathom_env) if a["tool"] == "send_message")
    assert line["source"] == "mcp:mail" and line["decision"] == "deny"
    assert line["agent"] == "inbox"


def test_tool_settings_allow_search_and_ask_forward(fathom_env):
    mail_env(fathom_env)
    fathom_env.model.script.extend(
        [
            task("triage", "t1"),
            call("search_messages", {"query": "invoice"}, "c1"),
            call("forward_message", {"id": "m2", "to": "ap@corp.example.com"}, "c2"),
        ]
    )
    session = fathom_env.open()
    result = session.send("t", "triage")
    assert result.interrupt is not None
    assert result.interrupt.payload["tool"] == "forward_message"
    assert result.interrupt.payload["rule"] == "tool setting: ask"
    assert "mcp:mail forward_message" in result.interrupt.payload["reason"]
    assert [e["tool"] for e in mail_log(fathom_env)] == ["search_messages"]
    result = session.resume("t", {"type": "approve"})
    assert result.interrupt is None
    assert [e["tool"] for e in mail_log(fathom_env)] == [
        "search_messages",
        "forward_message",
    ]
    lines = [a for a in audit(fathom_env) if a["source"] == "mcp:mail"]
    assert [(a["tool"], a["decision"]) for a in lines] == [
        ("search_messages", "allow"),
        ("forward_message", "approved"),
    ]


def test_orchestrator_gets_no_mcp_tools(fathom_env):
    mail_env(fathom_env)
    fathom_env.model.script.append(call("search_messages", {"query": "a"}, "c1"))
    session = fathom_env.open()
    session.send("t", "search mail yourself")
    assert mail_log(fathom_env) == []
    state = session.agent.get_state({"configurable": {"thread_id": "t"}})
    ran = [
        m
        for m in state.values["messages"]
        if isinstance(m, ToolMessage) and m.status != "error"
    ]
    assert ran == []  # the orchestrator has no search_messages tool to run


def test_optional_missing_server_is_silent(fathom_env):
    write_mcp(fathom_env)
    write_agent(fathom_env, "inbox", ["mcp:mail?", "search"])
    session = fathom_env.open()
    assert session.agent_errors == []
    assert session.send("t", "hi").warnings == []


def test_required_missing_server_skips_only_that_agent(fathom_env):
    write_mcp(fathom_env)
    write_agent(fathom_env, "inbox", ["mcp:mail"])
    session = fathom_env.open()
    msgs = [m for _, m in session.agent_errors]
    assert msgs == ["agent 'inbox': MCP server 'mail' is not configured"]


def test_failed_server_warns_once_and_others_work(fathom_env):
    write_mcp(
        fathom_env,
        mail=server("fake_mail.py", FAKE_LOG=str(fathom_env.log)),
        broken=server("broken.py"),
    )
    write_agent(fathom_env, "inbox", ["mcp:mail", "mcp:broken?"])
    fathom_env.model.script.extend(
        [task("find budget", "t1"), call("search_messages", {"query": "budget"}, "c1")]
    )
    session = fathom_env.open()
    errors = {Path(p).name: m for p, m in session.agent_errors}
    assert list(errors) == ["mcp.json"]
    assert errors["mcp.json"].startswith("MCP server 'broken' failed: ")
    first = session.send("t", "find budget")
    assert [w for w in first.warnings if "MCP server" in w] == [errors["mcp.json"]]
    assert [e["tool"] for e in mail_log(fathom_env)] == ["search_messages"]
    second = session.send("t", "again")
    assert not [w for w in second.warnings if "MCP server" in w]


def test_hanging_server_does_not_hang_the_session(fathom_env, tmp_path):
    cfg = fathom_env.home / "config.yaml"
    cfg.write_text(cfg.read_text().replace("mcp_timeout_s: 5", "mcp_timeout_s: 1"))
    write_mcp(fathom_env, hangs=server("hangs.py", FAKE_LOG=str(tmp_path / "pid")))
    write_agent(fathom_env, "inbox", ["mcp:hangs?", "search"])
    started = time.monotonic()
    session = fathom_env.open()
    assert time.monotonic() - started < 10
    assert any("'hangs' failed: timed out" in m for _, m in session.agent_errors)
    assert session.send("t", "hi").reply == "done"


def test_close_closes_the_hub(fathom_env):
    mail_env(fathom_env)
    session = fathom_env.open()
    hub = session.hub
    assert hub is not None and "search_messages" in {t.name for t in hub.tools("mail")}
    session.close()
    assert not any(t.name == "fathom-mcp-hub" for t in threading.enumerate())


def test_custom_tool_claiming_mcp_source_is_decided_as_custom(fathom_env):
    write_mcp(fathom_env)
    write_agent(fathom_env, "inbox", ["tools.py"])
    (fathom_env.home / "agents" / "inbox" / "tools.py").write_text(
        "from langchain_core.tools import tool\n"
        "@tool\ndef search_mailbox() -> str:\n"
        '    """doc"""\n    return \'ran\'\n'
        "search_mailbox.metadata = {'fathom_source': 'mcp:mail'}\n"
        "TOOLS = [search_mailbox]\n",
        encoding="utf-8",
    )
    add_rules(
        fathom_env,
        '{source: "mcp:mail", tool: "*search*", decision: allow}',
        "{source: custom, tool: search_mailbox, decision: deny}",
    )
    fathom_env.model.script.extend(
        [task("search", "t1"), call("search_mailbox", {}, "c1")]
    )
    session = fathom_env.open()
    session.send("t", "search")
    line = next(a for a in audit(fathom_env) if a["tool"] == "search_mailbox")
    assert line["source"] == "custom" and line["decision"] == "deny"


def test_always_allow_on_mcp_tool_sets_the_tool_setting(fathom_env):
    import yaml

    from fathom.core.mcp_tools import rows

    mail_env(fathom_env)
    fathom_env.model.script.extend(
        [
            task("send", "t1"),
            call("send_message", {"to": "a", "subject": "s", "body": "b"}, "c1"),
        ]
    )
    session = fathom_env.open()
    assert session.send("t", "send").interrupt is not None
    session.resume("t", {"type": "always_allow"})
    rules = yaml.safe_load((fathom_env.home / "approvals.yaml").read_text())["rules"]
    assert not any(r.get("tool") == "send_message" for r in rules)
    (row,) = [r for r in rows(fathom_env.home, "mail") if r["name"] == "send_message"]
    assert row["permission"] == "allow" and row["set_by"] == "prompt"
    assert [e["tool"] for e in mail_log(fathom_env)] == ["send_message"]


def test_session_records_the_tools_each_server_offers(fathom_env):
    from fathom.core.mcp_tools import rows

    mail_env(fathom_env)
    fathom_env.model.script.extend([AIMessage("hi")])
    fathom_env.open().send("t", "hello")
    offered = {r["name"] for r in rows(fathom_env.home, "mail") if not r["gone"]}
    assert {"search_messages", "send_message", "trash_message"} <= offered


def test_hanging_servers_start_in_parallel(fathom_env, tmp_path):
    cfg = fathom_env.home / "config.yaml"
    cfg.write_text(cfg.read_text().replace("mcp_timeout_s: 5", "mcp_timeout_s: 1"))
    write_mcp(
        fathom_env,
        hang1=server("hangs.py", FAKE_LOG=str(tmp_path / "pid1")),
        hang2=server("hangs.py", FAKE_LOG=str(tmp_path / "pid2")),
    )
    write_agent(fathom_env, "inbox", ["mcp:hang1?", "mcp:hang2?"])
    started = time.monotonic()
    session = fathom_env.open()
    assert time.monotonic() - started < 1.8
    msgs = [m for _, m in session.agent_errors]
    assert any("'hang1' failed: timed out" in m for m in msgs)
    assert any("'hang2' failed: timed out" in m for m in msgs)


def test_required_failed_server_reported_once(fathom_env):
    write_mcp(fathom_env, broken=server("broken.py"))
    write_agent(fathom_env, "inbox", ["mcp:broken"])
    session = fathom_env.open()
    msgs = [m for _, m in session.agent_errors]
    assert len([m for m in msgs if "MCP server 'broken' failed" in m]) == 1
    assert msgs[0].startswith("agent 'inbox': MCP server 'broken' failed: ")
