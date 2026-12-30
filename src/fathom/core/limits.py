"""Token limits and model caps that ask the owner (F-052).

``TokenLimits`` is a middleware on every agent. Before each model call it looks
at what is used so far (``usage.sqlite``) and at the limits that cover the call:

- ``budget.request_tokens``: one request, all its agents together;
- ``budget.agents.<name>``: one agent, per request and per month;
- ``models.<profile>.cap``: one model per month, in tokens or US dollars.

A request is one message to Fathom with everything it sets off, across
approvals and restarts (``usage.REQUEST_KEY``). When a limit is reached the turn
pauses with a ``limit`` interrupt, and the owner chooses:

- ``go_on``: this agent continues on its own model with some more room, once;
- ``handover``: the main agent finishes the work. The prompt names its model
  and price: work never moves to another model without this answer;
- ``stop``: the request ends here. No agent calls a model for it again.

Anything else counts as ``stop``. The check is a graph node of its own, so a
resume repeats no model or tool call. Like the monthly budget it runs before a
call: a call under way (or several at once) can go over the limit.

A dry run cannot wait for an answer and a call outside a turn has no thread to
wait in: those end with ``BudgetExceeded``. ``budget.monthly_usd`` stays a hard
stop, in ``usage.UsageMeter``.
"""

from __future__ import annotations

import contextlib
import logging
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from langchain.agents.middleware import AgentMiddleware, hook_config
from langchain_core.messages import AIMessage
from langgraph.config import get_config
from langgraph.types import interrupt

from fathom.core import usage
from fathom.core.config import FathomConfig, ModelProfile, load_config
from fathom.core.usage import MAIN_AGENT, REQUEST_KEY, BudgetExceeded, month_of

log = logging.getLogger("fathom.limits")

ANSWERS = ("go_on", "handover", "stop")
# "Go on" past a monthly limit adds this share of it, then asks again; past a
# request's limit it adds the limit once more.
MONTH_STEP = 0.1

_SCHEMA = """
CREATE TABLE IF NOT EXISTS limit_grants (
  name TEXT NOT NULL,
  period TEXT NOT NULL,
  ceiling REAL NOT NULL,
  PRIMARY KEY (name, period)
);
CREATE TABLE IF NOT EXISTS limit_stops (request TEXT PRIMARY KEY);
"""


@dataclass(frozen=True)
class Reached:
    """One limit that a call would go over."""

    name: str  # e.g. "agent:librarian"
    period: str  # the request id or the month
    used: float
    limit: float  # the ceiling in force: the setting, or more after "go on"
    step: float  # what "go on" adds
    what: str
    usd: bool = False

    def amount(self, n: float) -> str:
        return f"${n:,.2f}" if self.usd else f"{round(n):,} tokens"

    @property
    def text(self) -> str:
        return (
            f"{self.what}: {self.amount(self.used)} used of {self.amount(self.limit)}"
        )


@contextlib.contextmanager
def _db(home: Path) -> Iterator[sqlite3.Connection]:
    with usage._db(home) as conn:
        conn.executescript(_SCHEMA)
        yield conn


def agent_label(agent: str) -> str:
    return "the main agent" if agent == MAIN_AGENT else f"agent {agent}"


def reached(
    home: Path, cfg: FathomConfig, agent: str, profile: str, request: str | None
) -> list[Reached]:
    """The limits that cover a call by ``agent`` on ``profile`` and are used up."""
    month = month_of()
    own = cfg.budget.agents.get(agent)
    model = cfg.models.get(profile)
    cap = model.cap if model else None
    who = agent_label(agent)
    # name, period, limit, what, filters of the calls that count, in dollars?
    checks: list[tuple[str, str, float | None, str, dict[str, str], bool]] = []
    if request:
        by_request = {"request": request}
        checks.append(
            (
                "request",
                request,
                cfg.budget.request_tokens,
                "This request, all agents together",
                by_request,
                False,
            )
        )
        if own:
            checks.append(
                (
                    f"request:{agent}",
                    request,
                    own.request_tokens,
                    f"This request, {who}",
                    by_request | {"agent": agent},
                    False,
                )
            )
    if own:
        checks.append(
            (
                f"agent:{agent}",
                month,
                own.monthly_tokens,
                f"This month, {who}",
                {"month": month, "agent": agent},
                False,
            )
        )
    if cap:
        by_model = {"month": month, "profile": profile}
        what = f"This month, model {profile}"
        checks += [
            (f"model:{profile}", month, cap.monthly_tokens, what, by_model, False),
            (f"model-usd:{profile}", month, cap.monthly_usd, what, by_model, True),
        ]
    checks = [c for c in checks if c[2] is not None]
    if not checks:
        return []
    out = []
    with _db(home) as conn:
        for name, period, limit, what, filters, usd in checks:
            if limit is None:
                continue
            row = conn.execute(
                "SELECT ceiling FROM limit_grants WHERE name = ? AND period = ?",
                (name, period),
            ).fetchone()
            ceiling = max(float(limit), row[0]) if row else float(limit)
            used = usage.used(conn, cost=usd, **filters)
            if used >= ceiling:
                step = float(limit) * (MONTH_STEP if period == month else 1)
                out.append(Reached(name, period, used, ceiling, step, what, usd))
    return out


def grant(home: Path, limits: list[Reached]) -> None:
    """Room to go on: each limit now ends ``step`` past what is used."""
    with _db(home) as conn:
        for r in limits:
            conn.execute(
                "INSERT OR REPLACE INTO limit_grants VALUES (?, ?, ?)",
                (r.name, r.period, r.used + r.step),
            )


def stop(home: Path, request: str) -> None:
    with _db(home) as conn:
        conn.execute("INSERT OR IGNORE INTO limit_stops VALUES (?)", (request,))


def stopped(home: Path, request: str) -> bool:
    with _db(home) as conn:
        row = conn.execute(
            "SELECT 1 FROM limit_stops WHERE request = ?", (request,)
        ).fetchone()
    return row is not None


def model_label(name: str, profile: ModelProfile | None) -> str:
    """``fast (openai:x), $0.25 in and $1.25 out per million tokens``."""
    if profile is None:
        return name
    price = profile.price
    cost = (
        f"${price.input:g} in and ${price.output:g} out per million tokens"
        if price
        else "no price set"
    )
    return f"{name} ({profile.provider}:{profile.model}), {cost}"


def refuse(limits: list[Reached]) -> BudgetExceeded:
    return BudgetExceeded(
        "limit reached. "
        + "; ".join(r.text for r in limits)
        + ". Raise it in Settings → Usage (agents, requests) or Settings → Keys & "
        "models (models)."
    )


STOP_REPLY = (
    "Stopped at a token limit, as you chose. What was done so far is kept. Send "
    "another message to go on."
)
_STOP_NOTE = (
    "Not finished: this agent reached a token limit and the owner stopped the "
    "request. If the owner asks to go on, give the work to this agent again; do "
    "not do it yourself or give it to another agent unless the owner says so."
)
_HANDOVER_NOTE = (
    "Not finished: this agent reached a token limit. The owner agreed that you, "
    "the main agent, finish this task yourself with your own tools. Do not give "
    "it to another agent."
)


def _end(text: str) -> dict[str, Any]:
    return {"jump_to": "end", "messages": [AIMessage(text)]}


class TokenLimits(AgentMiddleware):
    """Asks the owner before a model call that a limit does not cover."""

    def __init__(self, home: Path, cfg: FathomConfig, agent: str, profile: str) -> None:
        super().__init__()
        self.home = Path(home)
        self.cfg = cfg
        self.agent = agent
        self.profile = profile
        self._seen: tuple[int, int] | None = None

    def _refresh(self) -> None:
        """Take up limits saved while the session is open; a broken config
        keeps the last good ones."""
        with contextlib.suppress(Exception):
            st = (self.home / "config.yaml").stat()
            sig = (st.st_mtime_ns, st.st_size)
            if sig != self._seen:
                self.cfg = load_config(self.home)
                self._seen = sig

    def _handover(self, limits: list[Reached], request: str) -> str | None:
        """The main agent's model, when it could finish this agent's work."""
        if self.agent == MAIN_AGENT or any(r.name == "request" for r in limits):
            return None
        main = self.cfg.orchestrator.model
        if reached(self.home, self.cfg, MAIN_AGENT, main, request):
            return None
        return model_label(main, self.cfg.models.get(main))

    @hook_config(can_jump_to=["end"])
    def before_model(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        from fathom.core import dummy
        from fathom.core.dry_run import is_dry

        config = get_config()
        request = (config.get("metadata") or {}).get(REQUEST_KEY)
        if not request or not usage.ENABLED or dummy.enabled():
            return None
        self._refresh()
        main = self.agent == MAIN_AGENT
        try:
            if stopped(self.home, request):
                return _end(STOP_REPLY if main else _STOP_NOTE)
            limits = reached(self.home, self.cfg, self.agent, self.profile, request)
            handover = self._handover(limits, request) if limits else None
        except (sqlite3.Error, OSError) as e:  # an unreadable log never stops a turn
            log.warning("could not check the token limits (%s)", type(e).__name__)
            return None
        if not limits:
            return None
        if is_dry((config.get("configurable") or {}).get("thread_id")):
            raise refuse(limits)
        # One question per run of this node, whatever number of limits: a
        # resume matches answers to ``interrupt`` calls by their order.
        answer = interrupt(
            {
                "type": "limit",
                "agent": self.agent,
                "model": model_label(self.profile, self.cfg.models.get(self.profile)),
                "limits": [r.text for r in limits],
                "more": " and ".join(dict.fromkeys(r.amount(r.step) for r in limits)),
                "handover": handover,
            }
        )
        kind = answer.get("type") if isinstance(answer, dict) else None
        if kind == "go_on":
            grant(self.home, limits)
            return None
        if kind == "handover" and handover:
            return _end(_HANDOVER_NOTE)
        stop(self.home, request)
        return _end(STOP_REPLY if main else _STOP_NOTE)

    @hook_config(can_jump_to=["end"])
    async def abefore_model(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        return self.before_model(state, runtime)
