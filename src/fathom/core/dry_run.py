"""Agent dry run: what an agent would read, call and write, without doing it.

A dry run is an ordinary turn on a thread whose id starts with
``DRY_PREFIX``. The approval middleware sees that prefix (subagents share
their parent's thread) and, for every tool call:

- works out the decision a real run would get (the policy, the per-tool MCP
  settings, the locked floors, the outside-content guard), exactly as usual;
- **runs** it only when it is a built-in read of the vault (``DRY_READS``,
  source ``builtin``) that the policy allows, so the agent sees real pages,
  and the subagent hand-off (``task``) and the to-do list of the turn;
- otherwise does **not** run it: the agent gets a short "dry run, not done"
  result that says what a real run would do (run, ask you, or block), and
  is told to carry on as if it had worked;
- records a step either way.

Nothing waits for the owner (no approval card, no ``ask_user`` question),
nothing is written to the vault or sent anywhere, and the audit log is not
touched. The model is still called: a dry run spends tokens like a turn.
The thread is deleted afterwards, so it is not listed with the chats.
"""

from __future__ import annotations

import json
import secrets
import threading
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from fathom.core.session import FathomSession

DRY_PREFIX = "dryrun-"
MAX_STEPS = 200
MAX_ARGS = 600
MAX_MESSAGE = 4000
# Built-in tools that only read the vault (or the turn's own state): a dry
# run runs these, so the agent works from the real pages.
DRY_READS = frozenset(
    {
        "ls",
        "read_file",
        "glob",
        "grep",
        "search_wiki",
        "related",
        "graph_neighbors",
        "lint_scan",
        "claims_check",
        "claims_as_of",
        "code_status",
        "code_read",
        "code_analysis",
        "working_notes",
        "list_actions",
        "status_check",
        "find_duplicates",
        "meeting_gaps",
        "read_transcript",
        "list_systems",
    }
)
# Not reads, but they change nothing outside the turn: the hand-off to a
# subagent (whose own calls are dry too) and the turn's own to-do list.
DRY_PASS = frozenset({"task", "write_todos"})
# What a real run would do with a call the policy decided.
WOULD = {"allow": "run", "ask": "ask", "deny": "block"}


class DryRunError(ValueError):
    """A dry run that cannot start (an unknown agent, an empty request)."""


@dataclass
class Step:
    agent: str
    tool: str
    source: str
    args: str  # JSON, secrets masked, cut to MAX_ARGS
    would: str  # run, ask, block
    done: bool  # True: it ran (a vault read, a hand-off)
    reason: str | None = None
    rule: str | None = None
    outside: list[str] = field(default_factory=list)
    # read (ran: a vault read), handoff (ran: task, write_todos), or what a
    # real run would do with a call that did not run: run, ask, block
    kind: str = ""


@dataclass
class Report:
    agent: str | None
    message: str
    thread_id: str
    reply: str | None
    steps: list[Step]
    warnings: list[str] = field(default_factory=list)
    more: int = 0  # steps past MAX_STEPS, not kept

    def counts(self) -> dict[str, int]:
        out = {"read": 0, "run": 0, "ask": 0, "block": 0}
        for s in self.steps:
            if s.kind in out:
                out[s.kind] += 1
        return out

    def to_json(self) -> dict[str, Any]:
        return {
            "agent": self.agent,
            "message": self.message,
            "reply": self.reply,
            "steps": [asdict(s) for s in self.steps],
            "counts": self.counts(),
            "warnings": self.warnings,
            "more": self.more,
        }


_lock = threading.Lock()
_steps: dict[str, list[Step]] = {}
_more: dict[str, int] = {}


def is_dry(thread_id: str | None) -> bool:
    return bool(thread_id) and str(thread_id).startswith(DRY_PREFIX)


def runs_for_real(name: str, source: str, decision: str) -> bool:
    """Does a dry run let this call run? Only allowed built-in reads and the
    hand-off between agents."""
    if source != "builtin" or decision != "allow":
        return False
    return name in DRY_READS or name in DRY_PASS


def _args_text(args: Any) -> str:
    try:
        text = json.dumps(args, ensure_ascii=False, default=str, sort_keys=True)
    except (TypeError, ValueError):
        text = str(args)
    return text if len(text) <= MAX_ARGS else text[: MAX_ARGS - 1] + "…"


def record(thread_id: str | None, step: Step) -> None:
    if not is_dry(thread_id):
        return
    key = str(thread_id)
    with _lock:
        steps = _steps.setdefault(key, [])
        if len(steps) >= MAX_STEPS:
            _more[key] = _more.get(key, 0) + 1
        else:
            steps.append(step)


def make_step(
    agent: str,
    tool: str,
    source: str,
    args: Any,
    decision: str,
    done: bool,
    reason: str | None = None,
    rule: str | None = None,
    outside: tuple[str, ...] | list[str] = (),
) -> Step:
    would = WOULD.get(decision, "block")
    if done:
        kind = "handoff" if tool in DRY_PASS else "read"
    else:
        kind = would
    return Step(
        agent=agent,
        tool=tool,
        source=source,
        args=_args_text(args),
        would=would,
        done=done,
        reason=reason,
        rule=rule,
        outside=[str(o) for o in outside],
        kind=kind,
    )


def not_done_text(step: Step) -> str:
    """What the agent reads in place of the tool's result."""
    if step.would == "run":
        what = "would run without asking"
    elif step.would == "ask":
        what = "would wait for the owner's approval"
    else:
        what = f"would be blocked ({step.reason or 'by the approval policy'})"
    tail = (
        "Do not try it again; carry on with the rest of the task as if it had "
        "worked, and say in your reply what you would have done."
        if step.would != "block"
        else "Carry on without it, as a real run would have to."
    )
    return f"[dry run] Not done: in a real run, {step.tool} {what}. {tail}"


def _take(thread_id: str) -> tuple[list[Step], int]:
    with _lock:
        return _steps.pop(thread_id, []), _more.pop(thread_id, 0)


def new_thread(label: str) -> str:
    safe = "".join(c if c.isalnum() or c in "-_" else "-" for c in label)[:40]
    return f"{DRY_PREFIX}{safe or 'agent'}-{datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(3)}"


def request_text(agent: str | None, message: str) -> str:
    message = message.strip()
    if agent:
        return f"Use the {agent} agent for this:\n{message}"
    return message


def run(
    session: FathomSession,
    message: str,
    agent: str | None = None,
    *,
    known_agents: Callable[[], set[str]] | None = None,
) -> Report:
    """One dry run: the message (to ``agent`` when named, else to Fathom
    itself) runs as a turn where nothing outside the vault reads is done."""
    message = str(message or "").strip()
    if not message:
        raise DryRunError("say what the agent should do")
    if len(message) > MAX_MESSAGE:
        raise DryRunError(f"the request is longer than {MAX_MESSAGE} characters")
    if agent is not None:
        agent = agent.strip() or None
    if agent is not None and known_agents is not None and agent not in known_agents():
        raise DryRunError(f"no agent named {agent!r}")
    thread_id = new_thread(agent or "fathom")
    text = request_text(agent, message)
    try:
        result = session.send(thread_id, text)
    finally:
        steps, more = _take(thread_id)
        forget_thread(session, thread_id)
    warnings = list(result.warnings or [])
    if result.interrupt is not None:  # a tool that asks by itself
        warnings.append("The run stopped at a question; a dry run answers none.")
    return Report(
        agent=agent,
        message=message,
        thread_id=thread_id,
        reply=result.reply,
        steps=steps,
        warnings=warnings,
        more=more,
    )


def enabled_agents(home: Any) -> set[str]:
    """Names of the agents a dry run can address (enabled ones)."""
    from fathom.core.settings import list_agents

    return {a["name"] for a in list_agents(home)["agents"] if a.get("enabled", True)}


def forget_thread(session: FathomSession, thread_id: str) -> None:
    """Drop the dry run's checkpoints and its outside-content mark."""
    import contextlib

    # The session's connection is shared by request threads: use it only
    # under the checkpointer's lock, as the session itself does.
    with contextlib.suppress(Exception):
        session.checkpointer.delete_thread(thread_id)
    with contextlib.suppress(Exception), session.checkpointer.lock:
        session._conn.execute(
            "DELETE FROM outside_content WHERE thread_id = ?", (thread_id,)
        )
        session._conn.commit()
