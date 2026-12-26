"""Approval middleware (F-013): enforce the owner's policy on every tool call.

allow → run; deny → blocked ToolMessage; ask → LangGraph ``interrupt`` for the
owner, resumed with ``Command(resume={...})``. Fails closed: any error while
evaluating the policy (including ``context_of``) blocks the call, and malformed
resume values count as a rejection.

``context_of(name, args)`` says where a call comes from (``CallContext``): its
source, the system limits for ``when`` conditions, and an optional *floor*. A
floor can only make the policy's decision stricter (``deny > ask > allow``);
when it does, the rule recorded is ``limit: <floor_reason>``. On top of it,
every call gets the locked system-page floor (``policy.locked_floor``): an
agent change under ``/vault/wiki/systems/`` is denied, recorded as
``locked: ...``, whatever the policy file or a saved "always allow" says; and
the settings guard (``settings_guard.SettingsGuard``): a call that names the
Fathom home, an agents folder or Fathom's own web server is denied. Agents
never change settings.

The outside-content guard (``outside_content.OutsideContentGuard``): once a
call in the conversation has brought in outside content (an MCP server, a
system, ``/vault/raw/`` ...), the thread is marked; from then on a call that
sends or changes something outside the vault gets an ``ask`` floor, recorded
as ``outside content: ...``. The prompt carries ``outside`` (the sources read)
and offers no "always" choices when the guard raised it.

MCP tools (source ``mcp:<server>``) are decided by the owner's per-tool
setting (``mcp_tools.ToolPermissions``): allow, ask or deny. A tool with no
setting, or one whose description changed since it was set, asks; a ``deny``
in approvals.yaml still blocks, and an ``ask`` rule with a ``when`` condition
still asks. An "always allow" / "always deny" answer for
an MCP tool sets that tool's setting instead of saving a rule.

Approval comments: a resume value may carry ``comment`` (for ``reject`` and
``always_deny`` it is the same text as ``message``; either key works). A
non-empty comment is the owner's own words: it is recorded in
``owner_answers`` (``answers_db``, kind ``comment``) under the session thread,
written verbatim to the audit line, and handed to the agent with its answer
id, appended to the tool result after approve/edit/always_allow or as the
rejection text. Recording a comment never changes the decision.

Installed-API notes (Step 0; langchain 1.5.2, deepagents 0.7.44, see uv.lock):

- ``AgentMiddleware.wrap_tool_call(self, request, handler)`` and
  ``async awrap_tool_call(self, request, handler)``; both return
  ``ToolMessage | Command``. The base class raises if only one flavour is
  implemented and the agent runs in the other, so both are implemented.
- ``ToolCallRequest`` is a dataclass ``(tool_call, tool, state, runtime)``;
  ``tool_call`` is the ``{"name", "args", "id"}`` dict from the model. Setting
  attributes directly is deprecated; ``request.override(tool_call={...})``
  returns a modified copy, which is how edited args reach the handler.
- ``create_agent`` dispatches each pending tool call as its own
  ``Send("tools", [call])`` task, so each call has its own interrupt scope.
  ``ToolNode`` re-raises ``GraphBubbleUp`` (``GraphInterrupt``) from wrappers;
  other wrapper exceptions may be turned into error ToolMessages.
- ``langgraph.types.interrupt(value)`` raises ``GraphInterrupt`` on first run;
  on ``Command(resume=v)`` the node re-executes from the start and the same
  ``interrupt`` call returns ``v``. Hence the policy is re-evaluated on resume
  (a policy tightened meanwhile still wins) and audit lines are written only
  once a final decision is made.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import os
import re
import threading
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from langchain.agents.middleware import AgentMiddleware
from langchain.agents.middleware.types import ToolCallRequest
from langchain_core.messages import ToolMessage
from langgraph.types import Command, interrupt

from fathom.core import dry_run
from fathom.core.config import ConfigError
from fathom.core.mcp_tools import ToolPermissions, combine, set_permissions
from fathom.core.outside_content import OutsideContentGuard, source_label
from fathom.core.owner_answers import current_thread_id, record_answer
from fathom.core.policy import (
    PolicyStore,
    Rule,
    ToolCall,
    Verdict,
    decision_rank,
    load_policy,
    locked_floor,
)
from fathom.core.policy import policy_file_lock as _path_lock
from fathom.core.redaction import SECRET_KEY
from fathom.core.settings_guard import SettingsGuard

_GLOB_CHARS = re.compile(r"[*?\[\]|]")
_RESUME_TYPES = {"approve", "reject", "edit", "always_allow", "always_deny"}
INVALID_RESPONSE = "invalid approval response"
_QUESTION_ARGS_MAX = 200
log = logging.getLogger("fathom.approvals")


@dataclass(frozen=True)
class CurrentCall:
    """The tool call being decided: its id and the agent's messages so far
    (the AI message holding the call included). Set while the middleware
    decides, for ``context_of`` functions that need more than name and args
    (the system gate's request budget)."""

    id: str
    messages: tuple


_CURRENT_CALL: ContextVar[CurrentCall | None] = ContextVar(
    "fathom_current_call", default=None
)


def current_call() -> CurrentCall | None:
    return _CURRENT_CALL.get()


@contextmanager
def _deciding(request: ToolCallRequest) -> Iterator[None]:
    state = getattr(request, "state", None)
    messages = state.get("messages", []) if isinstance(state, dict) else []
    if not isinstance(messages, list):
        messages = getattr(state, "messages", None) or []
    token = _CURRENT_CALL.set(
        CurrentCall(str(request.tool_call.get("id") or ""), tuple(messages))
    )
    try:
        yield
    finally:
        _CURRENT_CALL.reset(token)


@dataclass(frozen=True)
class CallContext:
    """Where a tool call comes from, as the policy sees it. ``args``, when set,
    are the arguments the policy and the audit see instead of the call's own
    (a web ``click`` adds the ``target`` label); the tool never gets them."""

    source: str
    system: dict | None = None
    floor: Literal["ask", "deny"] | None = None
    floor_reason: str | None = None
    args: dict | None = None
    # The MCP server a ``system:<name>`` call's tool comes from (a web
    # system's browser tools, an ``mcp`` system's tools): the owner's Block
    # for that tool still holds there.
    mcp_server: str | None = None


@dataclass(frozen=True)
class _Outcome:
    decision: str
    rule: str | None  # the rule text recorded in the audit and the prompt
    reason: str
    # The locked system-page floor covers this call: an "always" answer would
    # save a rule for the whole tool, not for this page, so none is saved.
    locked: bool = False
    # The label of the element a web ``click`` targets (from the last
    # snapshot), shown on the prompt: a uid alone says nothing to the owner.
    target: str | None = None
    # The outside sources this conversation has read, when the call acts
    # outside the vault (the outside-content guard): shown on the prompt.
    outside: tuple[str, ...] = ()
    # The outside content this call brings in once it runs (a label), or None.
    brings: str | None = None


LOCKED_ALWAYS_NOTE = (
    "not saved: a locked rule asks for this call, so this answer applies to "
    "this call only"
)


def _redact_value(value: Any, mask: Callable[[str], str] | None = None) -> Any:
    """``value`` with secret-looking keys set to ``"***"`` and, given ``mask``
    (which masks known secret values in a string), every string masked too.
    A failing ``mask`` hides the whole string (fails closed)."""
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            key = k if isinstance(k, str) else str(k)
            out[key] = "***" if SECRET_KEY.search(key) else _redact_value(v, mask)
        return out
    if isinstance(value, (list, tuple)):
        return [_redact_value(v, mask) for v in value]
    if mask is not None and isinstance(value, str):
        try:
            return mask(value)
        except Exception:  # noqa: BLE001 - never show an unmasked value
            return "***"
    return value


def redact(args: dict, mask: Callable[[str], str] | None = None) -> dict:
    """Copy of ``args`` with secret-looking keys (at any depth) set to ``"***"``,
    and secret values masked in every string when ``mask`` is given."""
    return _redact_value(args, mask)


class ApprovalMiddleware(AgentMiddleware):
    def __init__(
        self,
        store: PolicyStore,
        agent_name: str,
        context_of: Callable[[str, dict], CallContext],
        audit_path: Path,
        blocked_tools: frozenset[str] = frozenset(),
        answers_db: Path | None = None,
        mask: Callable[[str], str] | None = None,
        tool_permissions: ToolPermissions | None = None,
        guard: SettingsGuard | None = None,
        outside: OutsideContentGuard | None = None,
    ) -> None:
        super().__init__()
        # The outside-content guard: once a conversation has read a mail, a
        # web page or other outside text, calls that act outside the vault
        # ask (``outside_content``). Shared by a session's agents.
        self.outside = outside
        # The owner's per-tool settings for MCP tools (None: none set, so
        # every MCP tool asks) and the locked floor that keeps agents away
        # from Fathom's settings.
        self.tool_permissions = tool_permissions
        self.guard = guard
        # Masks known secret values (.env, system and MCP secrets) in a string:
        # approval prompts, audit lines and recorded comments show arguments
        # with secret values hidden, whatever key they sit under.
        self.mask = mask
        self.store = store
        self.agent_name = agent_name
        self.context_of = context_of
        self.audit_path = Path(audit_path)
        # Tools this agent may never run, whatever the policy says (e.g. the
        # filesystem write tools for an agent whose tools: lacks ``files``).
        self.blocked_tools = frozenset(blocked_tools)
        # Where approval comments are recorded as owner answers (None: not kept).
        self.answers_db = Path(answers_db) if answers_db is not None else None
        self._lock = threading.Lock()

    # -- policy -----------------------------------------------------------

    def _check(self, name: str, args: Any, tool: Any = None) -> _Outcome:
        try:
            args = args if isinstance(args, dict) else {}
            ctx = self.context_of(name, args)
            brings = (
                source_label(name, ctx.source, args)
                if self.outside is not None
                else None
            )
            call = ToolCall(
                name=name,
                source=ctx.source,
                agent=self.agent_name,
                args=ctx.args if ctx.args is not None else args,
                system=ctx.system,
            )
            verdict: Verdict = self.store.current().decide(call)
            decision, rule_text, reason = combine(
                verdict.decision,
                str(verdict.rule) if verdict.rule is not None else None,
                verdict.reason,
                ctx.source,
                name,
                self.tool_permissions,
                conditional=verdict.rule is not None and verdict.rule.when is not None,
            )
            if ctx.source.startswith("remote:"):  # remote agents (F-042)
                from fathom.core import remote_agents

                home = self.tool_permissions.home if self.tool_permissions else None
                if home is None:
                    decision, rule_text, reason = "ask", None, "remote agent: no settings"
                else:
                    decision, rule_text, reason = remote_agents.combine(
                        home, decision, rule_text, reason, ctx.source
                    )
            target = (ctx.args or {}).get("target")
            target = target if isinstance(target, str) else None
            floors: list[tuple[str, str]] = []
            if ctx.floor is not None:
                limit = f"limit: {ctx.floor_reason or 'outside the system limits'}"
                floors.append((ctx.floor, limit))
            # The locked floors look at the call's real arguments.
            locked = locked_floor(name, args)
            if locked is not None:
                floors.append(locked)
            if (
                ctx.mcp_server
                and not ctx.source.startswith("mcp:")
                and self.tool_permissions is not None
            ):
                perm, why = self.tool_permissions.decision(ctx.mcp_server, name)
                if perm == "deny":
                    floors.append(("deny", why))
            if self.guard is not None:
                guarded = self.guard.floor(name, args, ctx.system, ctx.source)
                if guarded is not None:
                    locked = guarded
                    floors.append(guarded)
            taint = (
                self.outside.floor(
                    name,
                    ctx.source,
                    ctx.args if ctx.args is not None else args,
                    current_thread_id(),
                    tool,
                    ctx.system,
                )
                if self.outside is not None
                else None
            )
            outside: tuple[str, ...] = ()
            if taint is not None:
                outside = taint.sources or ("outside content",)
                floors.append((taint.decision, taint.reason))
            if floors:
                floor, text = max(floors, key=lambda f: decision_rank(f[0]))
                if decision_rank(floor) > decision_rank(decision):
                    return _Outcome(
                        floor,
                        text,
                        text,
                        # An "always allow" here would set a tool that already
                        # runs to run: the guard would still ask next time.
                        locked=locked is not None or taint is not None,
                        target=target,
                        outside=outside if floor == "ask" else (),
                        brings=brings,
                    )
        except Exception as exc:  # noqa: BLE001 - fail closed
            return _Outcome("deny", None, f"error evaluating policy: {exc}", True)
        return _Outcome(
            decision,
            rule_text,
            reason,
            locked=locked is not None,
            target=target,
            outside=outside if decision == "ask" else (),
            brings=brings,
        )

    def _persist(
        self, name: str, decision: str, args: Any = None
    ) -> tuple[bool, str | None]:
        """Upsert an exact-name rule for this tool and save the policy file.

        Returns ``(persisted, note)``. Skipped (the immediate choice still
        applies) when the tool name would act as a glob, or the policy file is
        currently invalid (saving would overwrite the owner's in-progress edit).
        The load -> upsert (``Policy.set_rule``) -> save runs under a per-path
        lock and reloads the file fresh from disk, so concurrent writers never
        drop each other's rules. The "still takes precedence" note comes from
        ``Policy.shadow_check`` (unconditional owner rules only).
        """
        persisted, note = False, None
        try:
            source = self.context_of(
                name, args if isinstance(args, dict) else {}
            ).source
        except Exception:  # noqa: BLE001 - persisting is best effort
            source = "builtin"
        if source.startswith("mcp:"):
            return self._persist_tool_setting(source, name, decision)
        if source.startswith("remote:"):  # sets that remote agent's own setting
            from fathom.core import remote_agents

            if self.tool_permissions is None:
                return False, "no settings home for this session"
            try:
                remote_agents.set_permission(
                    self.tool_permissions.home,
                    source.removeprefix("remote:"),
                    "run" if decision == "allow" else "block",
                )
            except remote_agents.RemoteAgentError as exc:
                return False, str(exc)
            return True, None
        if _GLOB_CHARS.search(name):
            note = "tool name contains glob characters"
        else:
            try:
                rule = Rule(
                    tool=name,
                    # The source of the call being answered (e.g. system:<name>).
                    source=self.context_of(
                        name, args if isinstance(args, dict) else {}
                    ).source,
                    agent=None,
                    when=None,
                    decision=decision,  # pyright: ignore[reportArgumentType] (checked against _DECISIONS)
                )
                with _path_lock(self.store.path):
                    try:
                        policy = load_policy(self.store.path)
                    except ConfigError as exc:
                        note = f"policy file invalid: {exc}"
                    else:
                        policy.set_rule(rule)
                        policy.save(self.store.path)
                        persisted = True
                        check = policy.shadow_check(
                            ToolCall(
                                name, rule.source or "builtin", self.agent_name, {}
                            )
                        )
                        if check.decision != decision:
                            note = (
                                f"saved, but rule '{check.rule or check.reason}' "
                                "still takes precedence"
                            )
            except Exception as exc:  # noqa: BLE001 - persisting is best effort
                note = f"save failed: {type(exc).__name__}"
        if not persisted:
            log.warning(
                "approval rule %s for tool %r not persisted: %s", decision, name, note
            )
        return persisted, note

    def _persist_tool_setting(
        self, source: str, name: str, decision: str
    ) -> tuple[bool, str | None]:
        """An "always" answer for an MCP tool sets that tool's own setting
        (an allow rule in approvals.yaml would not let it run)."""
        if self.tool_permissions is None:
            return False, "no tool settings file for this session"
        server = source.removeprefix("mcp:")
        try:
            set_permissions(
                self.tool_permissions.home, server, {name: decision}, by="prompt"
            )
        except Exception as exc:  # noqa: BLE001 - persisting is best effort
            log.warning("tool setting %s for %s not saved: %s", decision, source, exc)
            return False, f"save failed: {type(exc).__name__}"
        return True, None

    # -- audit ------------------------------------------------------------

    def _audit(
        self,
        name: str,
        args: Any,
        decision: str,
        rule: str | None,
        approver: str,
        **extra: Any,
    ) -> None:
        try:
            ctx: CallContext | None = self.context_of(
                name, args if isinstance(args, dict) else {}
            )
        except Exception:  # noqa: BLE001 - the audit line is still written
            ctx = None
        source = ctx.source if ctx is not None else None
        shown = ctx.args if ctx is not None and ctx.args is not None else args
        line = {
            "ts": datetime.now(UTC).isoformat(),
            "agent": self.agent_name,
            "source": source,
            "tool": name,
            "args": _redact_value(shown, self.mask),
            "decision": decision,
            "rule": rule,
            "approver": approver,
            **extra,
        }
        text = json.dumps(line, ensure_ascii=False, default=str) + "\n"
        with self._lock:
            self.audit_path.parent.mkdir(parents=True, exist_ok=True)
            # Created 0600: audit lines hold (redacted) tool arguments.
            fd = os.open(self.audit_path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as fh:
                fh.write(text)

    # -- comments -----------------------------------------------------------

    def _record_comment(self, name: str, args: Any, comment: str) -> str | None:
        """Record the owner's comment; return its answer id (None: not kept)."""
        thread = current_thread_id()
        if self.answers_db is None or thread is None:
            return None
        shown = json.dumps(
            _redact_value(args, self.mask), ensure_ascii=False, default=str
        )
        question = f"{name}({shown[:_QUESTION_ARGS_MAX]})"
        try:
            return record_answer(self.answers_db, thread, "comment", question, comment)
        except Exception as exc:  # noqa: BLE001 - the decision still stands
            log.warning("approval comment for %r not recorded: %s", name, exc)
            return None

    @staticmethod
    def _comment_of(value: dict, kind: str) -> str:
        keys = ("message", "comment") if kind in ("reject", "always_deny") else ()
        for key in (*keys, "comment"):
            text = value.get(key)
            if isinstance(text, str) and text.strip():
                return text
        return ""

    # -- decision ---------------------------------------------------------

    @staticmethod
    def _error(request: ToolCallRequest, content: str) -> ToolMessage:
        return ToolMessage(
            content=content,
            name=request.tool_call.get("name"),
            tool_call_id=request.tool_call.get("id") or "",
            status="error",
        )

    def _blocked(
        self, request: ToolCallRequest, name: str, args: Any, verdict: _Outcome
    ) -> ToolMessage:
        self._audit(name, args, "deny", verdict.rule, "policy")
        return self._error(request, f"Blocked by approval policy: {verdict.reason}")

    def _resolve(
        self, request: ToolCallRequest
    ) -> tuple[ToolMessage | ToolCallRequest, str, str | None]:
        """Return the request to run (possibly with edited args) or a ToolMessage,
        the owner's note to append to the tool's result ("" for none), and the
        label of the outside content the call brings in once it runs."""
        name = request.tool_call.get("name") or ""
        args = request.tool_call.get("args")
        tool = getattr(request, "tool", None)
        dry = dry_run.is_dry(current_thread_id())
        if name in self.blocked_tools:
            reason = (
                f"not permitted for agent '{self.agent_name}' "
                "(add 'files' to its tools)"
            )
            if dry:
                self._dry_record(name, args, "deny", False, reason)
            else:
                self._audit(name, args, "deny", None, "policy", reason=reason)
            return (
                self._error(request, f"Blocked: tool '{name}' is {reason}"),
                "",
                None,
            )
        verdict = self._check(name, args, tool)
        if dry:
            return self._dry(request, name, args, verdict)
        if verdict.decision == "allow":
            self._audit(name, args, "allow", verdict.rule, "policy")
            return request, "", verdict.brings
        if verdict.decision != "ask":
            return self._blocked(request, name, args, verdict), "", None

        value = interrupt(
            {
                "type": "approval",
                "tool": name,
                "args": _redact_value(args, self.mask),
                "agent": self.agent_name,
                "rule": verdict.rule,
                "reason": verdict.reason,
                # False: offer approve/reject/edit only (no "always" choices).
                "always": not verdict.locked,
                **(
                    {"target": _redact_value(verdict.target, self.mask)}
                    if verdict.target
                    else {}
                ),
                # The outside sources this conversation has read: the
                # prompt warns that the call may come from their text.
                **(
                    {
                        "outside": [
                            str(_redact_value(o, self.mask)) for o in verdict.outside
                        ]
                    }
                    if verdict.outside
                    else {}
                ),
            }
        )
        kind = value.get("type") if isinstance(value, dict) else None
        if kind == "edit" and not isinstance(value.get("args"), dict):
            kind = None
        if kind not in _RESUME_TYPES:
            self._audit(name, args, "rejected", verdict.rule, "owner")
            return (
                self._error(request, f"Rejected by owner: {INVALID_RESPONSE}"),
                "",
                None,
            )

        extra: dict[str, Any] = {}
        if kind in ("always_allow", "always_deny") and verdict.locked:
            # A saved rule is per tool, so "always allow" on a locked prompt
            # (a file change with no path) would allow every other write.
            # Answer this call only.
            kind = "approve" if kind == "always_allow" else "reject"
            extra = {"persisted": False, "persist_note": LOCKED_ALWAYS_NOTE}
        elif kind in ("always_allow", "always_deny"):
            persisted, note = self._persist(
                name, "allow" if kind == "always_allow" else "deny", args
            )
            extra = {"persisted": persisted, "persist_note": note}
        comment = self._comment_of(value, kind)
        if comment:
            extra["comment"] = comment
        if verdict.outside:
            extra["outside"] = [
                str(_redact_value(o, self.mask)) for o in verdict.outside
            ]
        if kind in ("reject", "always_deny"):
            self._audit(name, args, "rejected", verdict.rule, "owner", **extra)
            if not comment:
                return (
                    self._error(request, "Rejected by owner: no reason given"),
                    "",
                    None,
                )
            aid = self._record_comment(name, args, comment)
            label = f" ({aid})" if aid else ""
            return (
                self._error(request, f"Rejected by owner{label}: {comment}"),
                "",
                None,
            )
        run_args = args
        brings = verdict.brings
        if kind == "edit":
            run_args = value["args"]
            recheck = self._check(name, run_args, tool)
            if recheck.decision == "deny":
                return self._blocked(request, name, run_args, recheck), "", None
            brings = recheck.brings
            self._audit(name, run_args, "edited", verdict.rule, "owner", **extra)
            request = request.override(
                tool_call={**request.tool_call, "args": run_args}
            )
        else:
            self._audit(name, args, "approved", verdict.rule, "owner", **extra)
        if not comment:
            return request, "", brings
        aid = self._record_comment(name, run_args, comment)
        label = f" ({aid})" if aid else ""
        return (
            request,
            f"\n\nApproved by owner. Owner comment{label}: {comment}",
            brings,
        )

    # -- dry run (``dry_run``) ---------------------------------------------

    def _source_of(self, name: str, args: Any) -> str:
        try:
            return self.context_of(name, args if isinstance(args, dict) else {}).source
        except Exception:  # noqa: BLE001 - only a label in the report
            return "builtin"

    def _dry_record(
        self,
        name: str,
        args: Any,
        decision: str,
        done: bool,
        reason: str | None,
        rule: str | None = None,
        outside: tuple[str, ...] = (),
        source: str | None = None,
    ) -> dry_run.Step:
        step = dry_run.make_step(
            self.agent_name,
            name,
            source if source is not None else self._source_of(name, args),
            _redact_value(args if isinstance(args, dict) else {}, self.mask),
            decision,
            done,
            reason=reason,
            rule=rule,
            outside=outside,
        )
        dry_run.record(current_thread_id(), step)
        return step

    def _dry(
        self, request: ToolCallRequest, name: str, args: Any, verdict: _Outcome
    ) -> tuple[ToolMessage | ToolCallRequest, str, str | None]:
        """A call in a dry run: record what a real run would do; run it only
        when it is an allowed built-in read of the vault (or a hand-off)."""
        source = self._source_of(name, args)
        decision, reason = verdict.decision, verdict.reason
        if name == "ask_user" and decision == "allow":
            decision, reason = "ask", "a question for the owner"
        done = dry_run.runs_for_real(name, source, decision)
        step = self._dry_record(
            name,
            args,
            decision,
            done,
            reason,
            verdict.rule,
            verdict.outside,
            source,
        )
        if done:
            return request, "", verdict.brings
        if verdict.brings is not None and decision != "deny":
            # A real run would have read it: later calls are judged as if it had.
            self._mark(request, verdict.brings)
        text = dry_run.not_done_text(step)
        if name == "ask_user":
            text = (
                "[dry run] Not asked: in a real run the owner would be asked "
                "these questions and the turn would wait. Assume reasonable "
                "answers, carry on, and list the questions in your reply."
            )
        return self._error(request, text), "", None

    # -- hooks ------------------------------------------------------------

    def wrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], ToolMessage | Command],
    ) -> ToolMessage | Command:
        with _deciding(request):
            outcome, note, brings = self._resolve(request)
        if isinstance(outcome, ToolMessage):
            return outcome
        try:
            result = handler(outcome)
        finally:
            self._mark(outcome, brings)
        return _with_note(result, note, outcome.tool_call.get("id"))

    async def awrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], Awaitable[ToolMessage | Command]],
    ) -> ToolMessage | Command:
        with _deciding(request):
            outcome, note, brings = self._resolve(request)
        if isinstance(outcome, ToolMessage):
            return outcome
        try:
            result = await handler(outcome)
        finally:
            self._mark(outcome, brings)
        return _with_note(result, note, outcome.tool_call.get("id"))

    def _mark(self, request: ToolCallRequest, brings: str | None) -> None:
        """Mark the conversation once a call that brings outside content in
        has run (even when it failed: an error can quote outside text)."""
        if self.outside is None or brings is None:
            return
        try:
            self.outside.mark(
                current_thread_id(), brings, request.tool_call.get("name") or ""
            )
        except Exception as exc:  # noqa: BLE001 - the in-memory mark is set first
            log.warning("outside-content mark failed: %s", exc)


def _append(message: ToolMessage, note: str) -> ToolMessage:
    content = message.content
    if isinstance(content, str):
        content = content + note
    else:
        content = [*content, {"type": "text", "text": note}]
    return message.model_copy(update={"content": content})


def _with_note(
    result: ToolMessage | Command, note: str, call_id: str | None
) -> ToolMessage | Command:
    """The tool's result with the owner's comment appended (its ToolMessage)."""
    if not note:
        return result
    if isinstance(result, ToolMessage):
        return _append(result, note)
    update = getattr(result, "update", None)
    messages = update.get("messages") if isinstance(update, dict) else None
    if isinstance(update, dict) and isinstance(messages, list):
        for i, msg in enumerate(messages):
            if isinstance(msg, ToolMessage) and msg.tool_call_id == call_id:
                new = [*messages]
                new[i] = _append(msg, note)
                return dataclasses.replace(result, update={**update, "messages": new})
    return result
