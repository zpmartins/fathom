"""Persistent session runner (F-002, F-001).

``FathomSession`` owns one orchestrator graph checkpointed in ``<home>/state.sqlite``
so threads (and pending approvals/questions) survive process restarts. Each
``send``/``resume`` either stops at an interrupt (no commit) or finishes the
turn and commits the vault once.

A turn that stops at an interrupt commits its partial work as
``fathom: <text> (paused)``; ``resume`` commits owner edits first, like ``send``.
A turn that raises commits as ``fathom: <text> (incomplete)`` and re-raises.

Several interrupts can be pending at once (e.g. parallel tool calls that all
need approval). ``pending``/``SessionResult.interrupt`` report the first one,
and ``resume`` answers that one by its interrupt id; the next call surfaces
the next pending interrupt.
"""

from __future__ import annotations

import contextlib
import logging
import os
import sqlite3
import sys
import uuid
from collections.abc import Callable, Iterable
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Literal, Self

from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from fathom.core.config import FathomConfig, fathom_home, load_config
from fathom.core.derived import refresh_derived
from fathom.core.factory import build_agent, hub_error_entries
from fathom.core.importer import finish_turn
from fathom.core.mcp_config import load_mcp_config
from fathom.core.mcp_hub import McpHub
from fathom.core.mcp_tools import recorder
from fathom.core.models import search_setting
from fathom.core.policy import PolicyStore
from fathom.core.search.indexer import SYNC_WAIT_S, open_indexer
from fathom.core.secrets import Secrets
from fathom.core.systems import SystemGate, load_systems, redact_for_systems
from fathom.core.tracing import traced
from fathom.core.usage import REQUEST_KEY
from fathom.core.vault import Vault
from fathom.core.worklog import record_turn

_MSG_LEN = 60
# The channel LangGraph writes a node's interrupts to (``langgraph`` keeps the
# constant private); tests compare ``pending_threads`` with a full scan.
_INTERRUPT_CHANNEL = "__interrupt__"


log = logging.getLogger(__name__)


@dataclass
class PendingInterrupt:
    thread_id: str
    kind: Literal["approval", "question", "note", "limit"]
    payload: dict
    id: str | None = field(default=None, repr=False)


@dataclass
class SessionResult:
    reply: str | None
    interrupt: PendingInterrupt | None
    commit: str | None
    warnings: list[str] = field(default_factory=list)
    stopped: bool = False


# What a streamed turn reports as it runs (see ``FathomSession.send``):
#   {"type": "token", "id", "text"}          reply text from the main agent
#   {"type": "tool_call", "id", "name", "args", "depth"}
#   {"type": "tool_result", "tool_call_id", "name", "text", "depth"}
# ``depth`` is 0 for the main agent and 1+ inside a subagent.
TurnEvent = dict[str, Any]
OnEvent = Callable[[TurnEvent], None]
ShouldStop = Callable[[], bool]


def commit_message(text: str, suffix: str = "") -> str:
    msg = "fathom: " + " ".join(text.splitlines())[:_MSG_LEN]
    return f"{msg} ({suffix})" if suffix else msg


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            b.get("text", "") if isinstance(b, dict) else str(b) for b in content
        )
    return str(content)


def _user_message(text: str, request: str) -> dict[str, str]:
    """The message that starts a turn. Its id is the request's id, so a resume,
    also after a restart, finds which request it continues (token limits)."""
    return {"role": "user", "content": text, "id": request}


def _step_events(update: dict, depth: int) -> Iterable[TurnEvent]:
    """Tool calls and tool results in one graph update, as turn events."""
    for node, value in update.items():
        if node.startswith("__") or not isinstance(value, dict):
            continue
        msgs = value.get("messages") or []
        if not isinstance(msgs, list):
            msgs = [msgs]
        # An update that rewrites the history (patching dangling tool calls,
        # summarising) holds old messages, not new steps.
        if any(getattr(m, "type", None) == "remove" for m in msgs):
            continue
        for msg in msgs:
            kind = getattr(msg, "type", None)
            if kind == "ai":
                for c in getattr(msg, "tool_calls", None) or []:
                    yield {
                        "type": "tool_call",
                        "id": c.get("id"),
                        "name": c.get("name"),
                        "args": c.get("args"),
                        "depth": depth,
                    }
            elif kind == "tool":
                # Whole: the web UI masks secrets first, then shortens it.
                text = _text(msg.content)
                yield {
                    "type": "tool_result",
                    "tool_call_id": getattr(msg, "tool_call_id", None),
                    "name": getattr(msg, "name", None),
                    "text": text,
                    "depth": depth,
                }


def _final(update: dict) -> bool:
    """True for the main agent's last step: a reply with no tool call."""
    for node, value in update.items():
        msgs = value.get("messages") if isinstance(value, dict) else None
        if node.startswith("__") or not isinstance(msgs, list) or not msgs:
            continue
        if any(getattr(m, "type", None) == "remove" for m in msgs):
            continue  # a history rewrite, not a new reply
        if msgs:
            last = msgs[-1]
            if getattr(last, "type", None) == "ai" and not getattr(
                last, "tool_calls", None
            ):
                return True
    return False


def hub_secret_names(cfg: Any, systems: dict[str, Any]) -> list[str]:
    """Env vars an MCP hub masks besides those ``mcp.json`` references: the
    systems' ``auth`` variables and the model keys (set maybe only in the
    environment, so ``.env`` alone does not know their values)."""
    from fathom.core.redaction import config_secret_names

    return config_secret_names(cfg, systems)


class FathomSession:
    def __init__(self, home: Path | None = None) -> None:
        self.home = Path(home) if home is not None else fathom_home()
        self.cfg: FathomConfig = load_config(self.home)
        self.vault = Vault(self.cfg.vault)
        self.store = PolicyStore(self.home / "approvals.yaml")
        db = self.home / "state.sqlite"
        if not db.exists():  # created 0600: checkpoints hold conversation state
            os.close(os.open(db, os.O_WRONLY | os.O_CREAT, 0o600))
        self._conn = sqlite3.connect(db, check_same_thread=False)
        self._embedding_warned = False
        self.hub: McpHub | None = None
        self._search_setting = search_setting(self.home)
        self.indexer = open_indexer(self.cfg, self.vault, Secrets(self.home))
        try:
            self.checkpointer = SqliteSaver(self._conn)
            self.agent_errors: list[tuple[Path, str]] = []
            skipped_systems: list[str] = []
            self.gate = SystemGate(load_systems(self.vault)[0])
            self.hub = McpHub(
                load_mcp_config(self.home),
                Secrets(self.home),
                timeout_s=self.cfg.mcp_timeout_s,
                extra_secret_names=hub_secret_names(self.cfg, self.gate.systems),
                on_tools=recorder(self.home),
            )
            self.agent = build_agent(
                self.cfg,
                self.vault,
                self.store,
                Secrets(self.home),
                self.checkpointer,
                home=self.home,
                errors=self.agent_errors,
                indexer=self.indexer,
                hub=self.hub,
                gate=self.gate,
                warnings=skipped_systems,
            )
        except BaseException:
            self.close()
            raise
        # build_agent started every server an agent lists, so errors are known.
        self._mcp_warnings = [
            f"MCP server '{name}' failed: {err}"
            for name, err in sorted(self.hub.errors.items())
        ] + skipped_systems
        self.agent_errors.extend(
            hub_error_entries(self.home, self.hub, self.agent_errors)
        )

    # -- lifecycle --------------------------------------------------------
    def close(self) -> None:
        try:
            self._conn.close()
        finally:
            try:
                self.indexer.close()
            finally:
                if self.hub is not None:
                    self.hub.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- introspection ----------------------------------------------------
    @staticmethod
    def _config(thread_id: str, request: str | None = None) -> RunnableConfig:
        # run_name: what a monitored turn is called (fathom.core.tracing)
        config: RunnableConfig = {
            "configurable": {"thread_id": thread_id},
            "run_name": "fathom",
        }
        if request:  # reaches every model call of the turn, subagents included
            config["metadata"] = {REQUEST_KEY: request}
        return config

    def pending(self, thread_id: str) -> PendingInterrupt | None:
        state = self.agent.get_state(self._config(thread_id))
        for intr in state.interrupts:
            value = (
                intr.value if isinstance(intr.value, dict) else {"value": intr.value}
            )
            kind = value.get("type")
            if kind not in ("approval", "question", "note", "limit"):
                kind = "approval"  # unknown payloads fail towards owner review
            return PendingInterrupt(thread_id, kind, value, id=intr.id)
        return None

    def pending_threads(self) -> list[PendingInterrupt]:
        """The first pending interrupt of every thread that has one, newest first.

        Threads are ordered by their latest checkpoint (checkpoint ids are
        time-ordered). Only threads whose latest checkpoint holds an interrupt
        write are loaded and checked with ``pending``: with one thread per
        email, loading every thread's state on each session would grow without
        bound, while this filter is a single indexed query.
        """
        self.checkpointer.setup()  # the tables exist only after the first write
        with self.checkpointer.lock:
            rows = self._conn.execute(
                "SELECT c.thread_id, c.latest FROM ("
                "  SELECT thread_id, MAX(checkpoint_id) AS latest FROM checkpoints"
                "  WHERE checkpoint_ns = '' GROUP BY thread_id"
                ") AS c WHERE EXISTS ("
                "  SELECT 1 FROM writes AS w WHERE w.thread_id = c.thread_id"
                "  AND w.checkpoint_ns = '' AND w.checkpoint_id = c.latest"
                "  AND w.channel = ?"
                ") ORDER BY c.latest DESC",
                (_INTERRUPT_CHANNEL,),
            ).fetchall()
        found = (self.pending(thread_id) for thread_id, _ in rows)
        return [p for p in found if p is not None]

    def thread_ids(self, limit: int = 100) -> list[str]:
        """Thread ids with a checkpoint, most recently active first."""
        self.checkpointer.setup()
        with self.checkpointer.lock:
            rows = self._conn.execute(
                "SELECT thread_id FROM checkpoints WHERE checkpoint_ns = ''"
                " GROUP BY thread_id ORDER BY MAX(checkpoint_id) DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [r[0] for r in rows]

    def messages(self, thread_id: str) -> list[Any]:
        """The thread's message list (LangChain messages), oldest first."""
        state = self.agent.get_state(self._config(thread_id))
        return list(state.values.get("messages", []))

    # -- turns --------------------------------------------------------------
    @staticmethod
    def on_lock_wait() -> None:
        """Called once when another Fathom process holds the vault."""
        print(
            "fathom: waiting for another Fathom process to finish with the vault...",
            file=sys.stderr,
            flush=True,
        )

    def send(
        self,
        thread_id: str,
        text: str,
        on_event: OnEvent | None = None,
        should_stop: ShouldStop | None = None,
    ) -> SessionResult:
        """Run one turn. ``on_event`` gets the turn's steps and reply text as
        they happen; ``should_stop`` is checked between steps, and a turn it
        stops commits its partial work as ``(stopped)``."""
        # The whole turn holds the vault lock: another process (serve, chat)
        # must not commit this turn's half-done edits as its own.
        from fathom.core.dry_run import is_dry

        with self.vault.lock(on_wait=self.on_lock_wait):
            # A new turn: system budgets (max_requests, ...) start over. A
            # resume continues its turn, so it keeps them.
            self.gate.reset()
            request = uuid.uuid4().hex
            if is_dry(thread_id):
                return self._dry_turn(thread_id, text, request)
            owner = self._commit_owner_edits()
            try:
                result = self._tracked(
                    thread_id,
                    lambda: self._run(
                        thread_id,
                        {"messages": [_user_message(text, request)]},
                        text,
                        owner,
                        on_event,
                        should_stop,
                        request,
                    ),
                )
            except BaseException:
                self._note_turn(thread_id, text, None)
                raise
            self._note_turn(thread_id, text, result)
            return result

    def _dry_turn(self, thread_id: str, text: str, request: str) -> SessionResult:
        """A dry run's turn (F-045): nothing in the vault is committed or
        refreshed, so the owner's pending edits stay theirs and the History
        shows nothing. Its tools write nothing (the approval guard runs only
        vault reads), so the tree is as the owner left it."""
        with traced(self.home):
            result = self.agent.invoke(
                {"messages": [_user_message(text, request)]},
                self._config(thread_id, request),
            )
        warnings = self._mcp_warnings
        self._mcp_warnings = []
        intr = self.pending(thread_id)
        reply = None
        if intr is None:
            for msg in reversed(result.get("messages", [])):
                if isinstance(msg, AIMessage):
                    reply = _text(msg.content)
                    break
        return SessionResult(
            reply=reply, interrupt=intr, commit=None, warnings=warnings
        )

    def resume(
        self,
        thread_id: str,
        value: dict,
        on_event: OnEvent | None = None,
        should_stop: ShouldStop | None = None,
    ) -> SessionResult:
        current = self.pending(thread_id)
        if current is None:
            raise ValueError(f"thread {thread_id!r} has no pending interrupt")
        resume = {current.id: value} if current.id else value
        with self.vault.lock(on_wait=self.on_lock_wait):
            owner = self._commit_owner_edits()
            text, request = self._turn_start(thread_id)
            try:
                result = self._tracked(
                    thread_id,
                    lambda: self._run(
                        thread_id,
                        Command(resume=resume),
                        text,
                        owner,
                        on_event,
                        should_stop,
                        request,
                    ),
                )
            except BaseException:
                self._note_turn(thread_id, text, None, resumed=True)
                raise
            self._note_turn(thread_id, text, result, resumed=True)
            return result

    def _note_turn(
        self,
        thread_id: str,
        text: str,
        result: SessionResult | None,
        resumed: bool = False,
    ) -> None:
        """For the worklog (F-021): which turn was the owner's, and its commit.
        A dry run is not a turn of the owner's work: it is left out."""
        from fathom.core.dry_run import is_dry

        if is_dry(thread_id):
            return
        if result is None:
            outcome = "failed"
        elif result.interrupt is not None:
            outcome = "waiting"
        else:
            outcome = "stopped" if result.stopped else "done"
        record_turn(
            self.home,
            thread_id,
            self.redact(text),
            outcome,
            result.commit if result is not None else None,
            resumed=resumed,
        )

    def _tracked(
        self, thread_id: str, run: Callable[[], SessionResult]
    ) -> SessionResult:
        """Run a turn; if it ingests an imported note (F-017), record how it
        ended, whichever front end ran it: done, waiting for an answer, or
        failed (tried again later)."""
        try:
            result = run()
        except BaseException:
            self._import_outcome(thread_id, "failed")
            raise
        if result.interrupt is not None:
            outcome = "waiting"
        else:
            outcome = "failed" if result.stopped else "done"
        self._import_outcome(thread_id, outcome)
        return result

    def _import_outcome(self, thread_id: str, outcome: str) -> None:
        try:
            finish_turn(self.home, thread_id, outcome)
        except Exception as e:  # noqa: BLE001 - the note is simply tried again
            log.warning("could not record the import progress: %s", e)

    def _commit_owner_edits(self) -> set[str]:
        """Commit the owner's edits; return their paths so the turn refreshes them."""
        paths = self.vault.changed_paths()
        self.vault.commit_owner_edits()
        return paths

    def _turn_start(self, thread_id: str) -> tuple[str, str | None]:
        """The user text that started the interrupted turn, and its message id,
        which names the request (both survive restarts)."""
        state = self.agent.get_state(self._config(thread_id))
        for msg in reversed(state.values.get("messages", [])):
            if getattr(msg, "type", None) == "human":
                return _text(msg.content), getattr(msg, "id", None)
        return "resume", None

    def _run(
        self,
        thread_id: str,
        payload: Any,
        text: str,
        owner: AbstractSet[str] = frozenset(),
        on_event: OnEvent | None = None,
        should_stop: ShouldStop | None = None,
        request: str | None = None,
    ) -> SessionResult:
        """Invoke one turn; the vault tree is clean afterwards in every outcome.

        Interrupted turns commit their partial work as ``(paused)`` and failed
        turns as ``(incomplete)``, so agent changes are never later credited
        to the owner (and owner edits never folded into an agent commit).
        Generated files are refreshed before the commit in every outcome, for
        the turn's own changes and for the owner edits (``owner``) committed
        just before it.
        """
        stopped = False
        config = self._config(thread_id, request)
        try:
            with traced(self.home):
                if on_event is None and should_stop is None:
                    result = self.agent.invoke(payload, config)
                else:
                    result, stopped = self._stream(
                        payload, config, on_event, should_stop
                    )
        except BaseException:
            self._refresh(owner)
            with contextlib.suppress(Exception):
                self.vault.commit(commit_message(text, "incomplete"))
            raise
        if stopped:
            warnings = self._mcp_warnings + self._refresh(owner)
            self._mcp_warnings = []
            sha = self.vault.commit(commit_message(text, "stopped"))
            warnings += self._sync_index()
            return SessionResult(
                reply=None,
                interrupt=self.pending(thread_id),
                commit=sha,
                warnings=warnings,
                stopped=True,
            )
        intr = self.pending(thread_id)
        warnings = self._mcp_warnings + self._refresh(owner)
        self._mcp_warnings = []
        if intr is not None:
            sha = self.vault.commit(commit_message(text, "paused"))
            warnings += self._sync_index()
            return SessionResult(
                reply=None, interrupt=intr, commit=sha, warnings=warnings
            )
        reply = None
        for msg in reversed(result.get("messages", [])):
            if isinstance(msg, AIMessage):
                reply = _text(msg.content)
                break
        sha = self.vault.commit(commit_message(text))
        warnings += self._sync_index()
        return SessionResult(reply=reply, interrupt=None, commit=sha, warnings=warnings)

    def _stream(
        self,
        payload: Any,
        config: RunnableConfig,
        on_event: OnEvent | None,
        should_stop: ShouldStop | None,
    ) -> tuple[dict, bool]:
        """Run the graph step by step; return its final values and whether it
        was stopped. ``should_stop`` is checked after each step of the main
        agent is recorded (a model call, or its tool calls, including a whole
        subagent run), so a stopped turn keeps every finished step."""
        emit = on_event or (lambda _e: None)
        values: dict = {}
        replied = False
        stream = self.agent.stream(
            payload,
            config,
            stream_mode=["updates", "messages", "values"],
            subgraphs=True,
            durability="sync",  # a stop keeps every step it reported
        )
        try:
            for ns, mode, data in stream:
                if mode == "values" and not ns and isinstance(data, dict):
                    values = data
                elif mode == "messages" and not ns:
                    chunk = data[0] if isinstance(data, tuple) else data
                    is_ai = getattr(chunk, "type", None) in ("ai", "AIMessageChunk")
                    if is_ai and (text := _text(getattr(chunk, "content", ""))):
                        msg_id = getattr(chunk, "id", None) or ""
                        emit({"type": "token", "id": msg_id, "text": text})
                elif mode == "updates" and isinstance(data, dict):
                    for event in _step_events(data, len(ns)):
                        emit(event)
                    # After the reply, only bookkeeping steps remain: let them run.
                    replied = replied or (not ns and _final(data))
                    paused = "__interrupt__" in data  # paused, not stopped
                    can_stop = not ns and not (replied or paused)
                    if can_stop and should_stop is not None and should_stop():
                        break
            else:
                return values, False
        finally:
            close = getattr(stream, "close", None)
            if close is not None:
                close()
        # The last step is never stopped (see ``_final``), so this turn has
        # more to do; its finished steps are checkpointed (durability sync).
        return dict(self.agent.get_state(config).values) or values, True

    def _refresh(self, owner: AbstractSet[str] = frozenset()) -> list[str]:
        """Regenerate derived files before the commit; never raises."""
        try:
            warnings = refresh_derived(
                self.vault, set(owner) | self.vault.changed_paths()
            )
        except Exception as e:  # noqa: BLE001
            warnings = [f"refresh failed: {e}"]
        return warnings + self._refresh_attention()

    def redact(self, text: str) -> str:
        """``text`` with every known secret value (``.env``, MCP, systems) masked."""
        text = redact_for_systems(text, Secrets(self.home), self.gate.systems)
        return self.hub.redact(text) if self.hub is not None else text

    def _refresh_attention(self) -> list[str]:
        """Rewrite wiki/attention.md from the pending threads; never raises."""
        from fathom.core.attention import update_attention  # attention imports us

        try:
            update_attention(
                self.vault, self.pending_threads(), date.today(), redact=self.redact
            )
        except Exception as e:  # noqa: BLE001
            return [f"[[attention]]: not regenerated: {e}"]
        return []

    def _sync_index(self) -> list[str]:
        """Sync the search index after the commit; warns once if embeddings fail."""
        now = search_setting(self.home)
        if now is not None and now != self._search_setting:
            return []  # this session would build the index for the old model
        try:
            error = self.indexer.sync(wait_s=SYNC_WAIT_S).error
        except Exception as e:  # noqa: BLE001
            error = f"index sync failed: {e}"
        if error and not self._embedding_warned:
            self._embedding_warned = True
            return [error]
        return []
