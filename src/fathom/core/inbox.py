"""The scheduled inbox run: one thread per email.

``run_inbox`` first asks ``inbox-calendar`` for the new messages (one turn on
``inbox-<YYYY-MM-DD>-list``, a JSON reply), then sends one turn per message on
its own thread ``inbox-<YYYY-MM-DD>-<hash>``. A question or an approval stops
only that email's thread; the run moves on to the next email.

``<home>/inbox-state.json`` (``{"processed": [ids]}``, newest last, the newest
``STATE_LIMIT`` kept) records an email once its turn ends, completed or paused,
so it is never handled twice. A turn that raises is not recorded: the next run
retries it.

Message ids come from the model reading mail: they are data. They are hashed
for thread names and never become part of a path.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from fathom.core.routines import discover_routines
from fathom.core.session import FathomSession, PendingInterrupt, SessionResult

STATE_FILE = "inbox-state.json"
STATE_LIMIT = 5000
MAX_ID_LEN = 256
# Message ids are tokens: no spaces, nothing that could read as a sentence.
_ID_RE = re.compile(rf"[A-Za-z0-9._@<>+=/:-]{{1,{MAX_ID_LEN}}}")
MAX_LIST_THREADS = 50
LIST_PROMPT = (
    "Ask the inbox-calendar agent for the new messages in the owner's inbox. "
    "This turn lists only: save, file, change, draft and send nothing, and ask "
    "the owner nothing (no ask_user); each message is handled later on its own. "
    'Reply with only {"messages": [{"id": …, "subject": …, "from": …}]} as '
    "JSON, one entry per new message (from: the sender's address)."
)
EMAIL_PROMPT = "Handle email {id} following your inbox rules."
RULES_HEADING = "Inbox rules:"
THREAD_PREFIX = "inbox-"
_THREAD_RE = re.compile(r"^inbox-\d{4}-\d{2}-\d{2}-([0-9a-f]{10})$")


class InboxListError(Exception):
    """The inbox could not be listed (the run handles nothing)."""


@dataclass(frozen=True)
class InboxResult:
    handled: int
    waiting: int
    failed: int
    warnings: list[str] = field(default_factory=list, compare=False)


def message_hash(message_id: str) -> str:
    return hashlib.sha1(message_id.encode("utf-8"), usedforsecurity=False).hexdigest()[:10]


def list_thread(day: date, n: int = 1) -> str:
    """The day's list thread; ``n > 1`` names a fresh one (``-list-<n>``)."""
    base = f"{THREAD_PREFIX}{day.isoformat()}-list"
    return base if n == 1 else f"{base}-{n}"


def email_prompt(message_id: str, rules: str | None) -> str:
    """The per-email turn: the brief's sentence, then the inbox routine's body."""
    text = EMAIL_PROMPT.format(id=message_id)
    return f"{text}\n\n{RULES_HEADING}\n\n{rules.strip()}" if rules else text


def inbox_rules(home: Path) -> str | None:
    """The body of the ``inbox`` routine (a ``<home>/routines/inbox.md`` wins)."""
    routine = discover_routines(home).get("inbox")
    return routine.prompt if routine is not None and routine.prompt else None


def inbox_thread(message_id: str, day: date) -> str:
    return f"{THREAD_PREFIX}{day.isoformat()}-{message_hash(message_id)}"


def thread_hash(thread_id: str) -> str | None:
    """The message hash of an email thread ``inbox-<date>-<hash>``, else None."""
    m = _THREAD_RE.fullmatch(thread_id)
    return m[1] if m else None


# -- state ----------------------------------------------------------------------


def load_state(home: Path) -> list[str]:
    path = Path(home) / STATE_FILE
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as e:
        raise InboxListError(f"{STATE_FILE} is not valid JSON: {e}") from None
    ids = data.get("processed") if isinstance(data, dict) else None
    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
        raise InboxListError(f'{STATE_FILE} must be {{"processed": [ids]}}')
    return ids


def save_state(home: Path, processed: list[str]) -> None:
    """Write the newest ``STATE_LIMIT`` ids atomically."""
    path = Path(home) / STATE_FILE
    text = json.dumps({"processed": processed[-STATE_LIMIT:]}, ensure_ascii=False)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".inbox-state.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


# -- the list turn --------------------------------------------------------------


def _valid_id(value: Any) -> bool:
    return isinstance(value, str) and _ID_RE.fullmatch(value) is not None


def parse_listing(
    reply: str | None, skip: Callable[[dict[str, Any]], bool] | None = None
) -> tuple[list[str], list[str]]:
    """``(message ids, warnings)`` from the list turn's reply.

    A message ``skip`` names (a mail that capture from email takes, F-037:
    tagged and from a safe sender) is left out: it is a note to Fathom, not
    mail.

    Raises InboxListError when the reply is not ``{"messages": [{"id": ...}]}``.
    Entries whose id is not a token (``_ID_RE``: no spaces, at most
    ``MAX_ID_LEN`` characters) are skipped with a warning: an id comes from
    mail and is put in a turn, so it must never carry a sentence.
    """
    text = (reply or "").strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL)
    try:
        data = json.loads(fenced[1] if fenced else text)
    except ValueError:
        raise InboxListError("the inbox list reply is not JSON") from None
    msgs = data.get("messages") if isinstance(data, dict) else None
    if not isinstance(msgs, list) or not all(isinstance(m, dict) for m in msgs):
        raise InboxListError('the inbox list reply is not {"messages": [...]}')
    if msgs and not any("id" in m for m in msgs):
        raise InboxListError("the inbox list reply has no message ids")
    ids: list[str] = []
    warnings: list[str] = []
    for m in msgs:
        mid = m.get("id")
        if skip is not None and skip(m):
            continue
        if not _valid_id(mid):
            warnings.append("inbox: skipped a message with an unusable id")
        elif mid not in ids:
            ids.append(mid)
    return ids, warnings


def _start(session: FathomSession, thread_id: str, text: str) -> SessionResult:
    """Send ``text``, unless the thread is already waiting: then that interrupt."""
    waiting = session.pending(thread_id)
    if waiting is not None:
        return SessionResult(reply=None, interrupt=waiting, commit=None)
    return session.send(thread_id, text)


def _finish(
    session: FathomSession,
    thread_id: str,
    result: SessionResult,
    on_interrupt: Callable[[PendingInterrupt], dict] | None,
    warnings: list[str],
) -> SessionResult:
    warnings.extend(result.warnings)
    if on_interrupt is not None:
        while result.interrupt is not None:
            result = session.resume(thread_id, on_interrupt(result.interrupt))
            warnings.extend(result.warnings)
    return result


def _list_thread_for(
    session: FathomSession,
    day: date,
    on_interrupt: Callable[[PendingInterrupt], dict] | None,
) -> str:
    """The day's list thread, or (nobody to answer a waiting one) a fresh one.

    A waiting list thread stays listed for ``fathom chat``; it never blocks
    the inbox for the rest of the day.
    """
    if on_interrupt is not None:
        return list_thread(day)
    for n in range(1, MAX_LIST_THREADS + 1):
        thread_id = list_thread(day, n)
        if session.pending(thread_id) is None:
            return thread_id
    raise InboxListError(
        f"{MAX_LIST_THREADS} list threads for {day.isoformat()} are waiting for you"
    )


def list_new_messages(
    session: FathomSession,
    day: date,
    on_interrupt: Callable[[PendingInterrupt], dict] | None = None,
    warnings: list[str] | None = None,
) -> list[str]:
    """One turn on the day's list thread; the message ids of its JSON reply."""
    warnings = warnings if warnings is not None else []
    thread_id = _list_thread_for(session, day, on_interrupt)
    try:
        result = _start(session, thread_id, LIST_PROMPT)
        result = _finish(session, thread_id, result, on_interrupt, warnings)
    except Exception as e:
        raise InboxListError(f"the list turn failed ({type(e).__name__})") from e
    if result.interrupt is not None:
        raise InboxListError(
            f"listing the inbox is waiting for you on thread {thread_id}"
        )
    from fathom.core.mail_capture import is_capture

    cfg = session.cfg
    ids, problems = parse_listing(
        result.reply, lambda m: is_capture(m.get("subject"), cfg, m.get("from"))
    )
    warnings.extend(problems)
    return ids


# -- the run --------------------------------------------------------------------


def run_inbox(
    session: FathomSession,
    today: date | None = None,
    on_interrupt: Callable[[PendingInterrupt], dict] | None = None,
) -> InboxResult:
    """List the new email, then handle each message on its own thread.

    With ``on_interrupt`` (a terminal) each interrupt is answered inline;
    without it a paused email stays waiting on its thread for ``fathom chat``.
    """
    day = today or date.today()
    processed = load_state(session.home)
    warnings: list[str] = []
    ids = list_new_messages(session, day, on_interrupt, warnings)
    done = set(processed)
    rules = inbox_rules(session.home)
    handled = waiting = failed = 0
    for mid in ids:
        if mid in done:
            continue
        thread_id = inbox_thread(mid, day)
        try:
            result = _start(session, thread_id, email_prompt(mid, rules))
            result = _finish(session, thread_id, result, on_interrupt, warnings)
        except Exception as e:  # noqa: BLE001 - the next run retries this email
            failed += 1
            warnings.append(f"inbox: {thread_id} failed ({type(e).__name__})")
            continue
        if result.interrupt is not None:
            waiting += 1
        else:
            handled += 1
        processed.append(mid)
        done.add(mid)
        save_state(session.home, processed)
    return InboxResult(handled, waiting, failed, warnings)
