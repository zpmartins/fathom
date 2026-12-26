"""Suggest "always allow" rules from the owner's own approvals.

A tool the owner has approved again and again, and never rejected or edited,
is a prompt they would rather not see. ``suggestions`` reads the audit log
(``<home>/audit.jsonl``) for the last ``days`` days and proposes an
unconditional allow rule for each such (tool, source), the same rule the
"Always allow" answer saves, but only where that rule would really let every
one of those recorded calls run: never for system pages (their ``ask`` floor
is locked), not where a more specific rule (a ``when`` condition, an agent)
would still ask, never for corporate systems (``system:*``: their rules and
limits are per request), and never where it would replace a rule of the
owner's that says ask or deny for the same tool and source. Approvals the
outside-content guard asked for (audit lines with ``outside``) do not count.

An MCP tool (``mcp:<server>``) runs only by its own setting
(``mcp_tools``): it is proposed while it has none and approvals.yaml denies
none of the calls, and accepting sets it to ``allow``.

Accepting writes the rule with ``policy_edit.add_rules`` (comments kept);
dismissing remembers the (tool, source) in ``<home>/approval-hints.json`` so
it is not proposed again.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fathom.core.mcp_tools import ToolPermissions, combine, set_permissions
from fathom.core.policy import Policy, Rule, ToolCall, load_policy, locked_floor

AUDIT_FILE = "audit.jsonl"
STATE_FILE = "approval-hints.json"
MIN_APPROVALS = 3
WINDOW_DAYS = 30
_GLOB = set("*?[")


@dataclass
class Hint:
    tool: str
    source: str
    approvals: int
    last: str
    agents: list[str] = field(default_factory=list)

    @property
    def key(self) -> str:
        return f"{self.source}|{self.tool}"

    def to_json(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "tool": self.tool,
            "source": self.source,
            "approvals": self.approvals,
            "last": self.last,
            "agents": self.agents,
        }


# The parsed owner answers of audit.jsonl, by path, kept while the file's
# size and mtime stay the same: the log only grows, and Waiting for you asks
# after every answer.
_CACHE: dict[str, tuple[tuple[int, int], list[dict[str, Any]]]] = {}


def _owner_answers(path: Path) -> list[dict[str, Any]]:
    try:
        st = path.stat()
    except OSError:
        return []
    sig = (st.st_size, st.st_mtime_ns)
    hit = _CACHE.get(str(path))
    if hit is not None and hit[0] == sig:
        return hit[1]
    out: list[dict[str, Any]] = []
    try:
        fh = path.open(encoding="utf-8", errors="replace")
    except OSError:
        return out
    with fh:
        for line in fh:
            if '"owner"' not in line:  # cheap skip of policy decisions
                continue
            try:
                rec = json.loads(line)
                ts = datetime.fromisoformat(str(rec["ts"]))
            except (ValueError, KeyError, TypeError):
                continue
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=UTC)
            if rec.get("approver") == "owner":
                rec["_ts"] = ts
                out.append(rec)
    _CACHE.clear()  # one home per process in practice
    _CACHE[str(path)] = (sig, out)
    return out


def _read_audit(home: Path, since: datetime) -> list[dict[str, Any]]:
    return [r for r in _owner_answers(Path(home) / AUDIT_FILE) if r["_ts"] >= since]


def dismissed(home: Path) -> set[str]:
    try:
        data = json.loads((Path(home) / STATE_FILE).read_text(encoding="utf-8"))
        keys = data.get("dismissed", [])
        if not isinstance(keys, list):
            return set()
        return {str(k) for k in keys}
    except (OSError, ValueError, AttributeError, TypeError):
        return set()


def dismiss(home: Path, key: str) -> None:
    keys = sorted(dismissed(home) | {key})
    folder = Path(home)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".hints-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"dismissed": keys}, fh, indent=1)
        os.replace(tmp, folder / STATE_FILE)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _replaces_owner_rule(policy: Policy, tool: str, source: str) -> bool:
    """True when saving the allow rule would drop an ask or deny rule of the
    owner's (``set_rule`` replaces an unconditional rule with the same tool,
    source and no agent), e.g. a system's catch-all ``http_request: ask``."""
    return any(
        not r.locked
        and r.when is None
        and (r.tool, r.source, r.agent) == (tool, source, None)
        and r.decision != "allow"
        for r in policy.rules
    )


def _would_allow(policy: Policy, tool: str, source: str, calls: list[dict]) -> bool:
    """True when an allow rule for (tool, source) lets every recorded call run."""
    trial = Policy(policy.default, list(policy.rules))
    trial.set_rule(Rule(tool=tool, source=source, decision="allow"))
    for rec in calls:
        args = given if isinstance(given := rec.get("args"), dict) else {}
        if locked_floor(tool, args) is not None:
            return False
        agent = str(rec.get("agent") or "")
        if trial.decide(ToolCall(tool, source, agent, args)).decision != "allow":
            return False
    return True


def _still_asks(
    policy: Policy,
    tool: str,
    source: str,
    calls: list[dict],
    perms: ToolPermissions | None = None,
) -> bool:
    for rec in calls:
        args = given if isinstance(given := rec.get("args"), dict) else {}
        agent = str(rec.get("agent") or "")
        v = policy.decide(ToolCall(tool, source, agent, args))
        conditional = v.rule is not None and v.rule.when is not None
        decision = combine(
            v.decision, None, v.reason, source, tool, perms, conditional
        )[0]
        if decision == "ask":
            return True
    return False


def _mcp_would_allow(policy: Policy, tool: str, source: str, calls: list[dict]) -> bool:
    """For an MCP tool the "allow" setting decides, unless approvals.yaml
    denies one of the calls or a rule with a condition asks for it."""
    for rec in calls:
        args = given if isinstance(given := rec.get("args"), dict) else {}
        agent = str(rec.get("agent") or "")
        v = policy.decide(ToolCall(tool, source, agent, args))
        if v.decision == "deny":
            return False
        if v.decision == "ask" and v.rule is not None and v.rule.when is not None:
            return False
    return True


def suggestions(
    home: Path,
    now: datetime | None = None,
    days: int = WINDOW_DAYS,
    min_count: int = MIN_APPROVALS,
) -> list[Hint]:
    """Allow rules worth proposing, most-approved first."""
    home = Path(home)
    now = now or datetime.now(UTC)
    records = _read_audit(home, now - timedelta(days=days))
    approved: dict[tuple[str, str], list[dict]] = defaultdict(list)
    spoiled: set[tuple[str, str]] = set()
    for rec in records:
        tool, source = rec.get("tool"), rec.get("source") or "builtin"
        if not isinstance(tool, str) or not tool or _GLOB & set(tool):
            continue
        key = (tool, str(source))
        decision = rec.get("decision")
        if rec.get("outside") and decision == "approved":
            # Asked because the conversation had read outside content (the
            # outside-content guard): no allow rule would stop that prompt.
            continue
        if decision == "approved" and not rec.get("persisted"):
            approved[key].append(rec)
        elif decision in ("rejected", "edited"):
            spoiled.add(key)
    if not approved:
        return []
    try:
        policy = load_policy(home / "approvals.yaml")
    except Exception:  # noqa: BLE001 - an invalid file: suggest nothing
        return []
    gone = dismissed(home)
    perms = ToolPermissions(home)
    hints: list[Hint] = []
    for (tool, source), calls in approved.items():
        if (tool, source) in spoiled or len(calls) < min_count:
            continue
        mcp = source.startswith("mcp:")
        if source.startswith("system:") or _replaces_owner_rule(policy, tool, source):
            continue
        hint = Hint(
            tool=tool,
            source=source,
            approvals=len(calls),
            last=max(c["_ts"] for c in calls).isoformat(timespec="seconds"),
            agents=sorted({str(c.get("agent")) for c in calls if c.get("agent")}),
        )
        if hint.key in gone:
            continue
        if not _still_asks(policy, tool, source, calls, perms):
            continue  # already allowed (or denied) by now
        if mcp:
            if perms.state(source.removeprefix("mcp:"), tool) != "unset":
                # The owner already chose (ask, say), or the tool changed since
                # they chose and needs their review in Settings, not a hint.
                continue
            if not _mcp_would_allow(policy, tool, source, calls):
                continue
        elif not _would_allow(policy, tool, source, calls):
            continue
        hints.append(hint)
    hints.sort(key=lambda h: (-h.approvals, h.tool))
    return hints


def accept(home: Path, key: str) -> Hint:
    """Save the allow rule for a current suggestion; KeyError if none."""
    from fathom.core.policy_edit import add_rules

    hint = next((h for h in suggestions(home) if h.key == key), None)
    if hint is None:
        raise KeyError(key)
    if hint.source.startswith("mcp:"):
        # An MCP tool runs only by its own setting (approvals.yaml cannot allow it).
        set_permissions(
            Path(home), hint.source.removeprefix("mcp:"), {hint.tool: "allow"}, by="web"
        )
        return hint
    add_rules(
        Path(home), [{"tool": hint.tool, "source": hint.source, "decision": "allow"}]
    )
    return hint
