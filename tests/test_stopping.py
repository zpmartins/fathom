"""Stopping ``fathom serve``: what is said, a second Ctrl-C, MCP clients."""

# ruff: noqa: F811
from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import textwrap
import threading
import time

import httpx
import pytest
from test_mcp_agents import fathom_env as base_env  # noqa: F401

from fathom.cli import stopping
from fathom.web.app import WebState
from fathom.web.server import WebServer
from fathom.web.stream import CHAT, TurnStops


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, s: float) -> None:
        self.now += s


def told(until: float, unfinished, can_press: bool = True) -> list[str]:
    clock, said = Clock(), []
    stopping.wait_and_tell(
        lambda: clock.now < until,
        lambda: unfinished(clock.now),
        said.append,
        can_press,
        clock,
        clock.sleep,
    )
    return said


def test_a_quick_stop_is_not_explained():
    assert told(0.5, lambda _t: ["a chat reply"]) == ["Fathom has stopped."]


def test_the_wait_is_explained_and_kept_current():
    said = told(
        75, lambda t: ["a chat reply", "x"] if t < 45 else ["x"]
    )
    assert said[0].startswith("Waiting for a chat reply and x to finish")
    assert "Ctrl+C again" in said[1]
    assert said[2].startswith("Still waiting for a chat reply and x (10 s)")
    assert said[3].startswith("Still waiting for a chat reply and x (4")
    assert said[4].startswith("Still waiting for x (4")  # it changed
    assert said[5:] == ["Fathom has stopped."]


def test_a_passing_change_and_a_missing_terminal():
    """The last moments of a stop are not announced; logs get no key hint."""
    said = told(6, lambda t: ["a"] if t < 5.5 else ["b"], can_press=False)
    assert len(said) == 2 and not any("Ctrl" in line for line in said)


def test_ctrl_c_once_raises_twice_quits(monkeypatch):
    quits = []
    monkeypatch.setattr(stopping, "quit_now", lambda: quits.append(1))
    now = [100.0]
    monkeypatch.setattr(stopping.time, "monotonic", lambda: now[0])
    c = stopping.CtrlC()
    with pytest.raises(KeyboardInterrupt):
        c._handle(signal.SIGINT, None)
    now[0] += 0.1  # the same press, passed on by a parent process
    c._handle(signal.SIGINT, None)
    assert not quits
    now[0] += 1
    c._handle(signal.SIGINT, None)
    assert quits == [1]


def test_ctrl_c_after_sigterm_quits(monkeypatch):
    quits = []
    monkeypatch.setattr(stopping, "quit_now", lambda: quits.append(1))
    c = stopping.CtrlC()
    c.stopping = True  # SIGTERM came first
    c._handle(signal.SIGINT, None)
    assert quits == [1]


SERVE = """
    import threading, time
    from datetime import datetime
    from apscheduler.schedulers.background import BackgroundScheduler
    from fathom.cli import app as cli

    def job():
        print("started", flush=True)
        time.sleep(60)

    sched = BackgroundScheduler()
    sched.add_job(job, "interval", hours=1, next_run_time=datetime.now(), id="r", name="daily-brief",
                  misfire_grace_time=60)
    sched.start(paused=True)
    cli._stdout_is_terminal = lambda: True
    cli._serve_until_interrupted(sched)
"""


@pytest.mark.skipif(os.name == "nt", reason="POSIX signals")
def test_second_ctrl_c_ends_a_process_with_a_stuck_job():
    p = subprocess.Popen(
        [sys.executable, "-u", "-c", textwrap.dedent(SERVE)],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    assert p.stdout is not None
    # A stuck process must fail the test, not hang it.
    guard = threading.Timer(30, p.kill)
    guard.start()
    try:
        for line in p.stdout:
            if "started" in line:
                break
        p.send_signal(signal.SIGINT)
        seen = ""
        for line in p.stdout:
            seen += line
            if "Ctrl+C again" in line:
                break
        assert 'Waiting for the scheduled job "daily-brief" to finish' in seen
        assert p.poll() is None
        p.send_signal(signal.SIGINT)
        rest = p.stdout.read()
        assert p.wait() == 130
        assert "Quit without waiting" in rest
    finally:
        guard.cancel()
        p.kill()
        p.wait()


def test_a_closed_output_does_not_cut_the_wait_short():
    from datetime import datetime

    from apscheduler.schedulers.background import BackgroundScheduler

    started, finished = threading.Event(), threading.Event()

    def job() -> None:
        started.set()
        time.sleep(1.2)
        finished.set()

    def broken(_text: str) -> None:
        raise SystemExit(1)  # what Rich does on a broken pipe

    sched = BackgroundScheduler()
    sched.add_job(job, "interval", hours=1, next_run_time=datetime.now())
    sched.start()
    assert started.wait(5)
    stopping.stop_serving(sched, None, broken, can_press=False)
    assert finished.is_set() and not sched.running


def test_unfinished_turns_in_words(tmp_path):
    state = WebState(tmp_path, lambda _home: None)  # type: ignore[arg-type,return-value]
    state._take_up_model = lambda: None  # type: ignore[method-assign]
    state.turn_lock._before_turn = lambda: None
    assert state.unfinished() == []
    with state.turn_lock.turn("a workflow run"):
        assert state.unfinished() == ["a workflow run"]
        flag = state.stops.start("t1")  # waits for the workflow
        assert state.unfinished() == ["a chat reply", "a workflow run"]
    with state.turn_lock.turn(CHAT):
        state.stops.note({"type": "tool_call", "name": "search_wiki"})
        assert state.unfinished() == ["a chat reply (using search_wiki)"]
        state.stops.note({"type": "tool_result", "name": "search_wiki"})
        assert state.unfinished() == ["a chat reply"]
    assert flag is not None
    state.stops.end("t1", flag)
    assert state.unfinished() == []


def test_two_chats_are_counted():
    stops = TurnStops()
    stops.start("a")
    stops.start("b")
    assert stops.unfinished() == "2 chat replies"


INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "t", "version": "1"},
    },
}
LISTEN = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "subscriptions/listen",
    "params": {
        "notifications": {"toolsListChanged": True},
        "_meta": {
            "io.modelcontextprotocol/protocolVersion": "2026-07-28",
            "io.modelcontextprotocol/clientInfo": {"name": "t", "version": "1"},
            "io.modelcontextprotocol/clientCapabilities": {},
        },
    },
}


@pytest.mark.parametrize("protocol", ["2025-06-18", "2026-07-28"])
def test_a_listening_mcp_client_does_not_hold_up_a_stop(base_env, protocol):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    web = WebServer(base_env.home, "ui", "127.0.0.1", port, mcp_token="mcp")
    web.start()
    url = f"http://127.0.0.1:{port}/mcp"
    headers = {
        "Authorization": "Bearer mcp",
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": protocol,
    }
    try:
        with httpx.Client(trust_env=False, timeout=20) as client:
            if protocol == "2025-06-18":
                r = client.post(url, headers=headers, json=INIT)
                headers["Mcp-Session-Id"] = r.headers["mcp-session-id"]
                request = client.build_request("GET", url, headers=headers)
            else:
                headers["Mcp-Method"] = "subscriptions/listen"
                request = client.build_request("POST", url, headers=headers, json=LISTEN)
            stream = client.send(request, stream=True)
            assert stream.status_code == 200
            time.sleep(0.3)
            assert web.running() and web.unfinished()
            web.begin_stop()
            web.thread.join(10)
            assert not web.running() and web.unfinished() == []
            stream.close()
    finally:
        web.server.force_exit = True
        web.stop()
