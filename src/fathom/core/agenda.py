"""Today's agenda: the owner's calendar events for a day, kept as a small cache.

Fathom has no calendar code of its own (F-007): the events come from one
agent turn that asks ``inbox-calendar`` for the day's events as JSON. The
parsed list is kept in ``<home>/agenda/<date>.json`` so the Today screen and
"start notes from this event" and meeting prep (``core/prep.py``) work
without a model call each time. The cache is refreshed by the Today screen's Refresh button,
``fathom agenda --refresh``, and before each scheduled ``daily-brief`` run.

The cache lives in the Fathom home, not the vault: it is a copy of what the
calendar says, not knowledge, and it is never committed.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

AGENDA_DIR = "agenda"
KEEP_DAYS = 14
MAX_EVENTS = 100
_TIME_RE = re.compile(
    r"^(\d{1,2})(?:[:.](\d{2}))?(?::\d{2}(?:\.\d+)?)?\s*([ap])?\.?\s*(?:m\.?)?$",
    re.IGNORECASE,
)
_THREAD_RE = re.compile(r"^agenda-(\d{4}-\d{2}-\d{2})(?:-[0-9]+)?$")
EVENT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:@=+/-]{0,299}$")


@dataclass
class Event:
    id: str
    title: str
    start: str  # "HH:MM", or "" for an all-day event
    end: str = ""
    attendees: list[str] = field(default_factory=list)
    location: str = ""
    join_url: str = ""  # an https link to join online 


@dataclass
class Agenda:
    day: str
    fetched_at: str
    events: list[Event]
    source: str = "calendar"

    def to_json(self) -> dict[str, Any]:
        return {
            "day": self.day,
            "fetched_at": self.fetched_at,
            "source": self.source,
            "events": [asdict(e) for e in self.events],
        }


def agenda_thread(day: date, now: datetime | None = None) -> str:
    """A fresh thread for one read of ``day``'s events.

    Each read gets its own thread, so the agent never sees (and copies) an
    earlier answer instead of asking the calendar again."""
    return f"agenda-{day.isoformat()}-{(now or datetime.now()):%H%M%S%f}"


def agenda_day(thread_id: str) -> date | None:
    """The day an agenda thread reads, or None for any other thread."""
    m = _THREAD_RE.match(thread_id)
    if not m:
        return None
    try:
        return date.fromisoformat(m[1])
    except ValueError:
        return None


def agenda_request(day: date) -> str:
    """The text of the one turn that reads ``day``'s events."""
    return (
        f"Ask the inbox-calendar agent for the owner's calendar events on "
        f"{day.isoformat()}. Read only: change nothing in the calendar or the vault. "
        "Reply with only this JSON and nothing else: "
        '{"events": [{"id": "<event id>", "title": "…", "start": "HH:MM", '
        '"end": "HH:MM", "attendees": ["<names>"], "location": "…", '
        '"join_url": "<online meeting link or empty>"}]}. '
        'Use the local time of day; an all-day event has "start": "". '
        'If the calendar cannot be read, reply {"events": null}.'
    )


def _clip(value: Any, n: int) -> str:
    return " ".join(str(value or "").split())[:n]


def _hhmm(value: Any) -> str:
    """``"09:30"`` from ``"9:30"``, ``"09:30:00"`` or an ISO date-time."""
    text = str(value or "").strip()
    if not text:
        return ""
    if re.match(r"^\d{4}-\d{2}-\d{2}[T ]", text):
        try:
            dt = datetime.fromisoformat(text)
        except ValueError:
            return ""
        if dt.tzinfo is not None:
            dt = dt.astimezone()  # the server's local time
        return f"{dt:%H:%M}"
    m = _TIME_RE.match(text)
    if not m:
        return ""
    hour, minute = int(m[1]), int(m[2] or 0)
    if m[3]:  # 12-hour clock
        if not 1 <= hour <= 12:
            return ""
        hour = hour % 12 + (12 if m[3].lower() == "p" else 0)
    elif m[2] is None:
        return ""  # a bare number is not a time
    if hour > 23 or minute > 59:
        return ""
    return f"{hour:02d}:{minute:02d}"


def _event_id(raw: Any, title: str, start: str) -> str:
    text = str(raw or "").strip()
    if EVENT_ID_RE.match(text):
        return text
    digest = hashlib.sha256(f"{title}|{start}|{text}".encode()).hexdigest()[:12]
    return f"ev-{digest}"


def parse_events(reply: str | None) -> list[Event] | None:
    """The events in an agent reply, or None when it holds no usable list.

    Accepts ``{"events": [...]}`` or a bare list, optionally in a code fence.
    Entries without a title are skipped; strings are trimmed and capped.
    """
    text = (reply or "").strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL)
    try:
        data = json.loads(fenced[1] if fenced else text)
    except ValueError:
        return None
    if isinstance(data, dict):
        data = data.get("events")
    if not isinstance(data, list):
        return None
    events: list[Event] = []
    seen: set[str] = set()
    for item in data[:MAX_EVENTS]:
        if not isinstance(item, dict):
            continue
        title = _clip(item.get("title") or item.get("subject"), 300)
        if not title:
            continue
        start = _hhmm(item.get("start"))
        names = item.get("attendees")
        attendees = (
            [a for n in names[:100] if (a := _clip(n, 200))]
            if isinstance(names, list)
            else []
        )
        url = str(item.get("join_url") or "").strip()
        eid = _event_id(item.get("id"), title, start)
        if eid in seen:
            continue
        seen.add(eid)
        events.append(
            Event(
                id=eid,
                title=title,
                start=start,
                end=_hhmm(item.get("end")),
                attendees=list(dict.fromkeys(attendees)),
                location=_clip(item.get("location"), 300),
                join_url=url if url.startswith("https://") and len(url) < 2000 else "",
            )
        )
    events.sort(key=lambda e: (e.start != "", e.start, e.title))
    return events


def _path(home: Path, day: date) -> Path:
    return Path(home) / AGENDA_DIR / f"{day.isoformat()}.json"


def load_agenda(home: Path, day: date) -> Agenda | None:
    path = _path(home, day)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        events = [Event(**e) for e in data["events"]]
        return Agenda(
            day=str(data["day"]),
            fetched_at=str(data["fetched_at"]),
            events=events,
            source=str(data.get("source") or "calendar"),
        )
    except (OSError, ValueError, KeyError, TypeError):
        return None


def save_agenda(
    home: Path,
    day: date,
    events: list[Event],
    now: datetime | None = None,
    source: str = "calendar",
) -> Agenda:
    """Write the cache atomically (0600) and drop files older than two weeks."""
    agenda = Agenda(
        day=day.isoformat(),
        fetched_at=(now or datetime.now()).isoformat(timespec="seconds"),
        events=events,
        source=source,
    )
    folder = Path(home) / AGENDA_DIR
    folder.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".agenda-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(agenda.to_json(), fh, ensure_ascii=False, indent=1)
        os.chmod(tmp, 0o600)
        os.replace(tmp, _path(home, day))
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    _prune(folder, day)
    return agenda


def _prune(folder: Path, today: date) -> None:
    oldest = today - timedelta(days=KEEP_DAYS)
    for p in folder.glob("*.json"):
        try:
            if date.fromisoformat(p.stem) < oldest:
                p.unlink()
        except (ValueError, OSError):
            continue


def find_event(home: Path, event_id: str, day: date | None = None) -> Event | None:
    """The event with ``event_id`` in ``day``'s cached agenda (default today)."""
    agenda = load_agenda(home, day or date.today())
    if agenda is None:
        return None
    return next((e for e in agenda.events if e.id == event_id), None)


def refresh_agenda(
    session: Any, home: Path, day: date | None = None
) -> tuple[Agenda | None, Any, str]:
    """One agent turn that reads ``day``'s events; saves them when it can.

    Returns ``(agenda, result, thread_id)``: ``agenda`` is None when the turn
    waits for the owner or its reply holds no event list (the old cache is
    kept). An earlier read of the day that still waits is returned instead
    of starting another; answering it (``save_reply``) saves the events.
    """
    day = day or date.today()
    for p in session.pending_threads():
        if agenda_day(p.thread_id) == day:
            # An earlier read waits for the owner: answering it saves the events.
            from fathom.core.session import SessionResult

            waiting = SessionResult(reply=None, interrupt=p, commit=None)
            return None, waiting, p.thread_id
    thread_id = agenda_thread(day)
    result = session.send(thread_id, agenda_request(day))
    return save_reply(home, day, result), result, thread_id


def save_reply(home: Path, day: date, result: Any) -> Agenda | None:
    """Save the events of a finished agenda turn; None if it waits or holds none."""
    if result.interrupt is not None:
        return None
    events = parse_events(result.reply)
    if events is None:
        return None
    return save_agenda(home, day, events)
