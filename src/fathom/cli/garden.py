"""``fathom`` commands moved out of ``fathom.cli.app`` (C1): garden."""

from __future__ import annotations

import json

import typer
from rich.console import Console

from fathom.cli.app import (
    _fail,
    clean_errors,
    garden_app,
)
from fathom.core.config import (
    fathom_home,
    load_config,
)
from fathom.core.vault import Vault


def _print_set(s, as_json: bool) -> None:
    out = Console()
    if as_json:
        print(json.dumps(s.as_json() if s else None, ensure_ascii=False))
        return
    if s is None or not s.changes:
        out.print("Nothing for the gardener to change.")
        return
    out.print(
        f"Change set {s.id} ({len(s.changes)} changes):",
        markup=False,
        highlight=False,
    )
    for c in s.changes:
        out.print(
            f"- {c.key}: {c.reason}", markup=False, highlight=False, soft_wrap=True
        )
    if s.more:
        out.print(f"(and {s.more} more on the next run)", markup=False)
    if s.notes:
        out.print("For a later look:", markup=False)
        for n in s.notes:
            out.print(f"- {n}", markup=False, highlight=False, soft_wrap=True)
    out.print(
        f"Accept: fathom garden accept {s.id} [--skip KEY]. "
        f"Reject: fathom garden reject {s.id}.",
        markup=False,
        highlight=False,
    )


@garden_app.command("run")
@clean_errors
def garden_run(
    as_json: bool = typer.Option(False, "--json", help="Print the set as JSON."),
) -> None:
    """Propose a change set now (no model; it replaces one still waiting)."""
    from fathom.core import gardener

    home = fathom_home()
    cfg = load_config(home)
    s = gardener.run(
        home, Vault(cfg.vault), archive_after_days=gardener.archive_days(cfg)
    )
    _print_set(s, as_json)


@garden_app.command("show")
@clean_errors
def garden_show(
    diff: bool = typer.Option(False, "--diff", help="Show each change as a diff."),
    as_json: bool = typer.Option(False, "--json", help="Print the set as JSON."),
) -> None:
    """The change set waiting for you, if any."""
    from fathom.core import gardener

    s = gardener.current(fathom_home())
    _print_set(s, as_json)
    if diff and s is not None and not as_json:
        for c in s.changes:
            Console().print(
                f"\n{c.key} ({c.path})\n{c.diff}", markup=False, highlight=False
            )


def _garden_answer(set_id: str, accept: bool, skip: list[str]) -> None:
    from fathom.core import gardener

    home = fathom_home()
    cfg = load_config(home)
    try:
        s = gardener.answer(home, Vault(cfg.vault), set_id.strip(), accept, skip)
    except gardener.GardenerError as e:
        raise _fail(str(e)) from None
    except RuntimeError as e:  # the vault is busy with a turn: still waiting
        raise _fail(f"{e}; {set_id} still waits") from None
    if not accept:
        Console().print(
            f"{s.id} rejected: {len(s.skipped)} changes will not be proposed again.",
            markup=False,
        )
        return
    Console().print(
        f"{s.id} accepted: {len(s.applied)} applied"
        + (f", {len(s.skipped)} left out" if s.skipped else "")
        + (f" (commit {s.commit[:8]})" if s.commit else ""),
        markup=False,
    )


@garden_app.command("accept")
@clean_errors
def garden_accept(
    set_id: str = typer.Argument(..., help="The change set id (g-...)."),
    skip: list[str] = typer.Option(
        [], "--skip", help="Leave this change out (its key); repeatable."
    ),
) -> None:
    """Apply the waiting change set in one commit."""
    _garden_answer(set_id, True, skip)


@garden_app.command("reject")
@clean_errors
def garden_reject(
    set_id: str = typer.Argument(..., help="The change set id (g-...)."),
) -> None:
    """Turn the waiting change set down; its changes are not proposed again."""
    _garden_answer(set_id, False, [])


@garden_app.command("reset")
@clean_errors
def garden_reset() -> None:
    """Forget the changes you turned down, so they can be proposed again."""
    from fathom.core import gardener

    n = gardener.reset(fathom_home())
    Console().print(f"Forgot {n} declined changes.", markup=False)
