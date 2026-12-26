"""The review queue for captures from email (F-039).

With ``mail_capture.review: true`` a tagged mail from a safe sender is not
filed straight into the inbox page. It waits in **Waiting for you** (and in
``fathom capture-mail review``) with the text Fathom would capture. The
owner accepts it as it is, edits the text first, or rejects it. Accepting
files it exactly as capture from email would have (``add_capture`` with
``source="email"``, dates counted from when the mail arrived); rejecting
files nothing. Off by default: filing straight in stays the default.

The queue is ``<home>/capture_pending.json`` (0600). A waiting capture
never expires: it is the owner's own note, so it stays until answered. An
answered one is kept ``KEEP_DONE_DAYS`` for the record, then forgotten. At
most ``MAX_WAITING`` wait at once; past that a mail is left for the next
check (it counts as failed, so it is tried again).
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import secrets
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fathom.core import mail_events, mail_files
from fathom.core.mail_files import files_note
from fathom.core.quick_capture import MAX_TEXT, add_capture
from fathom.core.vault import Vault

QUEUE_FILE = "capture_pending.json"
KEEP_DONE_DAYS = 30
MAX_WAITING = 200


class ReviewError(ValueError):
    """An answer that cannot be given (empty text, a bad kind)."""


class QueueFull(ReviewError):
    """``MAX_WAITING`` captures already wait."""


class QueueUnreadable(OSError):
    """The queue file is there but cannot be read: never written over."""


@dataclass
class Waiting:
    id: str
    text: str  # what would be captured; the owner may edit it
    subject: str
    sender: str
    written: str  # naive local time the capture counts from (when the mail arrived)
    created: str  # UTC, when it was queued
    status: str = "pending"  # pending, accepted, rejected
    decided: str | None = None
    result: str | None = None
    edited: bool = False
    files: list[str] = field(default_factory=list)  # F-041: names of held files


def _now() -> datetime:
    return datetime.now(UTC)


@contextlib.contextmanager
def _locked(home: Path) -> Iterator[Path]:
    home = Path(home)
    home.mkdir(parents=True, exist_ok=True)
    fd = os.open(home / (QUEUE_FILE + ".lock"), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield home / QUEUE_FILE
    finally:
        os.close(fd)


_FIELDS = set(Waiting.__dataclass_fields__)


def _load(path: Path) -> list[Waiting]:
    """The queue. A file that is there but cannot be read raises
    ``QueueUnreadable`` (it holds the owner's notes: nothing writes over it);
    unknown keys are ignored."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as e:
        raise QueueUnreadable(
            f"{path.name} cannot be read ({type(e).__name__}); fix or move it "
            "aside, nothing was changed"
        ) from None
    if not isinstance(data, list):
        raise QueueUnreadable(f"{path.name} is not a list; nothing was changed")
    out = []
    for d in data:
        if not isinstance(d, dict):
            continue
        with contextlib.suppress(TypeError):
            out.append(Waiting(**{k: v for k, v in d.items() if k in _FIELDS}))
    return out


def _save(path: Path, queue: list[Waiting]) -> None:
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump([asdict(i) for i in queue], f, ensure_ascii=False, indent=1)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def _tidy(queue: list[Waiting], now: datetime) -> list[Waiting]:
    """Forget answered captures after ``KEEP_DONE_DAYS``; waiting ones stay."""
    keep = []
    for i in queue:
        if i.status != "pending" and i.decided:
            with contextlib.suppress(ValueError):
                if now - datetime.fromisoformat(i.decided) > timedelta(
                    days=KEEP_DONE_DAYS
                ):
                    continue
        keep.append(i)
    return keep


def enqueue(
    home: Path,
    text: str,
    subject: str,
    sender: str,
    written: datetime,
    files: list[tuple[str, bytes]] | None = None,
) -> Waiting:
    """Hold a capture for the owner, with the mail's ``files`` (F-041: kept
    out of the vault until it is accepted). Raises ``QueueFull``."""
    with _locked(home) as path:
        queue = _tidy(_load(path), _now())
        if sum(i.status == "pending" for i in queue) >= MAX_WAITING:
            raise QueueFull(
                f"{MAX_WAITING} captures already wait for review; "
                "this one is tried again at the next check"
            )
        known = {i.id for i in queue}
        new_id = "c-" + secrets.token_hex(4)
        while new_id in known:
            new_id = "c-" + secrets.token_hex(4)
        item = Waiting(
            id=new_id,
            text=text[:MAX_TEXT],
            subject=subject[:200],
            sender=sender[:200],
            written=written.replace(tzinfo=None).isoformat(timespec="seconds"),
            created=_now().isoformat(timespec="seconds"),
        )
        if files:
            item.files = mail_files.hold(home, new_id, files)
        queue.append(item)
        _save(path, queue)
    return item


def items(home: Path, status: str | None = "pending") -> list[Waiting]:
    """The captures in the queue (default: those still waiting), oldest first."""
    with _locked(home) as path:
        loaded = _load(path)
        tidy = _tidy(loaded, _now())
        if len(tidy) != len(loaded) and path.exists():
            _save(path, tidy)
    return [i for i in tidy if status is None or i.status == status]


def count(home: Path) -> int | None:
    """How many wait; ``None`` when the queue file cannot be read."""
    try:
        return len(items(home))
    except QueueUnreadable:
        return None


def answer(
    home: Path,
    vault: Vault,
    item_id: str,
    accept: bool,
    text: str | None = None,
) -> Waiting:
    """Accept (file it now, with ``text`` if the owner edited it) or reject a
    waiting capture. Raises ``KeyError`` for an unknown id, ``ValueError``
    for one already answered or an empty edit, and ``VaultBusy`` when a turn
    holds the vault (nothing changes: it still waits)."""
    from fathom.core.worklog import VaultBusy

    with _locked(home) as path:
        queue = _tidy(_load(path), _now())
        item = next((i for i in queue if i.id == item_id), None)
        if item is None:
            raise KeyError(item_id)
        if item.status != "pending":
            raise ValueError(f"{item_id} is already {item.status}")
        if not accept:
            item.status, item.result = "rejected", "Not filed."
            mail_files.drop(home, item.id)
        else:
            if text is not None:
                edited = " ".join(str(text).split())[:MAX_TEXT]
                if not edited:
                    raise ReviewError("the text is empty")
                if edited != item.text:
                    item.text, item.edited = edited, True
            try:
                written = datetime.fromisoformat(item.written)
            except ValueError:
                written = datetime.now()
            if mail_events.is_event(item.text):  # F-038: into the calendar
                try:
                    event = mail_events.parse_event(item.text, written)
                    if event.start < mail_events.now():
                        raise mail_events.EventError(
                            f"{event.start:%Y-%m-%d %H:%M} has already passed"
                        )
                    done = mail_events.create(home, event)
                except Exception as e:  # noqa: BLE001 - it keeps waiting
                    _save(path, queue)
                    why = str(e) if isinstance(e, mail_events.EventError) else type(e).__name__
                    raise ReviewError(f"not added: {why}; it still waits") from None
                item.status = "accepted"
                item.result = f"event: {event.title}, {event.when()}; {done}"
                item.decided = _now().isoformat(timespec="seconds")
                _save(path, queue)
                return item

            def busy() -> None:
                raise VaultBusy("Fathom is busy with a turn; try again in a minute")

            notes: list[str] = []
            try:
                with vault.lock(on_wait=busy):
                    held = mail_files.held(home, item.id) if item.files else []
                    stems, notes = mail_files.keep(
                        home, vault, held, item.text, item.sender, written.date()
                    )
                    cap = add_capture(
                        vault,
                        mail_files.with_links(item.text, stems),
                        now=written,
                        source="email",
                        wait=False,
                    )
            except VaultBusy:
                raise
            except ValueError as e:
                # Not filed: it keeps waiting (with the owner's edit) for another try.
                _save(path, queue)
                raise ReviewError(f"not filed: {e}; it still waits") from None
            label = {
                "todo": "to-do",
                "note": "note",
                "log": "worklog",
                "decision": "decision",
            }[cap.kind]
            item.status, item.result = "accepted", f"{label}: {cap.text[:120]}"
            if item.files:
                item.result += files_note(len(stems), notes, "kept")
                mail_files.drop(home, item.id)
        item.decided = _now().isoformat(timespec="seconds")
        _save(path, queue)
    return item


def preview(vault: Vault, item: Waiting) -> dict[str, Any]:
    """What accepting would file: kind, text, owner, due (no write)."""
    from fathom.core import mail_events
    from fathom.core.quick_capture import _PREFIX_RE, parse_capture

    if mail_events.is_event(item.text):
        try:
            written = datetime.fromisoformat(item.written)
        except ValueError:
            written = datetime.now()
        return mail_events.preview(item.text, written)

    m = _PREFIX_RE.match(item.text)
    if m and (m["p"] or "").lower() in ("log", "worklog"):
        return {"kind": "log", "text": item.text[m.end() :].strip()}
    if m and (m["p"] or "").lower() == "decision":
        return {"kind": "decision", "text": item.text[m.end() :].strip()}
    try:
        written = datetime.fromisoformat(item.written)
        cap = parse_capture(item.text, vault, written.date())
    except ValueError:
        return {"kind": "note", "text": item.text}
    return {
        "kind": cap.kind,
        "text": cap.text,
        "owner": cap.owner,
        "due": cap.due.isoformat() if cap.due else None,
    }


def describe(vault: Vault | None, item: Waiting) -> dict[str, Any]:
    """A queued capture as the web UI and the CLI show it."""
    out = asdict(item)
    if vault is not None and item.status == "pending":
        out["preview"] = preview(vault, item)
    return out
