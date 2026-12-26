"""Streamed turns in the web UI (SSE) and Stop. Offline."""

# ruff: noqa: F811
from __future__ import annotations

import json
import threading

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from test_mcp_agents import call
from test_mcp_agents import fathom_env as base_env  # noqa: F401

from fathom.core.secrets import set_secret
from fathom.web.app import create_app
from fathom.web.stream import ReplyBuffer

TOKEN = "test-token-123456"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
SECRET = "s3cr3t-value-98765"


@pytest.fixture
def env(base_env):
    return base_env


@pytest.fixture
def client(env):
    with TestClient(create_app(env.home, TOKEN)) as c:
        c.headers.update(AUTH)
        yield c


def events(response) -> list[dict]:
    assert response.headers["content-type"].startswith("text/event-stream")
    out = []
    for block in response.text.split("\n\n"):
        if block.startswith("data: "):
            out.append(json.loads(block[6:]))
    return out


def test_streamed_turn_sends_steps_reply_and_done(env, client):
    env.model.script.extend(
        [
            call("ls", {"path": "/vault/wiki"}, "l1"),
            AIMessage("All filed."),
        ]
    )
    tid = client.post("/api/threads").json()["id"]
    r = client.post(
        f"/api/threads/{tid}/messages?stream=true", json={"text": "look around"}
    )
    assert r.status_code == 200
    ev = events(r)
    kinds = [e["type"] for e in ev]
    assert kinds[0] == "tool_call" and ev[0]["name"] == "ls"
    assert "tool_result" in kinds
    replies = [e for e in ev if e["type"] == "reply"]
    assert replies and replies[-1]["text"] == "All filed."
    done = ev[-1]
    assert done["type"] == "done" and done["reply"] == "All filed."
    assert done["stopped"] is False and done["thread_id"] == tid
    # the thread shows the same messages as after a plain turn
    msgs = client.get(f"/api/threads/{tid}").json()["messages"]
    assert msgs[-1]["text"] == "All filed."


def test_streamed_turn_refused_while_waiting(env, client):
    env.model.script.extend(
        [call("ask_user", {"questions": ["Which one?"]}, "q1"), AIMessage("ok")]
    )
    tid = client.post("/api/threads").json()["id"]
    ev = events(
        client.post(f"/api/threads/{tid}/messages?stream=1", json={"text": "x"})
    )
    assert ev[-1]["type"] == "done" and ev[-1]["interrupt"]["kind"] == "question"
    ev = events(
        client.post(f"/api/threads/{tid}/messages?stream=1", json={"text": "y"})
    )
    assert ev == [
        {
            "type": "error",
            "status": 409,
            "detail": "this thread is waiting for an answer",
        }
    ]
    # answering streams too
    ev = events(
        client.post(
            f"/api/approvals/{tid}?stream=1",
            json={"value": {"answers": ["the first"]}},
        )
    )
    assert ev[-1]["type"] == "done" and ev[-1]["reply"] == "ok"


def test_secrets_are_masked_in_every_event(env, client):
    set_secret(env.home, "SOME_KEY", SECRET)
    env.model.script.extend(
        [
            call("ls", {"path": f"/vault/{SECRET}"}, "l1"),
            AIMessage(f"the key is {SECRET} indeed"),
        ]
    )
    tid = client.post("/api/threads").json()["id"]
    r = client.post(f"/api/threads/{tid}/messages?stream=1", json={"text": "x"})
    assert SECRET not in r.text
    assert events(r)[-1]["reply"] == "the key is *** indeed"


def test_reply_buffer_holds_back_a_split_secret():
    secret = "abcdef1234"
    buf = ReplyBuffer(lambda s: s.replace(secret, "***"), len(secret) - 1, every=0)
    tokens = ["key: ", "abcde", "f1234", " and then some more words"]
    shown = [buf.add("m", t)["text"] for t in tokens]
    assert all("abc" not in s for s in shown)
    assert shown[-1].startswith("key: *** and then")


def test_stop_ends_a_running_turn(env, client, monkeypatch):
    from fathom.core import session as session_mod

    started = threading.Event()
    release = threading.Event()
    real = session_mod._step_events

    def slow(update, depth):
        out = list(real(update, depth))
        if any(e["type"] == "tool_result" for e in out):
            started.set()
            release.wait(5)
        return out

    monkeypatch.setattr(session_mod, "_step_events", slow)
    env.model.script.extend(
        [
            call("ls", {"path": "/vault/wiki"}, "l1"),
            call("ls", {"path": "/vault/raw"}, "l2"),
            AIMessage("never"),
        ]
    )
    tid = client.post("/api/threads").json()["id"]
    client.get(f"/api/threads/{tid}")  # seen once, as the UI has
    assert client.post(f"/api/threads/{tid}/stop").status_code == 404
    out: dict = {}

    def run() -> None:
        out["r"] = client.post(
            f"/api/threads/{tid}/messages?stream=1", json={"text": "go"}
        )

    t = threading.Thread(target=run)
    t.start()
    assert started.wait(5)
    assert client.get(f"/api/threads/{tid}").json()["running"] is True
    assert client.post(f"/api/threads/{tid}/stop").json() == {"stopping": True}
    release.set()
    t.join(10)
    ev = events(out["r"])
    assert ev[-1]["type"] == "done" and ev[-1]["stopped"] is True
    assert ev[-1]["reply"] is None
    assert [e["name"] for e in ev if e["type"] == "tool_call"] == ["ls"]
    assert client.get(f"/api/threads/{tid}").json()["running"] is False


def test_reply_buffer_never_shows_a_secret_prefix_in_a_short_reply():
    secret = "SECRETVALUE0123456789"
    buf = ReplyBuffer(lambda s: s.replace(secret, "***"), len(secret) - 1, every=0)
    shown = [buf.add("m", ch)["text"] for ch in secret]
    assert all("SEC" not in t for t in shown)
    assert "SEC" not in buf.add("m", " and the rest of a long answer")["text"]


def test_a_long_tool_result_is_masked_before_it_is_shortened(env, client):
    set_secret(env.home, "SOME_KEY", SECRET)
    page = env.vault / "wiki" / "long.md"
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text("x" * 1990 + SECRET + "\n", encoding="utf-8")
    env.model.script.extend(
        [
            call("read_file", {"file_path": "/vault/wiki/long.md", "limit": 5}, "r1"),
            AIMessage("done"),
        ]
    )
    tid = client.post("/api/threads").json()["id"]
    r = client.post(f"/api/threads/{tid}/messages?stream=1", json={"text": "read"})
    assert SECRET[:8] not in r.text
    thread = client.get(f"/api/threads/{tid}").text
    assert SECRET[:8] not in thread


def test_stop_while_waiting_for_the_lock_never_starts_the_turn(env, client):
    app_state = client.app.state.web
    tid = client.post("/api/threads").json()["id"]
    out: dict = {}
    with app_state.turn_lock:

        def run() -> None:
            out["r"] = client.post(
                f"/api/threads/{tid}/messages?stream=1", json={"text": "go"}
            )

        t = threading.Thread(target=run)
        t.start()
        for _ in range(100):
            if tid in app_state.stops.running():
                break
            threading.Event().wait(0.05)
        assert client.post(f"/api/threads/{tid}/stop").json() == {"stopping": True}
    t.join(10)
    ev = events(out["r"])
    assert ev == [
        {
            "type": "done",
            "thread_id": tid,
            "reply": None,
            "interrupt": None,
            "commit": None,
            "warnings": [],
            "stopped": True,
        }
    ]
    assert env.model.seen == []


def test_reply_buffer_reports_at_most_every_interval():
    now = [0.0]
    buf = ReplyBuffer(lambda s: s, 0, every=1.0, clock=lambda: now[0])
    assert buf.add("m", "a") == {"type": "reply", "id": "m", "text": "a"}
    assert buf.add("m", "b") is None
    assert buf.add("m", "c") is None
    assert buf.flush() == {"type": "reply", "id": "m", "text": "abc"}
    assert buf.flush() is None
    now[0] = 2.0
    assert buf.add("m", "d")["text"] == "abcd"


def test_one_streamed_turn_per_thread_and_running_without_a_cache(env, client):
    app_state = client.app.state.web
    tid = client.post("/api/threads").json()["id"]
    flag = app_state.stops.start(tid)  # a turn is under way on this thread
    try:
        r = client.post(f"/api/threads/{tid}/messages?stream=1", json={"text": "x"})
        assert r.status_code == 409
        with app_state.turn_lock:  # it holds the session; never read before
            body = client.get(f"/api/threads/{tid}").json()
        assert body["running"] is True and body["busy"] is True
    finally:
        app_state.stops.end(tid, flag)
