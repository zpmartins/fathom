"""Owner answers: recorded by code, labelled with ids, checked by add_note."""

from __future__ import annotations

import json
import re
import sqlite3
import stat
import uuid

import pytest
from fakes import ScriptedChatModel
from langchain.agents import create_agent
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from fathom.core.owner_answers import get_answer, record_answer, thread_answers
from fathom.core.tools import make_core_tools
from fathom.core.vault import Vault


def test_record_and_get_answer(tmp_path):
    db = tmp_path / "state.sqlite"
    aid = record_answer(db, "t1", "question", "Where do invoices go?", "Billing")
    assert re.fullmatch(r"^A-[a-z0-9]{4}$", aid)
    got = get_answer(db, aid)
    assert got is not None
    assert (got.answer_id, got.thread_id, got.kind, got.question, got.text) == (
        aid,
        "t1",
        "question",
        "Where do invoices go?",
        "Billing",
    )
    assert re.match(r"^\d{4}-\d{2}-\d{2}T", got.at)
    assert get_answer(db, "A-zzzz") is None
    assert get_answer(tmp_path / "missing.sqlite", aid) is None
    assert stat.S_IMODE(db.stat().st_mode) == 0o600


def test_record_answer_ids_unique(tmp_path, monkeypatch):
    from fathom.core import owner_answers

    ids = iter(["abcd", "abcd", "efgh"])
    monkeypatch.setattr(owner_answers, "new_action_id", lambda existing: next(ids))
    db = tmp_path / "state.sqlite"
    first = record_answer(db, "t", "comment", None, "x")
    second = record_answer(db, "t", "comment", None, "y")
    assert (first, second) == ("A-abcd", "A-efgh")


def test_record_answer_rejects_unknown_kind(tmp_path):
    with pytest.raises(ValueError, match="kind"):
        record_answer(tmp_path / "s.sqlite", "t", "rule", None, "x")


def test_shares_db_with_checkpointer(tmp_path):
    """The table lives beside LangGraph's checkpoints without clashing."""
    db = tmp_path / "state.sqlite"
    conn = sqlite3.connect(db, check_same_thread=False)
    saver = SqliteSaver(conn)
    saver.setup()
    aid = record_answer(db, "t1", "question", "q", "a")
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
    assert {"checkpoints", "writes", "owner_answers"} <= tables
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert get_answer(db, aid).text == "a"
    assert [a.answer_id for a in thread_answers(db, "t1")] == [aid]
    conn.close()


def _ask(tools, answers, questions, thread):
    model = ScriptedChatModel(
        [
            AIMessage(
                "",
                tool_calls=[
                    {"name": "ask_user", "args": {"questions": questions}, "id": "c1"}
                ],
            )
        ]
    )
    from langgraph.checkpoint.memory import InMemorySaver

    agent = create_agent(
        model=model, tools=[tools["ask_user"]], checkpointer=InMemorySaver()
    )
    cfg = {"configurable": {"thread_id": thread}}
    agent.invoke({"messages": [HumanMessage("go")]}, cfg)
    final = agent.invoke(Command(resume={"answers": answers}), cfg)
    return next(m for m in final["messages"] if isinstance(m, ToolMessage)).content


def test_ask_user_labels_and_records(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    vault = Vault(tmp_path / "v")
    tools = make_core_tools(vault, None, home=home)
    thread = uuid.uuid4().hex
    out = _ask(
        tools, ["Billing", ""], ["Where do invoices go?", "Who owns it?"], thread
    )
    first, second = out.split("\n\n")
    m = re.fullmatch(r"(A-[a-z0-9]{4}): Q: Where do invoices go\?\nA: Billing", first)
    assert m, first
    assert second == "Q: Who owns it?\nA: (skipped)"
    rows = thread_answers(home / "state.sqlite", thread)
    assert [(r.answer_id, r.kind, r.question, r.text) for r in rows] == [
        (m[1], "question", "Where do invoices go?", "Billing")
    ]


def test_ask_user_without_home_records_nothing(tmp_path):
    tools = make_core_tools(Vault(tmp_path / "v"))
    out = _ask(tools, ["yes"], ["Q1"], "t")
    assert out == "Q: Q1\nA: yes"


# -- approval comments --------------------------------------------------------


def _session_env(tmp_path, monkeypatch, rules: str = ""):
    from types import SimpleNamespace

    from test_session import RecordingModel

    from fathom.core import models

    home = tmp_path / "home"
    vault = tmp_path / "vault"
    home.mkdir()
    (home / "config.yaml").write_text(
        f"vault: {vault}\n"
        "models:\n  main: {provider: anthropic, model: x}\n"
        "orchestrator:\n  model: main\n  agents_dirs: []\n",
        encoding="utf-8",
    )
    Vault(vault).init()
    if rules:
        (home / "approvals.yaml").write_text(rules, encoding="utf-8")
    model = RecordingModel()
    monkeypatch.setenv("FATHOM_HOME", str(home))
    monkeypatch.setattr(models, "MODEL_OVERRIDE", lambda name: model)
    return SimpleNamespace(home=home, vault=vault, model=model)


def _audit(home):
    return [json.loads(x) for x in (home / "audit.jsonl").read_text().splitlines()]


def _tool_msg(model, cid):
    from test_session import tool_messages

    return next(m for m in tool_messages(model) if m.tool_call_id == cid)


def _call(name, args, cid):
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": cid}])


_ASK_WRITE = (
    'default: allow\nrules:\n  - {source: builtin, tool: "write_file", decision: ask}\n'
)


def test_a_repeated_approval_comment_is_stored_once(tmp_path):
    """C4/T6: a resumed turn runs the approval step again; the comment it
    records again keeps its first id."""
    db = tmp_path / "state.sqlite"
    first = record_answer(db, "t1", "comment", "send_mail({...})", "fine, but cc Ana")
    again = record_answer(db, "t1", "comment", "send_mail({...})", "fine, but cc Ana")
    assert again == first
    assert len(thread_answers(db, "t1")) == 1
    # another thread, call or text is another answer
    assert record_answer(db, "t2", "comment", "send_mail({...})", "fine, but cc Ana") != first
    assert record_answer(db, "t1", "comment", "send_mail({...})", "no") != first
    # questions are never merged: the same answer twice is two answers
    q1 = record_answer(db, "t1", "question", "Where?", "Billing")
    assert record_answer(db, "t1", "question", "Where?", "Billing") != q1


def test_approve_with_comment_reaches_agent_and_audit(tmp_path, monkeypatch):
    from fathom.core.session import FathomSession

    env = _session_env(tmp_path, monkeypatch, _ASK_WRITE)
    env.model.script.extend(
        [
            _call(
                "write_file",
                {"file_path": "/vault/wiki/concepts/x.md", "content": "X"},
                "w1",
            ),
            AIMessage("ok"),
        ]
    )
    with FathomSession() as s:
        res = s.send("t1", "write x")
        assert res.interrupt is not None and res.interrupt.kind == "approval"
        res = s.resume("t1", {"type": "approve", "comment": "never cc the vendor"})
    assert res.reply == "ok"
    msg = _tool_msg(env.model, "w1")
    m = re.search(
        r"\n\nApproved by owner\. Owner comment \((A-[a-z0-9]{4})\): never cc the vendor$",
        msg.content,
    )
    assert m, msg.content
    row = get_answer(env.home / "state.sqlite", m[1])
    assert (row.thread_id, row.kind, row.text) == (
        "t1",
        "comment",
        "never cc the vendor",
    )
    assert row.question.startswith("write_file({")
    assert len(row.question) <= len("write_file()") + 200
    line = next(a for a in _audit(env.home) if a["tool"] == "write_file")
    assert line["decision"] == "approved"
    assert line["comment"] == "never cc the vendor"


def test_reject_message_is_recorded_comment(tmp_path, monkeypatch):
    from fathom.core.session import FathomSession

    env = _session_env(tmp_path, monkeypatch, _ASK_WRITE)
    env.model.script.extend(
        [
            _call(
                "write_file",
                {"file_path": "/vault/wiki/concepts/x.md", "content": "X"},
                "w1",
            ),
            AIMessage("ok"),
        ]
    )
    with FathomSession() as s:
        s.send("t1", "write x")
        s.resume("t1", {"type": "reject", "message": "file it under Billing"})
    msg = _tool_msg(env.model, "w1")
    m = re.fullmatch(
        r"Rejected by owner \((A-[a-z0-9]{4})\): file it under Billing", msg.content
    )
    assert m, msg.content
    assert msg.status == "error"
    row = get_answer(env.home / "state.sqlite", m[1])
    assert (row.kind, row.text, row.thread_id) == (
        "comment",
        "file it under Billing",
        "t1",
    )
    line = next(a for a in _audit(env.home) if a["tool"] == "write_file")
    assert line["decision"] == "rejected" and line["comment"] == "file it under Billing"
    assert not (env.vault / "wiki/concepts/x.md").exists()


def test_comment_key_works_for_always_deny_and_edit(tmp_path, monkeypatch):
    from fathom.core.session import FathomSession

    env = _session_env(tmp_path, monkeypatch, _ASK_WRITE)
    env.model.script.extend(
        [
            _call(
                "write_file",
                {"file_path": "/vault/wiki/concepts/x.md", "content": "X"},
                "w1",
            ),
            _call(
                "write_file",
                {"file_path": "/vault/wiki/concepts/y.md", "content": "Y"},
                "w2",
            ),
            AIMessage("ok"),
        ]
    )
    with FathomSession() as s:
        s.send("t1", "write")
        new = {"file_path": "/vault/wiki/concepts/z.md", "content": "Z"}
        res = s.resume("t1", {"type": "edit", "args": new, "comment": "use z"})
        assert res.interrupt is not None
        s.resume("t1", {"type": "always_deny", "comment": "never y"})
    w1 = _tool_msg(env.model, "w1").content
    assert re.search(
        r"\n\nApproved by owner\. Owner comment \(A-[a-z0-9]{4}\): use z$", w1
    )
    w2 = _tool_msg(env.model, "w2").content
    assert re.fullmatch(r"Rejected by owner \(A-[a-z0-9]{4}\): never y", w2)
    assert (env.vault / "wiki/concepts/z.md").read_text() == "Z"


def test_approve_without_comment_unchanged(tmp_path, monkeypatch):
    from fathom.core.session import FathomSession

    env = _session_env(tmp_path, monkeypatch, _ASK_WRITE)
    env.model.script.extend(
        [
            _call(
                "write_file",
                {"file_path": "/vault/wiki/concepts/x.md", "content": "X"},
                "w1",
            ),
            AIMessage("ok"),
        ]
    )
    with FathomSession() as s:
        s.send("t1", "write x")
        s.resume("t1", {"type": "approve", "comment": "  "})
    assert "Owner comment" not in _tool_msg(env.model, "w1").content
    line = next(a for a in _audit(env.home) if a["tool"] == "write_file")
    assert "comment" not in line
    assert thread_answers(env.home / "state.sqlite", "t1") == []
