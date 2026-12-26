"""``fathom`` commands moved out of ``fathom.cli.app`` (C1): import_cmds."""

from __future__ import annotations

from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table
from rich.text import Text

from fathom.cli.app import (
    _agent_call,
    clean_errors,
    import_app,
)
from fathom.cli.interact import drive, render_interrupt
from fathom.core.config import (
    fathom_home,
    load_config,
)
from fathom.core.importer import ImportError_
from fathom.core.session import FathomSession
from fathom.core.vault import Vault


@import_app.command("notes")
@clean_errors
def import_notes(
    path: Path = typer.Argument(
        ...,
        exists=True,
        help="An Obsidian vault, a Notion export, or a folder or .zip of Markdown.",
    ),
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Only say what would be imported."
    ),
) -> None:
    """Copy a notes archive into raw/imports/ and commit it.

    Nothing is ingested yet: `fathom import continue` has the librarian turn
    the notes into wiki pages, a few at a time."""
    from fathom.core.importer import plan_import, run_import
    from fathom.core.redaction import secret_values

    home = fathom_home()
    plan = plan_import(path, secret_values(home))
    info = plan.summary()
    console = Console()
    console.print(
        f"{info['name']} ({info['style']}): {info['notes']} notes, "
        f"{info['attachments']} attachments, {info['bytes'] / 1e6:.1f} MB",
        markup=False,
        highlight=False,
    )
    for row in plan.skipped[:20]:
        console.print(
            f"  skipped {row['path']}: {row['reason']}", markup=False, highlight=False
        )
    if len(plan.skipped) > 20:
        console.print(f"  ... and {len(plan.skipped) - 20} more skipped")
    if dry_run:
        plan.close()
        for target in info["sample"]:
            console.print(f"  {target}", markup=False, highlight=False)
        console.print("Dry run: nothing was copied.")
        return
    cfg = load_config(home)
    try:
        result = run_import(home, Vault(cfg.vault), plan)
    finally:
        plan.close()
    console.print(
        f"Imported {result['notes']} notes into {result['path']}. "
        "Run `fathom import continue` to have the librarian ingest them.",
        markup=False,
        highlight=False,
    )


@import_app.command("status")
@clean_errors
def import_status() -> None:
    """Each import and how many of its notes are ingested."""
    from fathom.core.importer import batches

    home = fathom_home()
    rows = batches(home, Vault(load_config(home).vault))
    console = Console()
    if not rows:
        console.print("No imports yet (fathom import notes PATH).")
        return
    table = Table("Import", "From", "Kind", "When", "Ingested")
    for b in rows:
        table.add_row(
            Text(b["batch"]),
            Text(str(b["source"])),
            Text(str(b["style"])),
            Text(str(b["at"] or "")),
            f"{b['done']} of {b['notes']}",
        )
    console.print(table)


@import_app.command("continue")
@clean_errors
def import_continue(
    limit: int = typer.Option(
        5, "--limit", min=1, max=200, help="Notes to ingest in this run."
    ),
    batch: str | None = typer.Option(None, "--batch", help="Only this import."),
) -> None:
    """Have the librarian ingest the next imported notes, one turn per note.

    Each note is its own conversation; a note whose turn stops early (an
    unanswered question, an error) is tried again next time."""
    from fathom.core.importer import claim_next, ingest_prompt

    console = Console()
    with FathomSession() as session:
        home = session.home
        done = 0
        for _ in range(limit):
            try:
                _, note, thread_id = claim_next(home, session.vault, batch)
            except ImportError_ as e:
                if done == 0:
                    raise
                console.print(str(e), markup=False, highlight=False)
                break
            console.print(f"ingesting {note}", markup=False, highlight=False)
            # The session records how each turn ends (done, waiting, failed).
            with _agent_call(thread_id):
                pending = session.pending(thread_id)
                if pending is not None:
                    result = session.resume(
                        thread_id, render_interrupt(console, pending)
                    )
                else:
                    result = session.send(thread_id, ingest_prompt(note))
                drive(session, console, result, thread_id)
            done += 1
        console.print(f"Ingested {done} note{'s' * (done != 1)}.")
