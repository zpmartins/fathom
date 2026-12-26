"""The ``agents`` group of Fathom's MCP server (F-012): other tools ask
Fathom's agents.

An MCP client (Claude Code, Claude Desktop, another agent) can:

- ``ask(question)``: the main assistant answers, as in Chat;
- ``run_agent(agent, task)`` or ``agent_<name>(task)``: one agent the owner
  offered to other tools (``mcp_expose: true``) works on the task;
- ``run_routine(name)``: run a routine now, as its schedule would;
- ``agent_status(thread_id)``: the answer, once a call that waited for the
  owner has gone on.

Each ask or agent call is a model turn on a new thread of the owner's session
(``mcp-<client>-<id>``), so it shows in Chat and its questions show in
Waiting for you. The request comes from another program, so the thread is
marked as having read outside content (F-044) before the turn starts: every
step that would send or change something outside the vault asks the owner,
even when its tool is set to Run.

A turn needs the session that ``fathom serve`` holds, so agent calls run only
over HTTP (``/mcp`` in ``fathom serve``). Over stdio (``fathom mcp``) they
answer how to connect instead. A call made while another turn runs is not
queued: it answers "busy" and the client tries again.
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar

AGENT_TOOLS = ("ask", "run_agent", "run_routine", "agent_status")
THREAD_PREFIX = "mcp-"
THREAD_RE = re.compile(r"mcp-[a-z0-9-]{1,40}-[0-9a-f]{12}")
MAX_REQUEST = 8000
MAX_EXPOSED = 30  # agent_<name> tools listed at most

T = TypeVar("T")
# Runs ``fn(session)`` while holding the server's turn lock; raises Busy when
# another turn holds it.
Turner = Callable[[Callable[[Any], T]], T]

NO_SERVER = (
    "Not run: agent calls need `fathom serve`. Connect this client to Fathom "
    "over HTTP at http://127.0.0.1:8765/mcp with the token from "
    "`fathom mcp token`, instead of `fathom mcp` (stdio)."
)
BUSY = "Not run: Fathom is busy with another turn. Try again in a minute."


# Routine threads a run_routine call started in this process: agent_status
# reads only these (a routine's thread can hold what it read from mail).
_routine_threads: set[str] = set()


class Busy(Exception):
    """Another turn holds the session."""


class AgentCallError(Exception):
    """A call the client must change (an unknown agent, an empty task)."""


def agents_listing(home: Path) -> list[dict[str, Any]]:
    from fathom.core.settings import list_agents

    return list(list_agents(home)["agents"])


def exposed_agents(home: Path) -> dict[str, str]:
    """``{name: description}`` of the enabled agents with ``mcp_expose: true``."""
    out: dict[str, str] = {}
    for a in agents_listing(home):
        if a.get("enabled", True) and a.get("mcp_expose"):
            out[str(a["name"])] = str(a.get("description") or "")
    return dict(sorted(out.items())[:MAX_EXPOSED])


def _slug(client: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", client.lower()).strip("-")
    return (s or "client")[:24].strip("-") or "client"


def new_thread(client: str) -> str:
    return f"{THREAD_PREFIX}{_slug(client)}-{uuid.uuid4().hex[:12]}"


def source_label(client: str) -> str:
    return f"MCP client {client}"


def _mark_outside(home: Path, thread: str, client: str) -> None:
    from fathom.core.outside_content import OutsideContentGuard

    OutsideContentGuard(Path(home) / "state.sqlite").mark(
        thread, source_label(client), "fathom-mcp"
    )


def _task(text: str) -> str:
    text = (text or "").strip()
    if not text:
        raise AgentCallError("Not run: the request is empty.")
    if len(text) > MAX_REQUEST:
        raise AgentCallError(
            f"Not run: the request is {len(text):,} characters; the most is {MAX_REQUEST:,}."
        )
    return text


def _waiting(thread: str, interrupt: Any) -> dict[str, Any]:
    payload = getattr(interrupt, "payload", {}) or {}
    what = ""
    if getattr(interrupt, "kind", "") == "approval":
        what = str(payload.get("tool") or payload.get("name") or "")
    return {
        "status": "waiting_for_owner",
        "thread_id": thread,
        **({"tool": what} if what else {}),
        "message": (
            "The agent is waiting for the owner in Fathom (Waiting for you). Call "
            f'agent_status("{thread}") later for the answer.'
        ),
    }


def _done(thread: str, reply: str | None) -> dict[str, Any]:
    return {"status": "done", "thread_id": thread, "answer": reply or ""}


def call(
    home: Path,
    turner: Turner | None,
    client: str,
    task: str,
    agent: str | None = None,
) -> str:
    """Ask the main assistant (no ``agent``) or one exposed agent; JSON text."""
    if turner is None:
        return NO_SERVER
    try:
        text = _task(task)
        if agent is not None:
            offered = exposed_agents(home)
            if agent not in offered:
                names = ", ".join(offered) or "none yet"
                raise AgentCallError(
                    f"Not run: '{agent}' is not an agent Fathom offers to other "
                    f"tools. Offered: {names}. The owner offers one in Settings → "
                    "Agents (Offer to other tools)."
                )
    except AgentCallError as e:
        return str(e)
    from fathom.core.dry_run import request_text

    thread = new_thread(client)

    def turn(session: Any) -> dict[str, Any]:
        _mark_outside(home, thread, client)  # before the model sees the text
        result = session.send(thread, request_text(agent, text))
        if result.interrupt is not None:
            return _waiting(thread, result.interrupt)
        return _done(thread, result.reply)

    try:
        return json.dumps(turner(turn))
    except Busy:
        return BUSY


def routine(home: Path, turner: Turner | None, name: str) -> str:
    """Run the routine ``name`` now, on its thread for today; JSON text."""
    if turner is None:
        return NO_SERVER
    from fathom.core.routines import discover_routines, routine_thread, run_routine
    from fathom.core.settings import list_routines

    on = {r["name"] for r in list_routines(home)["routines"] if r.get("enabled", True)}
    found = {n: r for n, r in discover_routines(home).items() if n in on}
    if name not in found:
        names = ", ".join(sorted(found)) or "none"
        return f"Not run: no switched-on routine '{name}'. Routines: {names}."
    thread = routine_thread(name)

    def turn(session: Any) -> dict[str, Any]:
        _routine_threads.add(thread)
        result = run_routine(session, found[name])
        if result.interrupt is not None:
            return _waiting(thread, result.interrupt)
        return _done(thread, result.reply)

    try:
        return json.dumps(turner(turn))
    except Busy:
        return BUSY


def status(turner: Turner | None, thread_id: str) -> str:
    """Where a thread an MCP call started stands; JSON text."""
    if turner is None:
        return NO_SERVER
    thread_id = (thread_id or "").strip()
    if not (THREAD_RE.fullmatch(thread_id) or thread_id in _routine_threads):
        return "Not found: give the thread_id an ask, agent or routine call returned."

    def look(session: Any) -> dict[str, Any]:
        from fathom.core.workflows import _last_reply

        messages = session.messages(thread_id)
        if not messages:
            return {"status": "unknown", "thread_id": thread_id}
        pending = session.pending(thread_id)
        if pending is not None:
            return _waiting(thread_id, pending)
        return _done(thread_id, _last_reply(messages))

    try:
        return json.dumps(turner(look))
    except Busy:
        return BUSY
