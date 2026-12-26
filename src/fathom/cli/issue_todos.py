"""``fathom`` commands moved out of ``fathom.cli.app`` (C1): issue_todos."""

from __future__ import annotations

import typer

from fathom.cli.app import (
    _fail,
    clean_errors,
    issue_todos_app,
)
from fathom.core.config import (
    fathom_home,
)


@issue_todos_app.callback()
@clean_errors
def issue_todos_cmd(
    ctx: typer.Context,
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Show what would change; change nothing."
    ),
) -> None:
    """Check the linked issues now. With --dummy, a dummy tracker answers."""
    if ctx.invoked_subcommand is not None:
        return
    from fathom.core import issue_todos as jt

    try:
        r = jt.run_check(fathom_home(), dry_run=dry_run)
    except jt.IssueError as e:
        raise _fail(f"Issue to-dos: {e}") from None
    for line in r.lines:
        print(line)
    print(f"Issues: {r.ticked} ticked, {r.offered} offered, {r.failed} not read.")
    if r.offered and not dry_run:
        print("Answer them in Waiting for you, or: fathom issue-todos offers")


@issue_todos_app.command("offers")
@clean_errors
def issue_todos_offers(
    move: str = typer.Option(
        "", "--move", help="Move this offer's issue to done."
    ),
    dismiss: str = typer.Option(
        "", "--dismiss", help="Drop this offer; the issue stays as it is."
    ),
) -> None:
    """List the offers to move issues to done, or answer one."""
    from fathom.core import issue_todos as jt

    home = fathom_home()
    if move or dismiss:
        try:
            print(jt.answer(home, move or dismiss, bool(move)))
        except KeyError:
            raise _fail(f"no offer {move or dismiss}") from None
        except jt.IssueError as e:
            raise _fail(f"{e}; it still waits") from None
        return
    waiting = jt.offers(home)
    if not waiting:
        print("No offers wait.")
        return
    for o in waiting:
        print(f"{o.id}  {o.key} is {o.status}; you ticked: {o.text}")
    print("Move with: fathom issue-todos offers --move ID; drop with --dismiss ID")


@issue_todos_app.command("dummy")
@clean_errors
def issue_todos_dummy(
    key: str = typer.Argument(..., help="An issue key, e.g. ABC-123."),
    status: str = typer.Option("In Progress", "--status", help="Its status name."),
    done: bool = typer.Option(False, "--done", help="The status is a done one."),
) -> None:
    """Put an issue in the dummy tracker (read in dummy mode)."""
    from fathom.core import issue_todos as jt

    try:
        jt.set_dummy(fathom_home(), key, status, done)
    except jt.IssueError as e:
        raise _fail(str(e)) from None
    print(f"Dummy tracker: {key} is {status}{' (done)' if done else ''}.")
