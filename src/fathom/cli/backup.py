"""``fathom`` commands moved out of ``fathom.cli.app`` (C1): backup."""

from __future__ import annotations

import typer
from rich.console import Console
from rich.table import Table
from rich.text import Text

from fathom.cli.app import (
    backup_app,
    clean_errors,
)
from fathom.core.config import (
    fathom_home,
    load_config,
)


@backup_app.command("run")
@clean_errors
def backup_run() -> None:
    """Commit your own edits and push the vault to backup.remote now."""
    from fathom.core.backup import run_backup

    result = run_backup(fathom_home())
    print(f"Backup done: {result.detail}.")


@backup_app.command("status")
@clean_errors
def backup_status(
    limit: int = typer.Option(5, "--limit", min=1, max=100, help="Attempts to show."),
) -> None:
    """The backup settings and the latest attempts."""
    from fathom.core.backup import display_remote, history

    home = fathom_home()
    b = load_config(home).backup
    console = Console()
    if not b.remote:
        console.print("No backup remote set (backup.remote in config.yaml).")
        return
    state = "on" if b.enabled and b.schedule else "off"
    console.print(
        f"Remote {display_remote(b.remote)}, branch {b.branch}; "
        f"schedule {b.schedule or '-'} ({state})",
        highlight=False,
        markup=False,
    )
    if b.auth_env:
        console.print(f"Token from secret {b.auth_env}", highlight=False, markup=False)
    rows = history(home, limit)
    if not rows:
        console.print("No backups yet.")
        return
    table = Table("When", "Result", "Detail")
    for row in rows:
        table.add_row(
            Text(str(row.get("at", ""))),
            "ok" if row.get("ok") else "[red]failed[/]",
            Text(str(row.get("detail", ""))),
        )
    console.print(table)
