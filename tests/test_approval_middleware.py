import asyncio
import json
import logging
import threading
import uuid

import pytest
import yaml
from fakes import ScriptedChatModel
from langchain.agents import create_agent
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from fathom.core.approval_middleware import ApprovalMiddleware, CallContext, redact
from fathom.core.policy import PolicyStore

CALLS: list[tuple[str, dict]] = []


@tool
def danger(path: str = "/tmp/x", api_key: str = "", nested: dict | None = None) -> str:
    """A dangerous tool."""
    CALLS.append(("danger", {"path": path, "api_key": api_key}))
    return f"danger ran on {path}"


@tool
def safe() -> str:
    """A safe tool."""
    CALLS.append(("safe", {}))
    return "safe ran"


@tool
def write_file(file_path: str, content: str = "") -> str:
    """Write a file."""
    CALLS.append(("write_file", {"file_path": file_path}))
    return "written"


@pytest.fixture(autouse=True)
def _reset_calls():
    CALLS.clear()


def tc(name, args=None):
    return AIMessage(
        "",
        tool_calls=[
            {"name": name, "args": args or {}, "id": f"call_{uuid.uuid4().hex[:8]}"}
        ],
    )


def write_policy(path, rules, default="ask"):
    path.write_text(yaml.safe_dump({"default": default, "rules": rules}))


def make_agent(
    tmp_path, script, rules, default="ask", context_of=None, blocked_tools=()
):
    pol = tmp_path / "approvals.yaml"
    if not pol.exists():
        write_policy(pol, rules, default)
    store = PolicyStore(pol)
    mw = ApprovalMiddleware(
        store,
        "librarian",
        context_of or (lambda name, args: CallContext("builtin")),
        tmp_path / "logs" / "audit.jsonl",
        blocked_tools=frozenset(blocked_tools),
    )
    agent = create_agent(
        model=ScriptedChatModel(script),
        tools=[danger, safe, write_file],
        middleware=[mw],
        checkpointer=InMemorySaver(),
    )
    return agent, store


def cfg():
    return {"configurable": {"thread_id": uuid.uuid4().hex}}


def tool_messages(result):
    return [m for m in result["messages"] if isinstance(m, ToolMessage)]


def audit_lines(tmp_path):
    p = tmp_path / "logs" / "audit.jsonl"
    return [json.loads(line) for line in p.read_text().splitlines()]


def start(tmp_path, rules, args=None, default="ask"):
    agent, store = make_agent(tmp_path, [tc("danger", args)], rules, default)
    c = cfg()
    res = agent.invoke({"messages": [("user", "go")]}, c)
    return agent, store, c, res


# --- fake model --------------------------------------------------------------


def test_scripted_model_pops_and_exhausts():
    m = ScriptedChatModel([AIMessage("one")])
    assert m.bind_tools([safe]) is m
    assert m.invoke("hi").content == "one"
    assert m.invoke("hi").content == "done"
    assert m._llm_type == "scripted"


# --- policy-decided ----------------------------------------------------------


def test_allow_runs(tmp_path):
    agent, _ = make_agent(
        tmp_path, [tc("safe")], [{"tool": "safe", "decision": "allow"}]
    )
    res = agent.invoke({"messages": [("user", "go")]}, cfg())
    assert CALLS == [("safe", {})]
    assert "__interrupt__" not in res
    line = audit_lines(tmp_path)[-1]
    assert line["decision"] == "allow" and line["approver"] == "policy"
    assert line["tool"] == "safe" and line["agent"] == "librarian"
    assert line["rule"] == "tool=safe"


def test_deny_blocks(tmp_path):
    _, _, _, res = start(tmp_path, [{"tool": "danger", "decision": "deny"}])
    assert CALLS == []
    msg = tool_messages(res)[-1]
    assert msg.content.startswith("Blocked by approval policy")
    assert msg.status == "error"
    line = audit_lines(tmp_path)[-1]
    assert line["decision"] == "deny" and line["approver"] == "policy"


def test_locked_raw_write_blocked(tmp_path):
    agent, _ = make_agent(
        tmp_path,
        [tc("write_file", {"file_path": "/vault/raw/a.md"})],
        [{"tool": "write_file", "decision": "allow"}],
    )
    res = agent.invoke({"messages": [("user", "go")]}, cfg())
    assert CALLS == []
    assert tool_messages(res)[-1].content.startswith("Blocked by approval policy")


def test_context_of_error_fails_closed(tmp_path):
    def boom(name, args):
        raise RuntimeError("no source")

    agent, _ = make_agent(
        tmp_path, [tc("safe")], [{"tool": "safe", "decision": "allow"}], context_of=boom
    )
    res = agent.invoke({"messages": [("user", "go")]}, cfg())
    assert CALLS == []
    assert tool_messages(res)[-1].content.startswith("Blocked by approval policy")


# --- ask / interrupt ---------------------------------------------------------


def test_ask_interrupts_then_approve(tmp_path):
    agent, _, c, res = start(tmp_path, [{"tool": "danger", "decision": "ask"}])
    assert CALLS == []
    payload = res["__interrupt__"][0].value
    assert payload["type"] == "approval"
    assert payload["tool"] == "danger"
    assert payload["agent"] == "librarian"
    assert payload["rule"] == "tool=danger"
    assert payload["reason"].startswith("rule #1")
    res2 = agent.invoke(Command(resume={"type": "approve"}), c)
    assert [n for n, _ in CALLS] == ["danger"]
    assert "__interrupt__" not in res2
    line = audit_lines(tmp_path)[-1]
    assert line["decision"] == "approved" and line["approver"] == "owner"


def test_default_ask_payload_rule_is_none(tmp_path):
    _, _, _, res = start(tmp_path, [])
    payload = res["__interrupt__"][0].value
    assert payload["rule"] is None
    assert payload["reason"] == "default → ask"


def test_reject(tmp_path):
    agent, _, c, _ = start(tmp_path, [])
    res = agent.invoke(Command(resume={"type": "reject", "message": "no"}), c)
    assert CALLS == []
    msg = tool_messages(res)[-1]
    assert "Rejected by owner: no" in msg.content
    assert msg.status == "error"
    assert audit_lines(tmp_path)[-1]["decision"] == "rejected"


@pytest.mark.parametrize(
    "value",
    [
        "approve",
        42,
        {"message": "no type"},
        {"type": "yolo"},
        {"type": "edit"},
        {"type": "edit", "args": "x"},
    ],
)
def test_invalid_resume_rejects(tmp_path, value):
    # None / {} are consumed by LangGraph itself (no resume / empty resume map)
    agent, _, c, _ = start(tmp_path, [])
    res = agent.invoke(Command(resume=value), c)
    assert CALLS == []
    assert (
        "Rejected by owner: invalid approval response" in tool_messages(res)[-1].content
    )


def test_edit_runs_with_new_args(tmp_path):
    agent, _, c, _ = start(tmp_path, [], args={"path": "/a"})
    agent.invoke(Command(resume={"type": "edit", "args": {"path": "/b"}}), c)
    assert CALLS == [("danger", {"path": "/b", "api_key": ""})]
    line = audit_lines(tmp_path)[-1]
    assert line["decision"] == "edited" and line["args"] == {"path": "/b"}


def test_edit_cannot_route_around_deny(tmp_path):
    agent, _ = make_agent(
        tmp_path,
        [tc("write_file", {"file_path": "/notes/a.md"})],
        [{"tool": "write_file", "decision": "ask"}],
    )
    c = cfg()
    res = agent.invoke({"messages": [("user", "go")]}, c)
    assert "__interrupt__" in res
    res = agent.invoke(
        Command(resume={"type": "edit", "args": {"file_path": "/vault/raw/a.md"}}), c
    )
    assert CALLS == []
    assert tool_messages(res)[-1].content.startswith("Blocked by approval policy")
    line = audit_lines(tmp_path)[-1]
    assert line["decision"] == "deny" and line["approver"] == "policy"


def test_always_allow_persists(tmp_path):
    agent, store = make_agent(
        tmp_path, [tc("danger"), tc("danger")], [{"tool": "safe", "decision": "allow"}]
    )
    c = cfg()
    res = agent.invoke({"messages": [("user", "go")]}, c)
    assert "__interrupt__" in res
    res = agent.invoke(Command(resume={"type": "always_allow"}), c)
    # second scripted tool call ran without another interrupt
    assert "__interrupt__" not in res
    assert [n for n, _ in CALLS] == ["danger", "danger"]
    data = yaml.safe_load((tmp_path / "approvals.yaml").read_text())
    assert {"source": "builtin", "tool": "danger", "decision": "allow"} in data["rules"]
    assert any(
        r.tool == "danger" and r.decision == "allow" for r in store.current().rules
    )
    lines = audit_lines(tmp_path)
    assert [ln["decision"] for ln in lines] == ["approved", "allow"]
    assert [ln["approver"] for ln in lines] == ["owner", "policy"]
    assert lines[0]["persisted"] is True and lines[0]["persist_note"] is None
    # only always_* lines carry the persistence fields
    assert "persisted" not in lines[1] and "persist_note" not in lines[1]


def test_always_deny_persists(tmp_path):
    agent, _, c, _ = start(tmp_path, [])
    res = agent.invoke(Command(resume={"type": "always_deny", "message": "never"}), c)
    assert CALLS == []
    assert "Rejected by owner: never" in tool_messages(res)[-1].content
    data = yaml.safe_load((tmp_path / "approvals.yaml").read_text())
    assert {"source": "builtin", "tool": "danger", "decision": "deny"} in data["rules"]
    line = audit_lines(tmp_path)[-1]
    assert line["decision"] == "rejected"
    assert line["persisted"] is True and line["persist_note"] is None


def test_always_allow_not_written_over_broken_policy(tmp_path):
    agent, store, c, _ = start(tmp_path, [])
    pol = tmp_path / "approvals.yaml"
    pol.write_text("default: [broken")
    store.current()
    assert store.last_error is not None
    agent.invoke(Command(resume={"type": "always_allow"}), c)
    # the owner's (broken, in-progress) file is not clobbered; call still runs
    assert pol.read_text() == "default: [broken"
    assert [n for n, _ in CALLS] == ["danger"]
    line = audit_lines(tmp_path)[-1]
    assert line["decision"] == "approved" and line["persisted"] is False
    assert line["persist_note"].startswith("policy file invalid: ")


def make_mw(tmp_path, rules=()):
    pol = tmp_path / "approvals.yaml"
    write_policy(pol, list(rules))
    store = PolicyStore(pol)
    return ApprovalMiddleware(
        store,
        "librarian",
        lambda n, a: CallContext("builtin"),
        tmp_path / "audit.jsonl",
    ), store


def test_persist_skips_glob_tool_names(tmp_path, caplog):
    mw, _ = make_mw(tmp_path)
    before = (tmp_path / "approvals.yaml").read_text()
    with caplog.at_level(logging.WARNING, logger="fathom.approvals"):
        assert mw._persist("a*b", "allow") == (
            False,
            "tool name contains glob characters",
        )
    assert (tmp_path / "approvals.yaml").read_text() == before
    assert any("not persisted" in r.getMessage() for r in caplog.records)


def test_persist_invalid_policy_warns(tmp_path, caplog):
    mw, _ = make_mw(tmp_path)
    (tmp_path / "approvals.yaml").write_text("default: [broken")
    with caplog.at_level(logging.WARNING, logger="fathom.approvals"):
        ok, note = mw._persist("danger", "allow")
    assert ok is False and note.startswith("policy file invalid: ")
    assert (tmp_path / "approvals.yaml").read_text() == "default: [broken"
    assert any(r.name == "fathom.approvals" for r in caplog.records)


def test_persist_save_failure_reported(tmp_path, monkeypatch, caplog):
    import fathom.core.policy as policy_mod

    def boom(self, path):
        raise OSError("disk full")

    monkeypatch.setattr(policy_mod.Policy, "save", boom)
    agent, _, c, _ = start(tmp_path, [])
    with caplog.at_level(logging.WARNING, logger="fathom.approvals"):
        agent.invoke(Command(resume={"type": "always_allow"}), c)
    assert [n for n, _ in CALLS] == ["danger"]  # owner's choice still applies
    line = audit_lines(tmp_path)[-1]
    assert line["persisted"] is False and line["persist_note"] == "save failed: OSError"
    assert any("not persisted" in r.getMessage() for r in caplog.records)


def test_concurrent_persist_keeps_every_rule(tmp_path):
    mw, store = make_mw(tmp_path)
    # a second middleware on the same file (another agent) shares the path lock
    mw2 = ApprovalMiddleware(
        PolicyStore(store.path),
        "other",
        lambda n, a: CallContext("builtin"),
        tmp_path / "a2.jsonl",
    )
    barrier = threading.Barrier(20)
    results = []

    def work(i):
        barrier.wait()
        results.append((mw if i % 2 else mw2)._persist(f"tool_{i}", "allow"))

    threads = [threading.Thread(target=work, args=(i,)) for i in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert all(ok for ok, _ in results) and len(results) == 20
    tools = {r.tool for r in store.current().rules}
    assert tools == {f"tool_{i}" for i in range(20)}


# --- audit / redaction -------------------------------------------------------


def test_redact_recursive():
    out = redact(
        {
            "api_key": "a",
            "apikey": "c",
            "Authorization": "d",
            "nested": {"password": "e", "list": [{"secret_x": "f"}, "plain"]},
            "path": "/x",
        }
    )
    assert out["api_key"] == out["apikey"] == out["Authorization"] == "***"
    assert out["nested"]["password"] == "***"
    assert out["nested"]["list"] == [{"secret_x": "***"}, "plain"]
    assert out["path"] == "/x"


def test_redact_hyphenated_and_non_str_keys():
    out = redact({"api-key": "a", "X-Api-Key": "b", ("t", 1): "v", 7: {"token": "s"}})
    assert out["api-key"] == out["X-Api-Key"] == "***"
    assert out["('t', 1)"] == "v" and out["7"] == {"token": "***"}
    json.dumps(out)  # tuple keys no longer crash serialisation


def test_audit_redacts(tmp_path):
    agent, _ = make_agent(
        tmp_path,
        [tc("danger", {"api_key": "zzz", "nested": {"token": "yyy"}})],
        [{"tool": "danger", "decision": "allow"}],
    )
    agent.invoke({"messages": [("user", "go")]}, cfg())
    text = (tmp_path / "logs" / "audit.jsonl").read_text()
    assert "***" in text and "zzz" not in text and "yyy" not in text
    line = audit_lines(tmp_path)[-1]
    assert set(line) == {
        "ts",
        "agent",
        "source",
        "tool",
        "args",
        "decision",
        "rule",
        "approver",
    }
    assert line["source"] == "builtin"
    assert line["ts"].endswith("+00:00")


def test_interrupt_payload_redacted(tmp_path):
    _, _, _, res = start(tmp_path, [], args={"api_key": "zzz"})
    assert res["__interrupt__"][0].value["args"]["api_key"] == "***"


# --- async parity ------------------------------------------------------------


def test_async_ask_then_approve(tmp_path):
    agent, _ = make_agent(tmp_path, [tc("danger")], [])
    c = cfg()

    async def run():
        res = await agent.ainvoke({"messages": [("user", "go")]}, c)
        assert res["__interrupt__"][0].value["tool"] == "danger"
        return await agent.ainvoke(Command(resume={"type": "approve"}), c)

    asyncio.run(run())
    assert [n for n, _ in CALLS] == ["danger"]


def test_async_deny(tmp_path):
    agent, _ = make_agent(
        tmp_path, [tc("danger")], [{"tool": "danger", "decision": "deny"}]
    )
    res = asyncio.run(agent.ainvoke({"messages": [("user", "go")]}, cfg()))
    assert CALLS == []
    assert tool_messages(res)[-1].content.startswith("Blocked by approval policy")


def test_always_allow_replaces_same_key_rule(tmp_path):
    agent, store = make_agent(
        tmp_path,
        [tc("danger"), tc("danger")],
        [{"source": "builtin", "tool": "danger", "decision": "ask"}],
    )
    c = cfg()
    agent.invoke({"messages": [("user", "go")]}, c)
    res = agent.invoke(Command(resume={"type": "always_allow"}), c)
    assert "__interrupt__" not in res
    rules = [r for r in store.current().rules if r.tool == "danger"]
    assert [r.decision for r in rules] == ["allow"]


def test_always_allow_shadowed_note(tmp_path):
    rules = [{"agent": "librarian", "tool": "danger", "decision": "ask"}]
    agent, _ = make_agent(tmp_path, [tc("danger")], rules)
    c = cfg()
    agent.invoke({"messages": [("user", "go")]}, c)
    agent.invoke(Command(resume={"type": "always_allow"}), c)
    line = audit_lines(tmp_path)[0]
    assert line["persisted"] is True
    assert "still takes precedence" in line["persist_note"]


# ---- final review I2b: blocked_tools ----


def test_blocked_tool_refused_even_when_policy_allows(tmp_path):
    agent, _ = make_agent(
        tmp_path,
        [tc("write_file", {"file_path": "/vault/wiki/a.md"}), tc("safe")],
        [{"tool": "*", "decision": "allow"}],
        blocked_tools={"write_file"},
    )
    res = agent.invoke({"messages": [("user", "go")]}, cfg())
    assert CALLS == [("safe", {})]
    msg = tool_messages(res)[0]
    assert msg.status == "error"
    assert "not permitted for agent 'librarian'" in msg.content
    assert "add 'files' to its tools" in msg.content
    line = audit_lines(tmp_path)[0]
    assert line["tool"] == "write_file" and line["decision"] == "deny"
    assert line["approver"] == "policy"


def test_persist_delete_no_false_shadow_from_locked_rule(tmp_path):
    """M1: empty-args shadow check ignores locked rules."""
    mw, _ = make_mw(
        tmp_path, [{"source": "builtin", "tool": "delete", "decision": "ask"}]
    )
    persisted, note = mw._persist("delete", "allow")
    assert persisted is True and note is None


# ---- call context: source, system, floor ----


def test_context_reaches_policy_as_source_and_system(tmp_path):
    seen = []

    def ctx(name, args):
        seen.append((name, args))
        return CallContext("custom", system={"safe_actions": ["ok"]})

    agent, _ = make_agent(
        tmp_path,
        [tc("danger", {"api_key": "ok"})],
        [
            {"source": "custom", "tool": "danger", "decision": "deny"},
            {
                "source": "custom",
                "tool": "danger",
                "when": "args.api_key in system.safe_actions",
                "decision": "allow",
            },
        ],
        context_of=ctx,
    )
    agent.invoke({"messages": [("user", "go")]}, cfg())
    assert [n for n, _ in CALLS] == ["danger"]
    assert seen[0] == ("danger", {"api_key": "ok"})
    line = audit_lines(tmp_path)[-1]
    assert line["source"] == "custom" and line["decision"] == "allow"


def test_floor_upgrades_allow_to_ask(tmp_path):
    def ctx(name, args):
        return CallContext("builtin", floor="ask", floor_reason="host not listed")

    agent, _ = make_agent(
        tmp_path,
        [tc("safe")],
        [{"tool": "safe", "decision": "allow"}],
        context_of=ctx,
    )
    c = cfg()
    res = agent.invoke({"messages": [("user", "go")]}, c)
    assert CALLS == []
    payload = res["__interrupt__"][0].value
    assert payload["rule"] == "limit: host not listed"
    assert payload["reason"] == "limit: host not listed"
    agent.invoke(Command(resume={"type": "approve"}), c)
    assert CALLS == [("safe", {})]
    line = audit_lines(tmp_path)[-1]
    assert line["decision"] == "approved"
    assert line["rule"] == "limit: host not listed"


def test_floor_deny_blocks_and_is_audited(tmp_path):
    def ctx(name, args):
        return CallContext("builtin", floor="deny", floor_reason="path blocked")

    agent, _ = make_agent(
        tmp_path, [tc("safe")], [{"tool": "safe", "decision": "allow"}], context_of=ctx
    )
    res = agent.invoke({"messages": [("user", "go")]}, cfg())
    assert CALLS == []
    assert tool_messages(res)[-1].content == (
        "Blocked by approval policy: limit: path blocked"
    )
    line = audit_lines(tmp_path)[-1]
    assert line["decision"] == "deny" and line["rule"] == "limit: path blocked"


def test_floor_never_loosens(tmp_path):
    def ctx(name, args):
        return CallContext("builtin", floor="ask", floor_reason="x")

    agent, _ = make_agent(
        tmp_path,
        [tc("danger")],
        [{"tool": "danger", "decision": "deny"}],
        context_of=ctx,
    )
    res = agent.invoke({"messages": [("user", "go")]}, cfg())
    assert CALLS == [] and "__interrupt__" not in res
    line = audit_lines(tmp_path)[-1]
    assert line["decision"] == "deny" and line["rule"] == "tool=danger"


def test_invalid_floor_fails_closed(tmp_path):
    def ctx(name, args):
        return CallContext("builtin", floor="maybe")  # type: ignore[arg-type]

    agent, _ = make_agent(
        tmp_path, [tc("safe")], [{"tool": "safe", "decision": "allow"}], context_of=ctx
    )
    res = agent.invoke({"messages": [("user", "go")]}, cfg())
    assert CALLS == []
    assert tool_messages(res)[-1].content.startswith("Blocked by approval policy")


# --- approval comments (plan 1C Task 6) ---------------------------------------


def test_comment_appended_to_command_tool_message():
    from fathom.core.approval_middleware import _with_note

    msg = ToolMessage("ran", tool_call_id="c1", name="task")
    other = ToolMessage("other", tool_call_id="c2", name="task")
    cmd = Command(update={"messages": [other, msg], "files": {}})
    out = _with_note(cmd, "\n\nApproved by owner. Owner comment: x", "c1")
    assert out.update["files"] == {}
    assert [m.content for m in out.update["messages"]] == [
        "other",
        "ran\n\nApproved by owner. Owner comment: x",
    ]
    listy = ToolMessage([{"type": "text", "text": "a"}], tool_call_id="c1")
    assert _with_note(listy, "!", "c1").content[-1] == {"type": "text", "text": "!"}
    assert _with_note(msg, "", "c1") is msg


def test_comment_without_answers_db_is_unlabelled(tmp_path):
    agent, _ = make_agent(tmp_path, [tc("danger")], [])
    c = cfg()
    agent.invoke({"messages": [("user", "go")]}, c)
    res = agent.invoke(Command(resume={"type": "approve", "comment": "careful"}), c)
    content = tool_messages(res)[-1].content
    assert (
        content == "danger ran on /tmp/x\n\nApproved by owner. Owner comment: careful"
    )
    assert audit_lines(tmp_path)[-1]["comment"] == "careful"


# ---- locked ask floor on system pages (final review C1) ----

SYSTEM_PAGE_PATHS = [
    "/vault/wiki/systems/x.md",
    "/vault/wiki/Systems/x.md",
    "/vault/WIKI/systems/x.md",
    "/vault/Wiki/SYSTEMS/x.md",
    "/vault/wiki//systems/x.md",
    "/vault/wiki/people/../systems/x.md",
    "/vault/./wiki/systems/./x.md",
    "vault/wiki/systems/x.md",
    "/vault\\wiki\\systems\\x.md",
    "/vault/wiki/ſystems/x.md",  # long s: case-folds to "s" on APFS
    "/vault/wiki/systems",
]


def _mw(tmp_path, rules, context_of=None):
    pol = tmp_path / "approvals.yaml"
    write_policy(pol, rules)
    return ApprovalMiddleware(
        PolicyStore(pol),
        "inbox-calendar",
        context_of or (lambda name, args: CallContext("builtin")),
        tmp_path / "logs" / "audit.jsonl",
    )


ALLOW_WRITES = [
    {"source": "builtin", "tool": "write_file|edit_file|delete", "decision": "allow"}
]


@pytest.mark.parametrize("path", SYSTEM_PAGE_PATHS)
@pytest.mark.parametrize("tool_name", ["write_file", "edit_file", "delete"])
def test_system_page_changes_denied_over_allow_rule(tmp_path, tool_name, path):
    out = _mw(tmp_path, ALLOW_WRITES)._check(tool_name, {"file_path": path})
    assert out.decision == "deny"
    assert out.rule == out.reason
    assert out.rule.startswith("locked:") and "wiki/systems" in out.rule


@pytest.mark.parametrize(
    "path",
    [
        "/vault/wiki/people/ana.md",
        "/vault/wiki/systems-notes.md",
        "/vault/wiki/systemsx/a.md",
        "/vault/wiki/people/systems/a.md",
        "/vault/systems/a.md",
    ],
)
def test_other_pages_keep_their_rule(tmp_path, path):
    out = _mw(tmp_path, ALLOW_WRITES)._check("write_file", {"file_path": path})
    assert out.decision == "allow"


@pytest.mark.parametrize("path", ["/vault/wiki", "/vault", "/", "/vault/WIKI/"])
def test_deleting_a_folder_holding_system_pages_is_denied(tmp_path, path):
    mw = _mw(tmp_path, ALLOW_WRITES)
    assert mw._check("delete", {"file_path": path}).decision == "deny"
    # writing a file there is not a system page
    assert mw._check("write_file", {"file_path": path}).decision == "allow"


def test_system_page_floor_ignores_other_tools_and_never_loosens(tmp_path):
    mw = _mw(
        tmp_path,
        [
            {"tool": "read_file", "decision": "allow"},
            {"tool": "write_file", "decision": "deny"},
        ],
    )
    page = {"file_path": "/vault/wiki/systems/x.md"}
    assert mw._check("read_file", page).decision == "allow"
    out = mw._check("write_file", page)
    assert out.decision == "deny" and out.rule == "tool=write_file"


def test_system_page_floor_holds_for_any_source_and_context_floor(tmp_path):
    def ctx(name, args):
        return CallContext("mcp:x", floor="deny", floor_reason="blocked")

    mw = _mw(tmp_path, [{"tool": "*", "decision": "allow"}], context_of=ctx)
    out = mw._check("write_file", {"file_path": "/vault/wiki/systems/x.md"})
    assert out.decision == "deny" and out.rule == "limit: blocked"
    mw = _mw(
        tmp_path,
        [{"tool": "*", "decision": "allow"}],
        context_of=lambda n, a: CallContext("mcp:x"),
    )
    assert (
        mw._check("write_file", {"file_path": "/vault/wiki/systems/x.md"}).decision
        == "deny"
    )


def test_system_page_write_blocked_whatever_the_rules(tmp_path):
    page = {"file_path": "/vault/wiki/Systems/x.md", "content": "x"}
    agent, _ = make_agent(
        tmp_path,
        [tc("write_file", page)],
        [{"source": "builtin", "tool": "write_file", "decision": "allow"}],
    )
    res = agent.invoke({"messages": [("user", "go")]}, cfg())
    # No prompt at all: only the owner changes system pages (Settings → Systems).
    assert "__interrupt__" not in res
    assert CALLS == []
    msg = tool_messages(res)[-1].content
    assert "Blocked by approval policy: locked:" in msg and "Settings" in msg
    line = audit_lines(tmp_path)[-1]
    assert line["decision"] == "deny" and line["rule"].startswith("locked:")


# ---- a file change with no path ----


def test_write_with_no_path_is_blocked(tmp_path):
    # Unknown path: the locked raw/ and /fathom/ rules match fail-closed.
    agent, _ = make_agent(tmp_path, [tc("write_file", {"content": "x"})], [])
    before = (tmp_path / "approvals.yaml").read_text()
    res = agent.invoke({"messages": [("user", "go")]}, cfg())
    assert "__interrupt__" not in res and CALLS == []
    assert "Blocked by approval policy: locked:" in tool_messages(res)[-1].content
    assert (tmp_path / "approvals.yaml").read_text() == before


def test_unlocked_prompt_offers_always(tmp_path):
    _, _, _, res = start(tmp_path, [])
    assert res["__interrupt__"][0].value["always"] is True


# ---- secrets redacted by value, not only by key name ----


def _masking_agent(tmp_path, script, rules, mask):
    pol = tmp_path / "approvals.yaml"
    write_policy(pol, rules)
    mw = ApprovalMiddleware(
        PolicyStore(pol),
        "librarian",
        lambda name, args: CallContext("builtin"),
        tmp_path / "logs" / "audit.jsonl",
        mask=mask,
    )
    return create_agent(
        model=ScriptedChatModel(script),
        tools=[danger, safe, write_file],
        middleware=[mw],
        checkpointer=InMemorySaver(),
    )


def test_secret_values_masked_under_any_key(tmp_path):
    secret = "sk-live-0123456789"
    args = {"path": f"https://x.test/?k={secret}", "nested": {"note": [secret]}}
    agent = _masking_agent(
        tmp_path, [tc("danger", args)], [], lambda t: t.replace(secret, "***")
    )
    c = cfg()
    res = agent.invoke({"messages": [("user", "go")]}, c)
    payload = res["__interrupt__"][0].value
    assert secret not in json.dumps(payload)
    assert payload["args"]["path"] == "https://x.test/?k=***"
    assert payload["args"]["nested"] == {"note": ["***"]}
    agent.invoke(Command(resume={"type": "approve"}), c)
    # the tool still gets the real value; the audit never sees it
    assert CALLS[0][1]["path"] == f"https://x.test/?k={secret}"
    text = (tmp_path / "logs" / "audit.jsonl").read_text()
    assert secret not in text and "k=***" in text


def test_failing_mask_hides_the_value(tmp_path):
    def boom(text):
        raise RuntimeError("cannot read .env")

    assert redact({"a": "plain", "b": 3}, boom) == {"a": "***", "b": 3}


def test_click_prompt_shows_the_target_label(tmp_path):
    def ctx(name, args):
        return CallContext("system:hr", args={**args, "target": "Delete record"})

    agent, _store = make_agent(tmp_path, [tc("danger", {"x": 1})], [], context_of=ctx)
    res = agent.invoke({"messages": [("user", "go")]}, cfg())
    payload = res["__interrupt__"][0].value
    assert payload["target"] == "Delete record"
    assert payload["args"] == {"x": 1}  # the tool's own args, not the policy's
    (tmp_path / "p").mkdir()
    plain, _ = make_agent(tmp_path / "p", [tc("danger", {"x": 1})], [])
    res = plain.invoke({"messages": [("user", "go")]}, cfg())
    assert "target" not in res["__interrupt__"][0].value
