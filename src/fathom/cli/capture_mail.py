"""``fathom`` commands moved out of ``fathom.cli.app`` (C1): capture_mail."""

from __future__ import annotations

from pathlib import Path

import typer

from fathom.cli.app import (
    _fail,
    capture_mail_app,
    clean_errors,
)
from fathom.core.config import (
    fathom_home,
    load_config,
)
from fathom.core.vault import Vault


@capture_mail_app.callback()
@clean_errors
def capture_mail_cmd(
    ctx: typer.Context,
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Show what would be captured; capture nothing."
    ),
) -> None:
    """Check the mailbox now for mails tagged for Fathom (F-037).

    A mail from one of your safe senders whose subject has the tag
    ([fathom] by default) becomes a to-do, a note ("note:"), an idea
    ("idea:") or a worklog line ("log:"). A typed tag names the kind:
    [fathom task], [fathom idea], [fathom note], [fathom log] (F-040). No
    model reads the mail. With
    --dummy, the dummy mailbox is read instead of a mail server."""
    if ctx.invoked_subcommand is not None:
        return
    from fathom.core.mail_capture import MailCaptureError, run_check

    try:
        r = run_check(fathom_home(), dry_run=dry_run)
    except MailCaptureError as e:
        from fathom.core.doctor import as_typed

        raise _fail(as_typed(f"capture from email: {e}")) from None
    for o in r.outcomes:
        mark = {"captured": "✓", "queued": "?", "skipped": "·", "failed": "!"}[o.status]
        print(f"{mark} {o.subject}: {o.detail}")
    verb = "would capture" if dry_run else "captured"
    waits = f", {r.queued} waiting for review" if r.queued else ""
    print(f"Email: {r.captured} {verb}{waits}, {r.skipped} skipped, {r.failed} failed.")
    if r.queued and not dry_run:
        print("Review them in Waiting for you, or: fathom capture-mail review")


@capture_mail_app.command("review")
@clean_errors
def capture_mail_review(
    accept: str = typer.Option(
        "", "--accept", metavar="ID", help="File this waiting capture now."
    ),
    reject: str = typer.Option(
        "", "--reject", metavar="ID", help="Drop this waiting capture."
    ),
    text: str = typer.Option(
        "", "--text", help="With --accept: file this text instead (your edit)."
    ),
) -> None:
    """List the captures from email that wait for review (F-039), or answer
    one. They wait when mail_capture.review is on."""
    from fathom.core import capture_review as cr
    from fathom.core.worklog import VaultBusy

    home = fathom_home()
    vault = Vault(load_config(home).vault)
    try:
        cr.items(home)
    except cr.QueueUnreadable as e:
        raise _fail(str(e)) from None
    if accept and reject:
        raise _fail("give --accept or --reject, not both")
    if text and not accept:
        raise _fail("--text goes with --accept")
    if accept or reject:
        try:
            item = cr.answer(
                home, vault, (accept or reject).strip(), bool(accept), text or None
            )
        except KeyError:
            raise _fail(f"no capture waits with id {accept or reject}") from None
        except VaultBusy as e:
            raise _fail(f"{e}; it still waits") from None
        except ValueError as e:
            raise _fail(str(e)) from None
        print(f"{item.id} {item.status}: {item.result}")
        return
    waiting = cr.items(home)
    if not waiting:
        print("No captures wait for review.")
        return
    for i in waiting:
        p = cr.preview(vault, i)
        when = i.written[:16].replace("T", " ")
        print(f"{i.id}  {when}  from {i.sender}")
        label = {
            "todo": "to-do",
            "note": "note",
            "log": "worklog",
            "decision": "decision",
            "event": "event",
        }.get(p["kind"], "")
        extra = "".join(f" · {k} {p[k]}" for k in ("owner", "due") if p.get(k))
        print(f"    {label}: {p['text']}{extra}")
        if p.get("when") or p.get("problem"):
            print(f"    {p.get('when') or 'cannot add it yet: ' + p['problem']}")
        if i.files:
            print(f"    files: {', '.join(i.files)}")
    print(
        "Accept with: fathom capture-mail review --accept ID [--text ...]; "
        "reject with --reject ID"
    )


@capture_mail_app.command("send")
@clean_errors
def capture_mail_send(
    subject: str = typer.Argument(
        ..., help='The subject, e.g. "[fathom] Call Ana" or "[fathom idea] A guild".'
    ),
    sender: str = typer.Option(
        "",
        "--from",
        help="The sender's address (default: the dummy sender, "
        "you@dummy.example, which dummy mode always trusts).",
    ),
    body: str = typer.Option("", "--body", help="The mail's text."),
    attach: list[Path] = typer.Option(
        [],
        "--attach",
        help="A file to attach (up to 2 MB; repeat for more).",
        exists=True,
        dir_okay=False,
        readable=True,
    ),
) -> None:
    """Put a test mail in the dummy mailbox (read by `fathom --dummy capture-mail`
    and by fathom serve --dummy)."""
    from fathom.core import dummy
    from fathom.core.doctor import as_typed
    from fathom.core.mail_capture import DUMMY_SENDER, MailCaptureError, send_dummy

    home = fathom_home()
    sender = sender or DUMMY_SENDER
    try:
        files = [(p.name, p.read_bytes()) for p in attach]
        mail = send_dummy(home, subject, sender, body, files=files)
    except MailCaptureError as e:
        raise _fail(str(e)) from None
    with_files = f", {len(attach)} file(s) attached" if attach else ""
    print(f"In the dummy mailbox: {mail['subject']} (from {sender}{with_files}).")
    if not dummy.enabled():
        print(
            as_typed(
                "It is read only in dummy mode: fathom --dummy capture-mail "
                "(or fathom serve --dummy)."
            )
        )
