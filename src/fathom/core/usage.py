"""Model usage and cost, with a monthly budget cap.

Every chat model Fathom builds carries a ``UsageMeter`` callback. After each
model call it records the tokens the provider reported, and the cost when the
profile has a ``price`` (US dollars per million tokens), in
``<home>/usage.sqlite``. Before each call it checks the month's spend against
``budget.monthly_usd``: once the cap is reached, the call is refused with
``BudgetExceeded`` and the turn or routine stops there, until the next month
or until the cap is raised.

Each call is recorded with its agent and its request: one message to Fathom
with everything it sets off, across approvals and restarts. The session puts
the request's id in the run's metadata (``REQUEST_KEY``). The token limits and
model caps that ask the owner are in ``fathom.core.limits``; here, a model's cap
only refuses a call made outside a turn, which cannot ask.

Only chat models are metered; embeddings (search) are not. A profile without
a price is counted in tokens only and never counts toward the cap.
"""

from __future__ import annotations

import contextlib
import logging
import sqlite3
import threading
from collections.abc import Iterable, Iterator
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.outputs import LLMResult

from fathom.core.config import AgentLimitsCfg, BudgetCfg, ModelProfile, PriceCfg

DB_FILE = "usage.sqlite"
# Run metadata: the request a model call belongs to (the id of its user message).
REQUEST_KEY = "fathom_request"
# The main agent's name (``factory.ORCHESTRATOR``; importing it here would be
# circular). Deep Agents names every other agent in the run's metadata.
MAIN_AGENT = "orchestrator"
# Off while ``fathom demo`` drives its offline scripted model: those calls cost
# nothing and must not be refused by the owner's budget.
ENABLED = True
log = logging.getLogger("fathom.usage")
_lock = threading.Lock()

_SCHEMA = """
CREATE TABLE IF NOT EXISTS calls (
  at TEXT NOT NULL,
  month TEXT NOT NULL,
  day TEXT NOT NULL,
  profile TEXT NOT NULL,
  model TEXT NOT NULL,
  input INTEGER NOT NULL,
  output INTEGER NOT NULL,
  cache_read INTEGER NOT NULL,
  cache_write INTEGER NOT NULL,
  cost REAL,
  thread TEXT,
  agent TEXT,
  request TEXT
);
CREATE INDEX IF NOT EXISTS calls_month ON calls(month);
"""
# Added in F-052: a database from before gets the columns (its rows stay NULL).
_NEW_COLUMNS = ("agent", "request")


class BudgetExceeded(Exception):
    """The month's budget is reached, or a limit where nobody can be asked."""


def month_of(when: datetime | None = None) -> str:
    return (when or datetime.now().astimezone()).strftime("%Y-%m")


@contextlib.contextmanager
def _db(home: Path) -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(Path(home) / DB_FILE, timeout=10)
    try:
        conn.executescript(_SCHEMA)
        _add_columns(conn)
        yield conn
        conn.commit()
    finally:
        conn.close()


def _add_columns(conn: sqlite3.Connection) -> None:
    have = {r[1] for r in conn.execute("PRAGMA table_info(calls)")}
    for column in _NEW_COLUMNS:
        if column in have:
            continue
        try:
            conn.execute(f"ALTER TABLE calls ADD COLUMN {column} TEXT")
        except sqlite3.OperationalError as e:
            # another Fathom process added it first
            if "duplicate column" not in str(e):
                raise
    conn.execute("CREATE INDEX IF NOT EXISTS calls_request ON calls(request)")


def cost_of(price: PriceCfg | None, usage: dict[str, int]) -> float | None:
    """US dollars for one call, or None when the profile has no price."""
    if price is None:
        return None
    cache_read = usage.get("cache_read", 0)
    cache_write = usage.get("cache_write", 0)
    fresh = max(0, usage.get("input", 0) - cache_read - cache_write)
    total = (
        fresh * price.input
        + cache_read
        * (price.cache_read if price.cache_read is not None else price.input)
        + cache_write
        * (price.cache_write if price.cache_write is not None else price.input)
        + usage.get("output", 0) * price.output
    )
    return total / 1_000_000


def _tokens(result: LLMResult) -> dict[str, int] | None:
    """Token counts of one model response, as the provider reported them."""
    for gens in result.generations:
        for gen in gens:
            meta = getattr(getattr(gen, "message", None), "usage_metadata", None)
            if meta:
                details = meta.get("input_token_details") or {}
                # Anthropic reports cache writes split by lifetime (and then
                # cache_creation as 0); take whichever is larger, never both.
                split = int(details.get("ephemeral_5m_input_tokens") or 0) + int(
                    details.get("ephemeral_1h_input_tokens") or 0
                )
                return {
                    "input": int(meta.get("input_tokens") or 0),
                    "output": int(meta.get("output_tokens") or 0),
                    "cache_read": int(details.get("cache_read") or 0),
                    "cache_write": max(int(details.get("cache_creation") or 0), split),
                }
    usage = (result.llm_output or {}).get("token_usage") or {}
    if usage:
        return {
            "input": int(usage.get("prompt_tokens") or 0),
            "output": int(usage.get("completion_tokens") or 0),
            "cache_read": 0,
            "cache_write": 0,
        }
    return None


def record(
    home: Path,
    profile: str,
    model: str,
    usage: dict[str, int],
    cost: float | None,
    thread: str | None = None,
    when: datetime | None = None,
    agent: str = "",
    request: str | None = None,
) -> None:
    when = when or datetime.now().astimezone()
    with _lock, _db(home) as conn:
        conn.execute(
            "INSERT INTO calls (at, month, day, profile, model, input, output,"
            " cache_read, cache_write, cost, thread, agent, request)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                when.isoformat(timespec="seconds"),
                month_of(when),
                when.strftime("%Y-%m-%d"),
                profile,
                model,
                usage.get("input", 0),
                usage.get("output", 0),
                usage.get("cache_read", 0),
                usage.get("cache_write", 0),
                cost,
                thread,
                agent,
                request,
            ),
        )


def month_cost(home: Path, month: str | None = None) -> float:
    path = Path(home) / DB_FILE
    if not path.exists():
        return 0.0
    with _db(home) as conn:
        row = conn.execute(
            "SELECT COALESCE(SUM(cost), 0) FROM calls WHERE month = ?",
            (month or month_of(),),
        ).fetchone()
    return float(row[0])


def budget_state(home: Path, budget: BudgetCfg, month: str | None = None) -> dict:
    """``{"cap", "spent", "share", "level"}``; level is ok, warn or over."""
    spent = month_cost(home, month)
    cap = budget.monthly_usd
    if cap is None:
        return {"cap": None, "spent": spent, "share": None, "level": "ok"}
    share = spent / cap
    level = "over" if share >= 1 else "warn" if share >= budget.warn_at else "ok"
    return {"cap": cap, "spent": spent, "share": share, "level": level}


def check_budget(home: Path, budget: BudgetCfg) -> None:
    """Raise ``BudgetExceeded`` when this month's spend has reached the cap."""
    state = budget_state(home, budget)
    if state["level"] == "over":
        raise BudgetExceeded(
            f"monthly model budget reached: ${state['spent']:.2f} of "
            f"${state['cap']:.2f} spent in {month_of()}. Raise budget.monthly_usd "
            "in config.yaml (or Settings → Usage) to continue this month."
        )


def used(
    conn: sqlite3.Connection,
    *,
    cost: bool = False,
    month: str | None = None,
    request: str | None = None,
    agent: str | None = None,
    profile: str | None = None,
) -> float:
    """Tokens (input and output), or US dollars, of the calls that match."""
    tokens, dollars = conn.execute(
        "SELECT COALESCE(SUM(input + output), 0), COALESCE(SUM(cost), 0) FROM calls"
        " WHERE (:month IS NULL OR month = :month)"
        " AND (:request IS NULL OR request = :request)"
        " AND (:agent IS NULL OR agent = :agent)"
        " AND (:profile IS NULL OR profile = :profile)",
        {"month": month, "request": request, "agent": agent, "profile": profile},
    ).fetchone()
    return float(dollars if cost else tokens)


def by_agent(
    home: Path, budget: BudgetCfg, month: str | None = None, known: Iterable[str] = ()
) -> list[dict[str, Any]]:
    """One row per agent for ``month``: what it used, its largest request and
    its limits. ``known`` agents get a row without calls too. The name ``""``
    holds calls outside any agent, and those from before agents were recorded."""
    month = month or month_of()
    rows: dict[str, dict[str, Any]] = {}

    def row(agent: str) -> dict[str, Any]:
        return rows.setdefault(
            agent,
            {
                "agent": agent,
                "calls": 0,
                "input": 0,
                "output": 0,
                "cache_read": 0,
                "cost": None,
                "unpriced_calls": 0,
                "largest_request": 0,
                "by_model": [],
            },
        )

    for name in (*known, *budget.agents):
        row(name)
    if (Path(home) / DB_FILE).exists():
        with _db(home) as conn:
            for (
                agent,
                profile,
                calls,
                inp,
                outp,
                cached,
                cost,
                unpriced,
            ) in conn.execute(
                "SELECT COALESCE(agent, ''), profile, COUNT(*), SUM(input),"
                " SUM(output), SUM(cache_read), SUM(cost), SUM(cost IS NULL)"
                " FROM calls WHERE month = ? GROUP BY 1, 2 ORDER BY 7 DESC, 2",
                (month,),
            ).fetchall():
                r = row(agent)
                r["calls"] += calls
                r["input"] += inp
                r["output"] += outp
                r["cache_read"] += cached
                r["unpriced_calls"] += unpriced
                if cost is not None:
                    r["cost"] = (r["cost"] or 0.0) + cost
                r["by_model"].append(
                    {"profile": profile, "tokens": inp + outp, "cost": cost}
                )
            for agent, largest in conn.execute(
                "SELECT agent, MAX(total) FROM (SELECT agent, SUM(input + output)"
                " AS total FROM calls WHERE month = ? AND request IS NOT NULL"
                " GROUP BY agent, request) GROUP BY agent",
                (month,),
            ).fetchall():
                row(agent or "")["largest_request"] = largest
    for name, r in rows.items():
        limits = budget.agents.get(name) or AgentLimitsCfg.model_validate({})
        cap = limits.monthly_tokens
        share = (r["input"] + r["output"]) / cap if cap else None
        r["monthly_tokens"] = cap
        r["request_tokens"] = limits.request_tokens
        r["share"] = share
        r["level"] = (
            "ok"
            if share is None or share < budget.warn_at
            else "over"
            if share >= 1
            else "warn"
        )
    return sorted(
        rows.values(),
        key=lambda r: (-(r["cost"] or 0), -(r["input"] + r["output"]), r["agent"]),
    )


def largest_request(home: Path, month: str | None = None) -> int:
    """Tokens of the month's largest request, over all its agents."""
    if not (Path(home) / DB_FILE).exists():
        return 0
    with _db(home) as conn:
        row = conn.execute(
            "SELECT MAX(total) FROM (SELECT SUM(input + output) AS total FROM calls"
            " WHERE month = ? AND request IS NOT NULL GROUP BY request)",
            (month or month_of(),),
        ).fetchone()
    return int(row[0] or 0)


def summary(home: Path, month: str | None = None) -> dict[str, Any]:
    """Totals for one month: overall, per profile and model, and per day."""
    month = month or month_of()
    out: dict[str, Any] = {
        "month": month,
        "calls": 0,
        "input": 0,
        "output": 0,
        "cost": 0.0,
        "unpriced_calls": 0,
        "by_model": [],
        "by_day": [],
        "months": [],
    }
    if not (Path(home) / DB_FILE).exists():
        return out
    with _db(home) as conn:
        out["months"] = [
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT month FROM calls ORDER BY month DESC"
            ).fetchall()
        ]
        rows = conn.execute(
            "SELECT profile, model, COUNT(*), SUM(input), SUM(output),"
            " SUM(cache_read), SUM(cost), SUM(cost IS NULL)"
            " FROM calls WHERE month = ? GROUP BY profile, model"
            " ORDER BY COALESCE(SUM(cost), 0) DESC, SUM(input) DESC",
            (month,),
        ).fetchall()
        for profile, model, n, inp, outp, cread, cost, unpriced in rows:
            out["by_model"].append(
                {
                    "profile": profile,
                    "model": model,
                    "calls": n,
                    "input": inp,
                    "output": outp,
                    "cache_read": cread,
                    "cost": cost,  # None when no call had a price
                    "unpriced_calls": unpriced,
                }
            )
            out["calls"] += n
            out["input"] += inp
            out["output"] += outp
            out["cost"] += cost or 0.0
            out["unpriced_calls"] += unpriced
        out["by_day"] = [
            {"day": d, "calls": n, "input": i, "output": o, "cost": c or 0.0}
            for d, n, i, o, c in conn.execute(
                "SELECT day, COUNT(*), SUM(input), SUM(output), SUM(cost)"
                " FROM calls WHERE month = ? GROUP BY day ORDER BY day",
                (month,),
            ).fetchall()
        ]
    return out


class UsageMeter(BaseCallbackHandler):
    """Checks the budget before a model call and records its usage after."""

    raise_error = True  # BudgetExceeded must stop the call, not be logged

    def __init__(
        self, home: Path, name: str, profile: ModelProfile | None, budget: BudgetCfg
    ) -> None:
        self.home = Path(home)
        self.name = name
        self.profile = profile
        self.budget = budget
        # run id → (thread, agent, request)
        self._runs: dict[UUID, tuple[str | None, str, str | None]] = {}
        self._seen: tuple | None = None

    def _refresh(self) -> None:
        """Take up a changed budget or price in ``config.yaml`` (Settings saves
        there while ``fathom serve`` runs); keep the last good one on errors."""
        from fathom.core.config import load_config

        path = self.home / "config.yaml"
        try:
            st = path.stat()
            sig = (st.st_mtime_ns, st.st_size)
            if sig == self._seen:
                return
            cfg = load_config(self.home)
            self.budget = cfg.budget
            if self.name in cfg.models:
                self.profile = cfg.models[self.name]
            self._seen = sig
        except Exception:  # noqa: BLE001 - a broken config keeps the last values
            return

    def _check_cap(self) -> None:
        """A call outside a turn (a described image, a drafted agent) cannot
        pause to ask: a reached model cap refuses it."""
        from fathom.core import limits
        from fathom.core.config import load_config

        over = limits.reached(self.home, load_config(self.home), "", self.name, None)
        if over:
            raise limits.refuse(over)

    def on_chat_model_start(
        self,
        serialized: dict[str, Any],
        messages: list[list[Any]],
        *,
        run_id: UUID,
        metadata: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        if not ENABLED:
            return
        self._refresh()
        meta = metadata or {}
        thread, request = meta.get("thread_id"), meta.get(REQUEST_KEY)
        # The main agent has no name of its own; a call outside a turn (a
        # described image, a drafted agent) belongs to no agent.
        agent = str(meta.get("lc_agent_name") or (MAIN_AGENT if request else ""))
        request = str(request) if request else None
        try:
            if self.budget.monthly_usd is not None:
                check_budget(self.home, self.budget)
            if request is None and self.profile is not None and self.profile.cap:
                self._check_cap()
        except BudgetExceeded:
            raise
        except Exception as e:  # noqa: BLE001 - an unreadable log never stops a turn
            log.warning("could not check the model budget (%s)", type(e).__name__)
        self._runs[run_id] = (str(thread) if thread else None, agent, request)

    def on_llm_end(self, response: LLMResult, *, run_id: UUID, **kwargs: Any) -> None:
        thread, agent, request = self._runs.pop(run_id, (None, "", None))
        if not ENABLED:
            return
        try:
            usage = _tokens(response)
            if usage is None:
                return
            price = self.profile.price if self.profile else None
            model = self.profile.model if self.profile else self.name
            record(
                self.home,
                self.name,
                model,
                usage,
                cost_of(price, usage),
                thread,
                agent=agent,
                request=request,
            )
        except Exception as e:  # noqa: BLE001 - metering must not break a turn
            log.warning("could not record model usage (%s)", type(e).__name__)

    def on_llm_error(
        self, error: BaseException, *, run_id: UUID, **kwargs: Any
    ) -> None:
        self._runs.pop(run_id, None)


def meter(
    model: BaseChatModel,
    home: Path,
    name: str,
    profile: ModelProfile | None,
    budget: BudgetCfg,
) -> BaseChatModel:
    """``model`` with a ``UsageMeter`` for this profile in its callbacks.

    ``make_chat_model`` builds a new instance per profile, so each records
    under its own name and price. A test or demo override that serves one
    instance for every profile is metered as the profile built last."""
    callbacks = model.callbacks
    if callbacks is None:
        existing: list[Any] = []
    elif isinstance(callbacks, list):
        existing = [c for c in callbacks if not isinstance(c, UsageMeter)]
    else:  # a callback manager: keep its handlers
        existing = [c for c in callbacks.handlers if not isinstance(c, UsageMeter)]
    model.callbacks = [*existing, UsageMeter(home, name, profile, budget)]
    return model
