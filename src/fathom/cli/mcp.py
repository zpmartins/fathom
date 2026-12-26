"""``fathom`` commands moved out of ``fathom.cli.app`` (C1): mcp."""

from __future__ import annotations

import json

import typer
from rich.console import Console

from fathom.cli.app import (
    _fail,
    clean_errors,
    mcp_app,
)
from fathom.core.config import (
    fathom_home,
    load_config,
)


@mcp_app.callback()
@clean_errors
def mcp_stdio(ctx: typer.Context) -> None:
    """Serve Fathom's read tools over stdio (run by an MCP client).

    Over HTTP, `fathom serve` serves the same tools at /mcp; see `fathom mcp token`.
    """
    if ctx.invoked_subcommand is not None:
        return
    from fathom.core.mcp_server import build_server, exposed_groups

    home = fathom_home()
    cfg = load_config(home)
    groups, warnings = exposed_groups(cfg)
    err = Console(stderr=True)  # stdout carries the protocol
    for w in warnings:
        err.print(f"warning: {w}", markup=False)
    if "agents" in groups:
        err.print(
            "note: the agents tools run only inside `fathom serve` (over HTTP at /mcp)",
            markup=False,
        )
    server = build_server(home, cfg)
    try:
        server.run("stdio")
    finally:
        server.reader.close()  # pyright: ignore[reportAttributeAccessIssue] (build_server sets .reader)


@mcp_app.command("token")
@clean_errors
def mcp_token() -> None:
    """Print the bearer token MCP clients use for /mcp in `fathom serve`."""
    from fathom.web.auth import MCP_TOKEN_FILE, load_or_create_token

    print(load_or_create_token(fathom_home(), MCP_TOKEN_FILE))


@mcp_app.command("pending")
@clean_errors
def mcp_pending(
    all_: bool = typer.Option(False, "--all", help="Answered ones too (30 days)."),
    as_json: bool = typer.Option(False, "--json", help="Print as JSON."),
) -> None:
    """Write calls from MCP clients waiting for your approval."""
    from fathom.core import mcp_write
    from fathom.core.redaction import redactor_for, secret_values

    home = fathom_home()
    redact = redactor_for(secret_values(home))
    rows = [
        mcp_write.describe(i, redact)
        for i in mcp_write.items(home, None if all_ else "pending")
    ]
    if as_json:
        print(json.dumps(rows, ensure_ascii=False))
        return
    out = Console()
    if not rows:
        out.print("Nothing is waiting." if not all_ else "No calls.")
        return
    for r in rows:
        out.print(
            f"{r['id']} [{r['status']}] {r['client']}, {r['created'][:16]}: {r['what']}",
            markup=False,
            highlight=False,
            soft_wrap=True,
        )
    if not all_:
        out.print("Answer with: fathom mcp approve ID / fathom mcp reject ID")


def _mcp_answer(approval_id: str, approve: bool) -> None:
    from fathom.core import mcp_write

    try:
        item = mcp_write.answer(fathom_home(), approval_id.strip(), approve)
    except KeyError:
        raise _fail(f"no waiting call {approval_id!r}") from None
    except ValueError as e:
        raise _fail(str(e)) from None
    except RuntimeError as e:  # the vault is busy with a turn: still waiting
        raise _fail(f"{e}; {approval_id} still waits") from None
    Console().print(
        f"{item.id} {item.status}: {item.result}",
        markup=False,
        highlight=False,
        soft_wrap=True,
    )
    if item.status == "failed":
        raise typer.Exit(1)


@mcp_app.command("approve")
@clean_errors
def mcp_approve(approval_id: str = typer.Argument(...)) -> None:
    """Approve a waiting MCP write call: it runs now."""
    _mcp_answer(approval_id, True)


@mcp_app.command("reject")
@clean_errors
def mcp_reject(approval_id: str = typer.Argument(...)) -> None:
    """Reject a waiting MCP write call."""
    _mcp_answer(approval_id, False)
