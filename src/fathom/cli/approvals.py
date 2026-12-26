"""``fathom`` commands moved out of ``fathom.cli.app`` (C1): approvals."""

from __future__ import annotations

import json
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table
from rich.text import Text

from fathom.cli.app import (
    _approvals_path,
    _mcp_hub,
    approvals_app,
    clean_errors,
)
from fathom.core import tool_overview
from fathom.core.config import (
    fathom_home,
    load_config,
)
from fathom.core.factory import (
    bindable_tools,
    hub_error_entries,
)
from fathom.core.mcp_tools import (
    ToolPermissions,
    combine,
)
from fathom.core.policy import (
    PolicyStore,
    Rule,
    ToolCall,
    load_policy,
    policy_file_lock,
)
from fathom.core.vault import Vault


@approvals_app.command("list")
@clean_errors
def approvals_list() -> None:
    """Show the rules (numbered) and the default."""
    policy = PolicyStore(_approvals_path()).current()
    console = Console()
    table = Table("#", "decision", "rule")
    for i, r in enumerate(policy.rules, 1):
        table.add_row(str(i), r.decision, Text(str(r)))
    console.print(table)
    console.print(f"default: {policy.default}", markup=False, highlight=False)


@approvals_app.command("explain")
@clean_errors
def approvals_explain(
    tool: str = typer.Argument(...),
    source: str = typer.Option("builtin", "--source"),
    agent: str = typer.Option("orchestrator", "--agent"),
    args: str = typer.Option("{}", "--args", help="Tool args as a JSON object."),
) -> None:
    """What would happen to this call?"""
    try:
        parsed = json.loads(args)
    except ValueError as exc:
        raise ValueError(f"--args is not valid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ValueError("--args must be a JSON object")  # noqa: TRY004
    policy = PolicyStore(_approvals_path()).current()
    v = policy.decide(ToolCall(name=tool, source=source, agent=agent, args=parsed))
    decision, rule, reason = combine(
        v.decision,
        str(v.rule) if v.rule is not None else "default",
        v.reason,
        source,
        tool,
        ToolPermissions(fathom_home()),
        conditional=v.rule is not None and v.rule.when is not None,
    )
    console = Console()
    console.print(f"decision: {decision}", markup=False, highlight=False)
    console.print(f"rule: {rule}", markup=False, highlight=False)
    console.print(f"reason: {reason}", markup=False, highlight=False, soft_wrap=True)


@approvals_app.command("set")
@clean_errors
def approvals_set(
    tool: str = typer.Argument(...),
    decision: str = typer.Argument(..., help="allow | ask | deny"),
    source: str | None = typer.Option(
        None,
        "--source",
        help="Required. Where the tool comes from: builtin, mcp:<server> or system:<name>.",
    ),
    agent: str | None = typer.Option(None, "--agent"),
) -> None:
    """Set a rule (replacing any same tool/source/agent rule) and save the policy."""
    if source is None:
        raise ValueError(
            "--source is required (for example: builtin, mcp:<server>, system:<name>)"
        )
    path = _approvals_path()
    PolicyStore(path)  # creates the default file when missing
    rule = Rule(tool=tool, source=source, agent=agent, decision=decision)  # type: ignore[arg-type]
    with policy_file_lock(path):
        policy = load_policy(path)
        policy.set_rule(rule)
        policy.save(path)
    typer.echo(f"Set rule #{len(policy.rules)}: {rule} -> {decision}")
    shadow = policy.shadow_check(
        ToolCall(name=tool, source=source, agent=agent or "orchestrator", args={})
    )
    if shadow.decision != decision:
        typer.echo(
            f"note: saved, but rule '{shadow.rule or shadow.reason}' still takes precedence"
        )


@approvals_app.command("tools")
@clean_errors
def approvals_tools(
    agent: str | None = typer.Option(None, "--agent", help="Only this agent."),
) -> None:
    """Every tool the agents can bind, by source, with its decision and rule."""
    home = fathom_home()
    cfg = load_config(home)
    policy = PolicyStore(_approvals_path()).current()
    errors: list[tuple[Path, str]] = []
    with _mcp_hub(home, cfg) as hub:
        tools = bindable_tools(cfg, Vault(cfg.vault), home, hub, errors)
        errors.extend(hub_error_entries(home, hub, errors))
    if agent is not None:
        if agent not in {t.agent for t in tools}:
            raise ValueError(f"unknown agent '{agent}'")
        tools = [t for t in tools if t.agent == agent]
    console = Console()
    current = ""
    for row in tool_overview.rows(policy, tools, ToolPermissions(home)):
        if row.source != current:
            current = row.source
            console.print(current, markup=False, highlight=False)
        who = "" if agent is not None else f"  [{', '.join(row.agents)}]"
        note = "  (asks after outside content)" if row.outside_asks else ""
        console.print(
            f"  {row.tool}  {row.decision}  ({row.rule}){note}{who}",
            markup=False,
            highlight=False,
            soft_wrap=True,
        )
    for folder, msg in errors:
        console.print(f"✗ {Path(folder).name}: {msg}", markup=False, highlight=False)
