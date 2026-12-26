"""The agents group of Fathom's MCP server (F-012): other tools ask Fathom's
agents. Offline: a fake session stands in for the model turn."""

from __future__ import annotations

import json
import threading

import anyio
import pytest
from langchain_core.messages import AIMessage, HumanMessage
from mcp import Client
from mcp.types import Implementation

from fathom.core import demo, mcp_agents
from fathom.core.config import load_config
from fathom.core.mcp_server import build_server, exposed_groups
from fathom.core.outside_content import OutsideContentGuard
from fathom.core.session import PendingInterrupt, SessionResult


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    root = tmp_path_factory.mktemp("mcpagents")
    home = root / "home"
    home.mkdir()
    (home / "config.yaml").write_text(
        f"vault: {root / 'old'}\n"
        "models:\n  main: {provider: anthropic, model: x}\n"
        "orchestrator:\n  model: main\n"
        "search:\n  embedding_profile: null\n",
        encoding="utf-8",
    )
    mp = pytest.MonkeyPatch()
    mp.setenv("FATHOM_HOME", str(home))
    mp.delenv("FATHOM_VAULT", raising=False)
    demo.seed_demo(home, root / "vault")
    mp.undo()
    text = (home / "config.yaml").read_text(encoding="utf-8")
    (home / "config.yaml").write_text(
        text + "\nmcp_server:\n  expose: [read, agents]\n", encoding="utf-8"
    )
    return home


@pytest.fixture
def offered(monkeypatch):
    agents = {"researcher": "Looks things up in the wiki.", "status": "A clash."}
    monkeypatch.setattr(mcp_agents, "exposed_agents", lambda home: dict(agents))
    return agents


class FakeSession:
    """Records sends; answers with ``reply`` or stops at ``interrupt``."""

    def __init__(self, reply: str | None = "Done: three open items.", interrupt=None):
        self.reply = reply
        self.interrupt = interrupt
        self.sent: list[tuple[str, str]] = []
        self.threads: dict[str, list] = {}
        self.waiting: dict[str, PendingInterrupt] = {}

    def send(self, thread, text):
        self.sent.append((thread, text))
        msgs = self.threads.setdefault(thread, [])
        msgs.append(HumanMessage(text))
        if self.interrupt is not None:
            pending = PendingInterrupt(thread, "approval", {"tool": "send_mail"})
            self.waiting[thread] = pending
            return SessionResult(reply=None, interrupt=pending, commit=None)
        msgs.append(AIMessage(self.reply or ""))
        return SessionResult(reply=self.reply, interrupt=None, commit=None)

    def messages(self, thread):
        return list(self.threads.get(thread, []))

    def pending(self, thread):
        return self.waiting.get(thread)


def turner_for(session, busy: bool = False):
    def turner(fn):
        if busy:
            raise mcp_agents.Busy()
        return fn(session)

    return turner


def call(home, tool, args=None, turner=None, client="claude-code"):
    async def go():
        server = build_server(home, turner=turner)
        try:
            async with Client(
                server, client_info=Implementation(name=client, version="1")
            ) as s:
                if tool == "__list__":
                    return [t.name for t in (await s.list_tools()).tools]
                if tool == "__prompts__":
                    return [p.name for p in (await s.list_prompts()).prompts]
                if tool.startswith("prompt:"):
                    res = await s.get_prompt(tool[7:], args or {})
                    return res.messages[0].content.text
                res = await s.call_tool(tool, args or {})
                return "\n".join(c.text for c in res.content)
        finally:
            server.reader.close()

    return anyio.run(go)


def test_the_agents_group_is_built(world):
    on, warnings = exposed_groups(load_config(world))
    assert on == ["read", "agents"] and warnings == []


def test_agent_tools_are_listed_with_one_per_offered_agent(world, offered):
    names = call(world, "__list__")
    for tool in ("ask", "run_agent", "run_routine", "agent_status", "agent_researcher"):
        assert tool in names
    assert names.count("agent_status") == 1  # an agent named "status" is not listed twice


def test_without_fathom_serve_agent_calls_say_how_to_connect(world):
    out = call(world, "ask", {"question": "What is late?"})
    assert out == mcp_agents.NO_SERVER


def test_ask_runs_a_turn_on_a_new_marked_thread(world):
    session = FakeSession()
    out = json.loads(call(world, "ask", {"question": "What is late?"}, turner_for(session)))
    assert out["status"] == "done" and out["answer"] == "Done: three open items."
    thread, text = session.sent[0]
    assert mcp_agents.THREAD_RE.fullmatch(thread) and thread.startswith("mcp-claude-code-")
    assert text == "What is late?" and out["thread_id"] == thread
    guard = OutsideContentGuard(world / "state.sqlite")
    assert guard.sources(thread) == ("MCP client claude-code",)


def test_an_offered_agent_gets_the_task(world, offered):
    session = FakeSession()
    out = json.loads(
        call(world, "agent_researcher", {"task": "find the Atlas risks"}, turner_for(session))
    )
    assert out["status"] == "done"
    assert session.sent[0][1] == "Use the researcher agent for this:\nfind the Atlas risks"
    out = call(world, "run_agent", {"agent": "inbox", "task": "x"}, turner_for(session))
    assert out.startswith("Not run: 'inbox' is not an agent Fathom offers")
    assert "researcher" in out and len(session.sent) == 1


def test_a_turn_that_waits_for_the_owner_is_read_later(world):
    session = FakeSession(interrupt=True)
    out = json.loads(call(world, "ask", {"question": "Mail Ana"}, turner_for(session)))
    assert out["status"] == "waiting_for_owner" and out["tool"] == "send_mail"
    thread = out["thread_id"]
    again = json.loads(call(world, "agent_status", {"thread_id": thread}, turner_for(session)))
    assert again["status"] == "waiting_for_owner"
    # the owner approves in Fathom; the turn goes on and answers
    del session.waiting[thread]
    session.threads[thread].append(AIMessage("Sent to Ana."))
    done = json.loads(call(world, "agent_status", {"thread_id": thread}, turner_for(session)))
    assert done == {"status": "done", "thread_id": thread, "answer": "Sent to Ana."}


def test_agent_status_reads_only_threads_these_calls_start(world):
    session = FakeSession()
    out = call(world, "agent_status", {"thread_id": "web-123"}, turner_for(session))
    assert out.startswith("Not found")


def test_busy_empty_and_long_requests_are_not_run(world):
    session = FakeSession()
    assert call(world, "ask", {"question": "x"}, turner_for(session, busy=True)) == mcp_agents.BUSY
    assert call(world, "ask", {"question": "  "}, turner_for(session)) == "Not run: the request is empty."
    long = "x" * (mcp_agents.MAX_REQUEST + 1)
    assert "the most is" in call(world, "ask", {"question": long}, turner_for(session))
    assert session.sent == []


def test_a_routine_runs_on_its_thread_for_today(world):
    session = FakeSession()
    out = json.loads(call(world, "run_routine", {"name": "daily-brief"}, turner_for(session)))
    assert out["status"] == "done" and out["thread_id"].startswith("routine-daily-brief-")
    assert session.sent[0][1].startswith("Routine 'daily-brief'")
    again = json.loads(call(world, "agent_status", {"thread_id": out["thread_id"]}, turner_for(session)))
    assert again["status"] == "done"
    other = call(world, "agent_status", {"thread_id": "routine-inbox-2026-12-22"}, turner_for(session))
    assert other.startswith("Not found")  # only routine runs these calls started
    out = call(world, "run_routine", {"name": "nope"}, turner_for(session))
    assert out.startswith("Not run: no switched-on routine 'nope'")


def test_the_policy_still_decides(world, tmp_path):
    policy = world / "approvals.yaml"
    saved = policy.read_text(encoding="utf-8")
    try:
        policy.write_text(
            "default: ask\nrules:\n  - {source: fathom-mcp, tool: ask, decision: deny}\n",
            encoding="utf-8",
        )
        session = FakeSession()
        out = call(world, "ask", {"question": "x"}, turner_for(session))
        assert out.startswith("Denied by Fathom's approval policy")
        out = call(world, "run_routine", {"name": "daily-brief"}, turner_for(session))
        assert "{source: fathom-mcp, tool: run_routine, decision: allow}" in out
        assert session.sent == []
    finally:
        policy.write_text(saved, encoding="utf-8")


def test_prompts_come_with_the_read_group(world):
    assert sorted(call(world, "__prompts__")) == [
        "daily-brief",
        "initiative-review",
        "meeting-prep",
    ]
    text = call(world, "prompt:meeting-prep", {"event": "Atlas weekly {x}"})
    assert "Atlas weekly {x}" in text and "get_person" in text


def test_the_web_turner_answers_busy_during_a_turn(tmp_path):
    from fathom.web.app import WebState, _mcp_turner

    state = WebState(tmp_path, lambda home: object())
    turner = _mcp_turner(state)
    assert turner(lambda s: "ran") == "ran"
    started, done = threading.Event(), threading.Event()

    def hold():
        with state.turn_lock.turn():
            started.set()
            done.wait(5)

    t = threading.Thread(target=hold)
    t.start()
    started.wait(5)
    try:
        with pytest.raises(mcp_agents.Busy):
            turner(lambda s: "ran")
    finally:
        done.set()
        t.join()
