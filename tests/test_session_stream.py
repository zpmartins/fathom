"""Streamed turns: steps and reply text as they happen, and Stop. Offline."""

# ruff: noqa: F811
from __future__ import annotations

import subprocess

from langchain_core.messages import AIMessage
from test_session import call, fathom_env, script, task  # noqa: F401

from fathom.core.session import FathomSession


def subjects(vault) -> list[str]:
    out = subprocess.run(
        ["git", "log", "--format=%s"],
        cwd=vault,
        capture_output=True,
        text=True,
        check=True,
    )
    return out.stdout.splitlines()


def test_streamed_turn_reports_steps_and_reply(fathom_env):
    script(
        fathom_env,
        task("read doc-a", "c1"),
        call("read_file", {"file_path": "/vault/raw/docs/doc-a.md"}, "r1"),
        AIMessage("Doc A says Atlas kicked off."),
        AIMessage("Atlas kicked off on 2026-12-01."),
    )
    events: list[dict] = []
    with FathomSession() as s:
        res = s.send("t1", "what does doc-a say?", on_event=events.append)
    assert res.reply == "Atlas kicked off on 2026-12-01." and not res.stopped
    calls = [(e["name"], e["depth"]) for e in events if e["type"] == "tool_call"]
    assert calls == [("task", 0), ("read_file", 1)]
    results = [e for e in events if e["type"] == "tool_result"]
    assert [(e["tool_call_id"], e["depth"]) for e in results] == [
        ("r1", 1),
        ("c1", 0),
    ]
    assert "Atlas kicked off" in results[0]["text"]
    tokens = "".join(e["text"] for e in events if e["type"] == "token")
    assert tokens == "Atlas kicked off on 2026-12-01."  # main agent only
    # the streamed turn and a plain one keep the same state
    with FathomSession() as s:
        msgs = s.messages("t1")
    assert msgs[-1].content == "Atlas kicked off on 2026-12-01."


def test_stop_ends_the_turn_between_steps_and_commits_it(fathom_env):
    vault = fathom_env.vault
    script(
        fathom_env,
        call(
            "write_file",
            {"file_path": "/vault/wiki/concepts/a.md", "content": "# A\n"},
            "w1",
        ),
        call(
            "write_file",
            {"file_path": "/vault/wiki/concepts/b.md", "content": "# B\n"},
            "w2",
        ),
        AIMessage("Wrote both."),
    )
    seen: list[dict] = []

    def stop() -> bool:
        return any(e["type"] == "tool_result" for e in seen)

    with FathomSession() as s:
        res = s.send("t1", "write a and b", on_event=seen.append, should_stop=stop)
        assert res.stopped and res.reply is None and res.interrupt is None
        assert subjects(vault)[0] == "fathom: write a and b (stopped)"
        assert (vault / "wiki/concepts/a.md").exists()
        assert not (vault / "wiki/concepts/b.md").exists()
        # the thread carries on with the next message (the unused replies go)
        fathom_env.model.script.clear()
        script(fathom_env, AIMessage("Fine, stopping there."))
        again = s.send("t1", "ok, leave it")
        assert again.reply == "Fine, stopping there."


def test_streamed_turn_stops_at_an_approval(fathom_env):
    vault = fathom_env.vault
    (vault / "wiki/concepts").mkdir(parents=True, exist_ok=True)
    (vault / "wiki/concepts/old.md").write_text("# Old\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=vault, check=True)
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "seed"],
        cwd=vault,
        check=True,
    )
    script(
        fathom_env,
        call("delete", {"file_path": "/vault/wiki/concepts/old.md"}, "d1"),
        AIMessage("deleted old"),
    )
    events: list[dict] = []
    with FathomSession() as s:
        res = s.send("t1", "delete old page", on_event=events.append)
        assert res.interrupt is not None and res.interrupt.kind == "approval"
        assert [e["name"] for e in events if e["type"] == "tool_call"] == ["delete"]
        res2 = s.resume("t1", {"type": "approve"}, on_event=events.append)
    assert res2.reply == "deleted old"
    assert not (vault / "wiki/concepts/old.md").exists()


def test_stop_on_the_last_step_is_a_finished_turn(fathom_env):
    script(fathom_env, AIMessage("All done."))
    seen: list[dict] = []
    # Stop pressed as the reply arrives: the turn is over, nothing to stop.
    with FathomSession() as s:
        res = s.send(
            "t1",
            "hi",
            on_event=seen.append,
            should_stop=lambda: any(e["type"] == "token" for e in seen),
        )
    assert not res.stopped and res.reply == "All done."
    assert subjects(fathom_env.vault)[0] != "fathom: hi (stopped)"


def test_history_rewrites_are_not_reported_as_new_steps():
    from langchain_core.messages import AIMessage as AI
    from langchain_core.messages import RemoveMessage, ToolMessage
    from langgraph.graph.message import REMOVE_ALL_MESSAGES

    from fathom.core.session import _step_events

    old = [
        AI("", tool_calls=[{"name": "ls", "args": {}, "id": "x1"}]),
        ToolMessage("cancelled", tool_call_id="x1"),
    ]
    rewrite = {
        "PatchToolCalls.before_agent": {
            "messages": [RemoveMessage(id=REMOVE_ALL_MESSAGES), *old]
        }
    }
    assert list(_step_events(rewrite, 0)) == []
    assert [e["type"] for e in _step_events({"tools": {"messages": old}}, 0)] == [
        "tool_call",
        "tool_result",
    ]


def test_stop_is_not_checked_on_a_pause(fathom_env, monkeypatch):
    """A Stop that lands as the turn reaches an approval leaves it paused."""
    from fathom.core import session as session_mod

    vault = fathom_env.vault
    (vault / "wiki").mkdir(exist_ok=True)
    (vault / "wiki" / "old.md").write_text("# Old\n", encoding="utf-8")
    script(
        fathom_env,
        call("delete", {"file_path": "/vault/wiki/old.md"}, "d1"),
        AIMessage("deleted"),
    )
    paused = {"seen": False}
    real = session_mod._final

    def watch(update):
        if "__interrupt__" in update:
            paused["seen"] = True
        return real(update)

    monkeypatch.setattr(session_mod, "_final", watch)
    with FathomSession() as s:
        res = s.send(
            "t1",
            "remove old",
            on_event=lambda e: None,
            should_stop=lambda: paused["seen"],  # Stop pressed at the pause
        )
    assert paused["seen"]
    assert res.interrupt is not None and not res.stopped
    assert subjects(vault)[0] == "fathom: remove old (paused)"
