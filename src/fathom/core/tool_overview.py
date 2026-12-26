"""Every tool decision on one page (F-011).

``overview`` lists each tool every agent binds, grouped by source, with what a
call gets today: **run**, **ask** or **block**, and why. It is decided as the
approval middleware decides a call without arguments: the approval rules
and each MCP tool's own setting. What depends on a call's arguments (a rule
with a condition, a system's limits, the page a browser tool is on) is noted
as "conditions may change it". A tool
that runs but sends or changes something outside the vault is marked: once
outside content was read in a conversation, it asks (F-044).

By default no MCP server is started: their tools come from what each server
offered when it last started (``mcp_tools.json``, recorded by **Test** or by
any run). A server never listed is reported, not guessed. The CLI
(``fathom approvals tools``) passes a live hub instead.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from langchain_core.tools import BaseTool

from fathom.core.mcp_tools import ToolPermissions, combine
from fathom.core.mcp_tools import load as load_tools
from fathom.core.outside_content import acts_outside
from fathom.core.policy import (
    LOCKED_RULES,
    Policy,
    Rule,
    ToolCall,
)
from fathom.core.web_tools import CHROME_SERVER

NOT_LISTED = "not listed yet: press Test on its page in Settings → MCP servers"


class _Recorded(BaseTool):
    """A tool as a server last offered it; it only carries a name."""

    def _run(self, *args: Any, **kwargs: Any) -> Any:  # pragma: no cover
        raise RuntimeError("a recorded tool cannot be called")


class RecordedHub:
    """The part of ``McpHub`` that binding needs, from ``mcp_tools.json``:
    nothing is started. A server never listed offers no tools here (it is
    named in ``unlisted``, not counted as failed, so agents that need it
    still show their other tools)."""

    def __init__(self, home: Path, servers: list[str]) -> None:
        recorded = load_tools(home)["servers"]
        self._names = list(servers)
        self._tools: dict[str, list[BaseTool]] = {}
        self.errors: dict[str, str] = {}
        self.unlisted: set[str] = set()
        for name in servers:
            entry = recorded.get(name)
            if not entry or not entry.get("listed_at"):
                self.unlisted.add(name)
                continue
            self._tools[name] = [
                _Recorded(
                    name=t,
                    description=str(v.get("description") or t),
                    metadata=dict(v.get("hints") or {}),
                )
                for t, v in sorted(entry.get("tools", {}).items())
                # Set by name but never offered, or no longer offered: skip.
                if not v.get("gone") and "fingerprint" in v
            ]

    def server_names(self) -> list[str]:
        return list(self._names)

    def tools(self, server: str) -> list[BaseTool]:
        return list(self._tools.get(server, []))

    def start(self, servers: Any) -> None:
        """Nothing to start."""


def conditional_note(policy: Policy, call: ToolCall) -> str:
    """``; conditions may change it`` when a ``when`` rule could match
    ``call``, or when the call's system page or limits decide it too (a
    browser tool, whose source follows the page, and system tools)."""
    if call.source.startswith("system:") or call.source == f"mcp:{CHROME_SERVER}":
        return "; conditions may change it"
    conditional = [*LOCKED_RULES, *(r for r in policy.rules if r.when is not None)]
    for rule in conditional:
        probe = Policy("ask", [Rule(rule.tool, rule.source, rule.agent)])
        if probe.decide(call, include_locked=False).rule is not None:
            return "; conditions may change it"
    return ""


@dataclass
class Row:
    """One tool of one source, with the agents that bind it and its decision."""

    source: str
    tool: str
    decision: str  # allow | ask | deny
    rule: str  # what decided it, short
    agents: list[str] = field(default_factory=list)
    reason: str = ""
    # For an MCP tool: its own setting's state (set / unset / changed).
    setting: str | None = None
    # ... and the owner's choice when set (a deny rule can still block it).
    permission: str | None = None
    # Runs now, but asks once outside content was read (F-044).
    outside_asks: bool = False
    # The approval rule that decided it (1-based, as Settings → Approvals
    # numbers them), when one did.
    rule_index: int | None = None


def decide(
    policy: Policy,
    perms: ToolPermissions | None,
    agent: str,
    name: str,
    source: str,
    blocked: bool = False,
) -> tuple[str, str, str]:
    """``(decision, rule, reason)`` for a call without arguments. Floors
    that depend on the arguments (system pages, the settings guard, the
    raw folder) are left out: ``rule`` says when conditions may change it."""
    if blocked:
        return (
            "deny",
            f"not permitted for {agent}: add 'files'",
            f"{agent} has no 'files' in its tools, so it cannot change vault files",
        )
    call = ToolCall(name=name, source=source, agent=agent, args={})
    v = policy.shadow_check(call)
    rule = (str(v.rule) if v.rule is not None else "default") + conditional_note(
        policy, call
    )
    decision, rule, reason = combine(
        v.decision,
        rule,
        v.reason,
        source,
        name,
        perms,
        conditional=v.rule is not None and v.rule.when is not None,
    )
    rule = rule or "default"
    note = "; conditions may change it"
    if decision != "deny" and note not in rule and conditional_note(policy, call):
        rule += note  # the tool's own setting replaced the rule's note
    return decision, rule, reason or ""


def rows(
    policy: Policy,
    tools: list[Any],
    perms: ToolPermissions | None = None,
) -> list[Row]:
    """One row per (source, tool, decision, rule), agents gathered, sorted
    with built-in and custom tools first."""
    out: dict[tuple[str, str, str, str], Row] = {}
    for t in tools:
        decision, rule, reason = decide(
            policy, perms, t.agent, t.name, t.source, t.blocked
        )
        key = (t.source, t.name, decision, rule)
        row = out.get(key)
        if row is None:
            index = None
            if not t.blocked and not rule.startswith("tool setting"):
                v = policy.shadow_check(
                    ToolCall(name=t.name, source=t.source, agent=t.agent, args={})
                )
                index = next(
                    (i for i, r in enumerate(policy.rules, 1) if r is v.rule), None
                )
            setting = permission = None
            if t.source.startswith("mcp:") and perms is not None:
                server = t.source.removeprefix("mcp:")
                setting = perms.state(server, t.name)
                if setting == "set":
                    permission = perms.decision(server, t.name)[0]
            row = out[key] = Row(
                source=t.source,
                tool=t.name,
                decision=decision,
                rule=rule,
                reason=reason,
                setting=setting,
                permission=permission,
                rule_index=index,
                outside_asks=decision == "allow"
                and acts_outside(t.name, t.source, {}, getattr(t, "tool", None)),
            )
        if t.agent not in row.agents:
            row.agents.append(t.agent)
    return sorted(
        out.values(),
        key=lambda r: (r.source not in ("builtin", "custom"), r.source, r.tool),
    )


def overview(home: Path, hub: Any = None) -> dict[str, Any]:
    """Every bound tool of every agent with its decision, for Settings.

    ``hub`` defaults to a ``RecordedHub`` (nothing is started)."""
    from fathom.core.config import load_config
    from fathom.core.factory import bindable_tools, hub_error_entries
    from fathom.core.mcp_config import load_mcp_config
    from fathom.core.policy import PolicyStore
    from fathom.core.vault import Vault

    cfg = load_config(home)
    vault = Vault(cfg.vault)
    policy = PolicyStore(home / "approvals.yaml").current()
    servers = sorted(load_mcp_config(home))
    if hub is None:
        hub = RecordedHub(home, servers)
    errors: list[tuple[Path, str]] = []
    tools = bindable_tools(cfg, vault, home, hub, errors)
    errors.extend(hub_error_entries(home, hub, errors))
    unlisted = getattr(hub, "unlisted", set())
    perms = ToolPermissions(home)
    found = rows(policy, tools, perms)
    agents = list(dict.fromkeys(t.agent for t in tools))
    return {
        "agents": agents,
        "rows": [asdict(r) for r in found],
        "servers": {
            s: {
                "listed": s not in unlisted and s not in hub.errors,
                "error": NOT_LISTED if s in unlisted else hub.errors.get(s),
            }
            for s in servers
        },
        "errors": [{"where": Path(p).name, "message": m} for p, m in errors],
        "default": policy.default,
    }
