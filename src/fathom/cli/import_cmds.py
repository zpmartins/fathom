"""``fathom`` commands moved out of ``fathom.cli.app`` (C1): import_cmds."""

from __future__ import annotations

from pathlib import Path
from typing import Any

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
from fathom.core.importer import MODES, ImportError_
from fathom.core.session import FathomSession
from fathom.core.vault import Vault


def _print(console: Console, text: str) -> None:
    console.print(text, markup=False, highlight=False)


def _show_repeat(console: Console, r: dict[str, Any], n_more: int) -> None:
    """What was imported before, and what each choice would do about it."""
    m, x = r["merge"], r["replace"]
    when = f" on {str(r['at'])[:10]}" if r["at"] else ""
    _print(
        console,
        f"Imported before: {r['source']}{when}, in raw/imports/{r['batch']}."
        + ("" if r["match"] == "name" else " (Another name, mostly the same notes.)")
        + (f" {n_more} more like it: --into picks one." if n_more else ""),
    )
    merge = f"  merge      add {m['new']} new, update {m['changed']} changed"
    if m["both"]:
        merge += f", keep both versions of {m['both']} you also edited"
    kept = m["yours"] + m["deleted"]
    if kept:
        merge += f", leave {kept} you edited or deleted as they are"
    _print(console, merge + "; nothing is removed")
    _print(console, "  duplicate  keep the earlier import and add a second copy")
    replace = (
        f"  replace    make it match this one: {x['new']} new, "
        f"{x['changed']} changed, {x['removed']} removed"
    )
    if x["yours"]:
        replace += f"; your edits to {x['yours']} are dropped"
    _print(console, replace + " (the old files stay in git's history)")


def _ask_mode() -> str:
    while True:
        try:
            answer = typer.prompt("Merge, duplicate or replace? (cancel to stop)")
        except typer.Abort:  # nobody to ask (a script), or Ctrl+C
            raise ImportError_(
                "imported before; nothing was changed. Choose with "
                "--again merge, --again duplicate or --again replace"
            ) from None
        answer = str(answer).strip().lower()
        if answer in (*MODES, "cancel"):
            return answer
        typer.echo("Type merge, duplicate, replace or cancel.")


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
    again: str | None = typer.Option(
        None,
        "--again",
        help="If this was imported before: merge, duplicate or replace "
        "(asked for if you leave it out).",
    ),
    into: str | None = typer.Option(
        None,
        "--into",
        help="The earlier import to merge with or replace "
        "(names: fathom import status).",
    ),
) -> None:
    """Copy a notes archive into raw/imports/ and commit it.

    An archive that was imported before is noticed, and you choose: merge it
    into the earlier import, keep a duplicate, or replace the earlier one.

    Nothing is ingested yet: `fathom import continue` has the librarian turn
    the notes into wiki pages, a few at a time."""
    from fathom.core.importer import find_repeats, plan_import, run_import
    from fathom.core.redaction import secret_values

    home = fathom_home()
    if again is not None and again not in MODES:
        raise ImportError_(f"--again takes {', '.join(MODES)}, not {again!r}")
    if into and again not in ("merge", "replace"):
        raise ImportError_("--into goes with --again merge or --again replace")
    vault = Vault(load_config(home).vault)
    plan = plan_import(path, secret_values(home))
    console = Console()
    try:
        info = plan.summary()
        _print(
            console,
            f"{info['name']} ({info['style']}): {info['notes']} notes, "
            f"{info['attachments']} attachments, {info['bytes'] / 1e6:.1f} MB",
        )
        for row in plan.skipped[:20]:
            _print(console, f"  skipped {row['path']}: {row['reason']}")
        if len(plan.skipped) > 20:
            console.print(f"  ... and {len(plan.skipped) - 20} more skipped")
        if dry_run:
            for target in info["sample"]:
                _print(console, f"  {target}")
        if dry_run or again is None:
            repeats = find_repeats(home, vault, plan)
            if repeats:
                _show_repeat(console, repeats[0], len(repeats) - 1)
                if not dry_run:
                    again = _ask_mode()
                    if again == "cancel":
                        console.print("Cancelled: nothing was copied.")
                        return
                    if again != "duplicate":
                        into = repeats[0]["batch"]
        if dry_run:
            console.print("Dry run: nothing was copied.")
            return
        result = run_import(home, vault, plan, again, into)
    finally:
        plan.close()
    if result["commit"] is None:
        _print(console, f"Nothing to change: {result['path']} is up to date.")
        return
    c = result["counts"]
    did = {
        "merge": f"Merged into {result['path']}: {c['new']} new, "
        f"{c['changed']} changed, {c['both']} kept in both versions.",
        "replace": f"Replaced {result['path']}: {c['new']} new, "
        f"{c['changed']} changed, {c['removed']} removed.",
    }.get(result["mode"], f"Imported {result['notes']} notes into {result['path']}.")
    if result["to_ingest"]:
        did += " Run `fathom import continue` to have the librarian ingest them."
    _print(console, did)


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
                _, note, thread_id, updated = claim_next(home, session.vault, batch)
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
                    result = session.send(thread_id, ingest_prompt(note, updated))
                drive(session, console, result, thread_id)
            done += 1
        console.print(f"Ingested {done} note{'s' * (done != 1)}.")
