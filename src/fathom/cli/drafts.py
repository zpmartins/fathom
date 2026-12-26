"""``fathom`` commands moved out of ``fathom.cli.app`` (C1): drafts."""

from __future__ import annotations

import typer
from rich.console import Console

from fathom.cli.app import (
    _draft,
    clean_errors,
    drafts_app,
)
from fathom.core.config import (
    fathom_home,
)


@drafts_app.command("list")
@clean_errors
def drafts_list() -> None:
    """Replies an agent drafted for you to review, newest first."""
    from fathom.core import drafts

    items = drafts.all_drafts(fathom_home())
    console = Console()
    if not items:
        console.print("No drafted replies.")
        return
    for d in items:
        state = " (sending)" if d.status == "sending" else ""
        to = ", ".join(d.to) or "(reply)"
        console.print(
            f"{d.id}  {d.channel:<5} {to} — {d.subject or d.about or '(no subject)'}"
            f"{state}",
            markup=False,
            highlight=False,
        )


@drafts_app.command("show")
@clean_errors
def drafts_show(draft_id: str = typer.Argument(..., help="Draft id (d-...).")) -> None:
    """Print one draft in full."""
    d = _draft(draft_id)
    lines = [f"{d.channel} draft {d.id} ({d.status})", f"To: {', '.join(d.to)}"]
    if d.cc:
        lines.append(f"Cc: {', '.join(d.cc)}")
    if d.subject:
        lines.append(f"Subject: {d.subject}")
    if d.about:
        lines.append(f"Replying to: {d.about}")
    lines += ["", d.body]
    Console().print("\n".join(lines), markup=False, highlight=False)


@drafts_app.command("reopen")
@clean_errors
def drafts_reopen(
    draft_id: str = typer.Argument(..., help="Draft id (d-...)."),
) -> None:
    """Make a draft editable again after a rejected or failed send."""
    from fathom.core import drafts

    _draft(draft_id)
    drafts.reopen(fathom_home(), draft_id)
    Console().print(f"{draft_id} is a draft again.", markup=False)


@drafts_app.command("discard")
@clean_errors
def drafts_discard(
    draft_id: str = typer.Argument(..., help="Draft id (d-...)."),
) -> None:
    """Delete a draft (it was sent, or you do not want it)."""
    from fathom.core import drafts

    _draft(draft_id)
    drafts.discard(fathom_home(), draft_id)
    Console().print(f"Discarded {draft_id}.", markup=False)
