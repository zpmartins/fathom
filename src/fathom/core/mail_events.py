"""Calendar capture from email (F-038).

``[fathom event] Lunch with Ana friday 12:30 for 1h`` (or ``[fathom meeting]``,
or ``event:`` after the plain tag) from a safe sender becomes a calendar event
in the owner's own calendar. Creating an event writes outside the vault, so it
never happens at once: each one waits in Waiting for you, whatever the review
setting, and **Add to calendar** creates it. Reject drops it.

The text gives the title, the day (``today``, ``tomorrow``, ``friday``,
``next tue``, ``2026-12-22``, ``22/12``), the time (``12:30``, ``at 9``,
``3pm``) and how long (``for 45m``, ``for 1h``, ``for 1.5h``; 30 minutes when
not said). A day without a time, or a time already gone, is refused with the
reason. Nobody is invited: the event is the owner's alone.

No model is involved and Fathom knows no calendar by name (ADR-0018):
``mail_capture.calendar`` (Settings → Integrations → Connections) names the
MCP server, its tool that creates an event, and the argument templates. The
mail server and the calendar server can differ. In dummy mode the
event goes into ``<home>/dummy-calendar.json``. A create tool set to Block in
Settings → MCP servers is not called.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fathom.core.config import FathomConfig, load_config
from fathom.core.connections import blocked, fill

PREFIX_RE = re.compile(r"(?i)^\s*event\s*:\s*")
DEFAULT_MINUTES = 30
MAX_MINUTES = 12 * 60
DUMMY_CALENDAR = "dummy-calendar.json"
DUMMY_KEEP = 200
DUMMY_SERVER = "dummy calendar"
NO_CALENDAR = (
    "no calendar to add events to: pick an MCP server and its tool under Settings → "
    "Integrations → Connections → Calendar (mail_capture.calendar in config.yaml)"
)
_TIME_RE = re.compile(
    r"(?:^|\s)(?:at\s+)?(?P<h>[01]?\d|2[0-3])(?:[:.h](?P<m>[0-5]\d))?\s*(?P<ap>am|pm)?(?![\w/:-])",
    re.IGNORECASE,
)
_FOR_RE = re.compile(
    r"(?:^|\s)for\s+(?P<n>\d+(?:[.,]\d+)?)\s*(?P<u>m|min|mins|minutes?|h|hr|hrs|hours?)(?![\w])",
    re.IGNORECASE,
)


class EventError(ValueError):
    """The text is not an event Fathom can add, or the calendar refused it."""


@dataclass
class Event:
    title: str
    start: datetime  # local, naive
    minutes: int

    @property
    def end(self) -> datetime:
        return self.start + timedelta(minutes=self.minutes)

    def when(self) -> str:
        """``Fri 2026-12-25 12:30–13:30`` for cards and results."""
        return (
            f"{self.start:%a %Y-%m-%d %H:%M}"
            f"–{self.end:%H:%M}"
        )


def now() -> datetime:
    """The local time (naive); tests set it."""
    return datetime.now()


def is_event(text: str) -> bool:
    return bool(PREFIX_RE.match(text))


def parse_event(text: str, written: datetime) -> Event:
    """The event in a capture's text; ``written`` is when the mail arrived
    (local, naive), from which "tomorrow" counts."""
    from fathom.core.quick_capture import _STRONG, _WEAK, _resolve_due

    # In an event a short day ("tue", "22/12") is a day anywhere, not only
    # after "on" or "by" as in a to-do.
    day_re = re.compile(
        r"(?:^|\s)(?:(?:on|by)\s+)?(?P<w>" + _STRONG + "|" + _WEAK + r")(?![\w'’/-])",
        re.IGNORECASE,
    )

    text = " ".join(PREFIX_RE.sub("", text, count=1).split())
    minutes = DEFAULT_MINUTES
    m = _FOR_RE.search(text)
    if m:
        n = float(m["n"].replace(",", "."))
        minutes = round(n * 60) if m["u"].lower().startswith("h") else round(n)
        text = (text[: m.start()] + text[m.end() :]).strip()
        if not 5 <= minutes <= MAX_MINUTES:
            raise EventError("an event lasts from 5 minutes to 12 hours")
    day = None
    for d in day_re.finditer(text):
        day = _resolve_due(d["w"], written.date())
        if day is not None:
            text = (text[: d.start()] + " " + text[d.end() :]).strip()
            break
    t = None
    for c in _TIME_RE.finditer(text):
        h = int(c["h"])
        # a bare number is a time only after "at" or with am/pm or minutes
        if not (c["m"] or c["ap"] or c[0].strip().lower().startswith("at")):
            continue
        if c["ap"]:
            if h > 12 or h == 0:
                continue
            h = h % 12 + (12 if c["ap"].lower() == "pm" else 0)
        t = (h, int(c["m"] or 0))
        text = (text[: c.start()] + " " + text[c.end() :]).strip()
        break
    title = " ".join(text.split()).strip(" ,.;-") or "Event"
    if t is None:
        raise EventError(
            "say when it starts, such as 'friday 12:30' or 'tomorrow at 9am'"
            " (all-day events are not supported)"
        )
    start = datetime.combine(day or written.date(), datetime.min.time()).replace(
        hour=t[0], minute=t[1]
    )
    if start < written - timedelta(minutes=1):
        raise EventError(f"{start:%Y-%m-%d %H:%M} has already passed")
    return Event(title=title[:200], start=start, minutes=minutes)


# -- where events go -----------------------------------------------------------


def target(home: Path, cfg: FathomConfig | None = None) -> dict[str, Any] | None:
    """The tool that creates an event: the dummy calendar in dummy mode, else
    ``mail_capture.calendar``."""
    from fathom.core import dummy

    if dummy.enabled():
        return {"server": DUMMY_SERVER, "tool": DUMMY_CALENDAR, "args": {}}
    cfg = cfg or load_config(Path(home))
    return cfg.mail_capture.calendar.model_dump() if cfg.mail_capture.calendar else None


def _values(event: Event) -> dict[str, Any]:
    start = event.start.astimezone()  # naive local -> aware local
    end = event.end.astimezone()
    return {
        "subject": event.title,
        "start": event.start.isoformat(timespec="seconds"),
        "end": event.end.isoformat(timespec="seconds"),
        "start_utc": start.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S"),
        "end_utc": end.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S"),
        "start_iso": start.isoformat(timespec="seconds"),
        "end_iso": end.isoformat(timespec="seconds"),
        "minutes": event.minutes,
    }


def call_args(spec: dict[str, Any], event: Event) -> dict[str, Any]:
    return fill(dict(spec.get("args") or {}), _values(event))


def create(home: Path, event: Event, cfg: FathomConfig | None = None) -> str:
    """Add the event to the calendar (only after the owner's go-ahead);
    a short result. Raises ``EventError``."""
    home = Path(home)
    cfg = cfg or load_config(home)
    spec = target(home, cfg)
    if spec is None:
        raise EventError(NO_CALENDAR)
    if spec["server"] == DUMMY_SERVER:
        add_dummy(home, event)
        return "added to the dummy calendar"
    if blocked(home, spec["server"], spec["tool"]):
        raise EventError(
            f"{spec['server']}/{spec['tool']} is set to Block in Settings → MCP servers"
        )
    from fathom.core.doctor import open_hub

    with open_hub(home, cfg) as hub:
        text = hub.call_full(
            spec["server"], spec["tool"], call_args(spec, event), max_chars=20_000
        )
    if text.startswith("Error:"):
        raise EventError(text.removeprefix("Error:").strip()[:300] or "the calendar refused it")
    return f"added to the calendar ({spec['server']})"


# -- the dummy calendar ---------------------------------------------------------


def dummy_events(home: Path) -> list[dict[str, Any]]:
    try:
        data = json.loads((Path(home) / DUMMY_CALENDAR).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    events = data.get("events") if isinstance(data, dict) else None
    return events if isinstance(events, list) else []


def add_dummy(home: Path, event: Event) -> dict[str, Any]:
    entry = {
        "id": f"dummy-event-{secrets.token_hex(6)}",
        "subject": event.title,
        "start": event.start.isoformat(timespec="minutes"),
        "end": event.end.isoformat(timespec="minutes"),
    }
    events = [*dummy_events(home), entry][-DUMMY_KEEP:]
    path = Path(home) / DUMMY_CALENDAR
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".dummy-calendar.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"events": events}, fh, ensure_ascii=False, indent=1)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
    return entry


def preview(text: str, written: datetime) -> dict[str, Any]:
    """For a waiting card: the title and when, or why it cannot be added."""
    try:
        ev = parse_event(text, written)
    except EventError as e:
        return {"kind": "event", "text": PREFIX_RE.sub("", text), "problem": str(e)}
    return {
        "kind": "event",
        "text": ev.title,
        "when": ev.when(),
        "start": ev.start.isoformat(timespec="minutes"),
        "minutes": ev.minutes,
    }

