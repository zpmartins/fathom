"""``fathom`` commands moved out of ``fathom.cli.app`` (C1): mcp_servers."""

from __future__ import annotations

import typer
from rich.console import Console

from fathom.cli.app import (
    _TOOL_SETTINGS,
    _approvals_path,
    _mcp_hub,
    clean_errors,
    mcp_servers_app,
)
from fathom.core.config import (
    fathom_home,
    load_config,
)
from fathom.core.mcp_config import load_mcp_config
from fathom.core.mcp_tools import (
    ToolPermissions,
    combine,
    listed_at,
    set_permissions,
)
from fathom.core.mcp_tools import load as load_tool_settings
from fathom.core.mcp_tools import rows as tool_rows
from fathom.core.policy import (
    PolicyStore,
    ToolCall,
)


@mcp_servers_app.command("test")
@clean_errors
def mcp_servers_test(
    name: str | None = typer.Argument(None, help="Only this server."),
) -> None:
    """Start each MCP server and list its tools with their approval decisions."""
    home = fathom_home()
    cfg = load_config(home)
    servers = load_mcp_config(home)
    if name is not None and name not in servers:
        raise ValueError(
            f"MCP server '{name}' is not configured in {home / 'mcp.json'}"
        )
    console = Console()
    if not servers:
        console.print(
            f"no MCP servers configured in {home / 'mcp.json'}",
            markup=False,
            highlight=False,
        )
        return
    policy = PolicyStore(_approvals_path()).current()
    failed = False
    names = [name] if name is not None else sorted(servers)
    with _mcp_hub(home, cfg) as hub:
        hub.start(names)
        for server in names:
            tools = hub.tools(server)
            if server in hub.errors:
                failed = True
                console.print(
                    f"✗ {server}: {hub.errors[server]}", markup=False, highlight=False
                )
                continue
            console.print(
                f"✓ {server} ({len(tools)} tools)", markup=False, highlight=False
            )
            perms = ToolPermissions(home)
            for t in tools:
                v = policy.decide(
                    ToolCall(t.name, source=f"mcp:{server}", agent="*", args={})
                )
                decision, _, reason = combine(
                    v.decision,
                    None,
                    v.reason,
                    f"mcp:{server}",
                    t.name,
                    perms,
                    conditional=v.rule is not None and v.rule.when is not None,
                )
                console.print(
                    f"  {t.name}  {decision}  ({reason})",
                    markup=False,
                    highlight=False,
                    soft_wrap=True,
                )
    if failed:
        raise typer.Exit(1)


@mcp_servers_app.command("tools")
@clean_errors
def mcp_servers_tools(
    name: str | None = typer.Argument(None, help="Only this server."),
) -> None:
    """The tools each MCP server offered when it last started, with your setting
    for each (allow, ask, deny; not set: it asks)."""
    home = fathom_home()
    data = load_tool_settings(home)["servers"]
    names = [name] if name is not None else sorted(data)
    console = Console()
    if name is not None and name not in data:
        raise ValueError(
            f"no tools recorded for MCP server '{name}' yet: "
            f"run fathom mcp-servers test {name}"
        )
    if not names:
        console.print(
            "no MCP tools recorded yet: run fathom mcp-servers test",
            markup=False,
            highlight=False,
        )
        return
    for server in names:
        console.print(
            f"mcp:{server} (listed {listed_at(home, server) or 'never'})",
            markup=False,
            highlight=False,
        )
        for row in tool_rows(home, server):
            setting = {
                "unset": "not set (asks)",
                "changed": f"was {row['was']}, changed since "
                + ("(still blocked)" if row.get("was") == "deny" else "(asks)"),
            }.get(row["state"], row["permission"])
            gone = "  [no longer offered]" if row["gone"] else ""
            console.print(
                f"  {row['name']}  {setting}{gone}",
                markup=False,
                highlight=False,
                soft_wrap=True,
            )


@mcp_servers_app.command("set")
@clean_errors
def mcp_servers_set(
    server: str = typer.Argument(..., help="The MCP server's name in mcp.json."),
    decision: str = typer.Argument(..., help="allow | ask | deny | unset"),
    tools: list[str] = typer.Argument(..., help="One or more tool names."),
) -> None:
    """Set what each named tool of an MCP server may do: allow (runs without
    asking), ask (waits for you), deny (blocked) or unset (asks)."""
    if decision not in _TOOL_SETTINGS:
        raise ValueError(f"decision must be one of {', '.join(_TOOL_SETTINGS)}")
    home = fathom_home()
    known = {r["name"] for r in tool_rows(home, server)}
    unknown = [t for t in tools if t not in known]
    if unknown:
        raise ValueError(
            f"not offered by mcp:{server} when it last started: {', '.join(unknown)} "
            f"(run fathom mcp-servers test {server})"
        )
    value = None if decision == "unset" else decision
    set_permissions(home, server, dict.fromkeys(tools, value), by="cli")
    for t in tools:
        typer.echo(f"mcp:{server} {t} -> {decision}")
