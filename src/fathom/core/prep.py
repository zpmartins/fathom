"""Meeting prep: what to know before a calendar event, and a notice before it.

``build_prep`` gathers, from the vault and without a model call, what helps
before one of today's events (``core/agenda.py``): who is coming (their role
and organisation), the open to-dos each of them owns, the last meetings held
with any of them (and what was said), and the goals those meetings and
to-dos belong to. When the event's title names a community (a community of
practice, guild or recurring forum, F-023), its purpose, cadence, last
meeting and open to-dos come first. The Today screen shows it under each
event; ``fathom prep`` prints it.

``fathom serve`` checks every minute (``prep:`` in ``config.yaml``) and
sends one notice through ``notify:`` for each event that starts within
``minutes_before``. The notice says only that a meeting is about to start,
and when, unless ``details: true`` adds its title and attendees: a notice
goes to a third party (ntfy, Slack, ...) and shows on a lock screen.
"""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from fathom.core.actions import scan_actions, sort_key
from fathom.core.agenda import Event, load_agenda
from fathom.core.contacts import load_contacts
from fathom.core.text import fold, link_name, split_page
from fathom.core.vault import Vault

JOB_ID = "fathom:prep"
NOTICE_NAME = "fathom:prep"
STATE_FILE = "prep-state.json"
CHECK_EVERY = "* * * * *"  # every minute: reads one small JSON file, no model call
MAX_MEETINGS = 3
MAX_TODOS = 12
_SUMMARY_CHARS = 400
log = logging.getLogger("fathom.prep")


@dataclass
class PrepPerson:
    name: str
    page: str | None = None  # wiki path of the person page, if there is one
    role: str = ""
    org: str = ""


@dataclass
class PrepTodo:
    id: str
    text: str
    owner: str
    due: str | None
    overdue: bool
    path: str


@dataclass
class PrepMeeting:
    title: str
    date: str
    page: str
    summary: str
    shared: list[str] = field(default_factory=list)  # attendees in common


@dataclass
class PrepGoal:
    stem: str
    title: str
    page: str
    status: str = ""
    reason: str = ""


@dataclass
class PrepCommunity:
    stem: str
    title: str
    page: str
    purpose: str = ""
    cadence: str = ""
    last_met: str | None = None
    last_meeting: str | None = None  # wiki path of its latest meeting page
    open_todos: list[PrepTodo] = field(default_factory=list)


@dataclass
class Prep:
    event: Event
    people: list[PrepPerson]
    todos: list[PrepTodo]
    meetings: list[PrepMeeting]
    goals: list[PrepGoal]
    community: PrepCommunity | None = None

    def to_json(self) -> dict[str, Any]:
        from dataclasses import asdict

        return asdict(self)


def people_index(vault: Vault) -> dict[str, str]:
    """Folded name, alias, email or page name -> person page stem."""
    index: dict[str, str] = {}
    for c in load_contacts(vault):
        for key in (*c.names, *c.emails, c.stem):
            index.setdefault(fold(key).strip(), c.stem)
    return index


def _stem_of(index: dict[str, str], name: Any) -> str | None:
    return index.get(link_name(name)) if name else None


def _org_name(orgs: dict[str, str], value: str) -> str:
    """An org page's title for ``[[org-stem]]``, else the plain text."""
    if not value:
        return ""
    target = link_name(value)
    for stem, title in orgs.items():
        if fold(stem) == target or fold(title) == target:
            return title
    return value.replace("[[", "").replace("]]", "").strip()


def _as_list(value: Any) -> list[Any]:
    if value is None or value == "":
        return []
    return list(value) if isinstance(value, (list, tuple)) else [value]


def _clip(text: str, n: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def _summary(body: str) -> str:
    """The first paragraph under ``## Summary``, else the first paragraph."""
    m = re.search(
        r"^##\s+Summary\s*\n+(.*?)(?:\n\s*\n|\n#|\Z)", body, re.MULTILINE | re.DOTALL
    )
    if m:
        return _clip(m.group(1), _SUMMARY_CHARS)
    for para in re.split(r"\n\s*\n", body):
        para = para.strip()
        if para and not para.startswith("#"):
            return _clip(para, _SUMMARY_CHARS)
    return ""


def _past_meetings(
    vault: Vault, index: dict[str, str], stems: set[str], before: date
) -> list[tuple[PrepMeeting, list[str]]]:
    """Meeting pages before ``before`` shared with any of ``stems``, newest
    first, each with the goal links it names."""
    folder = vault.root / "wiki" / "meetings"
    found: list[tuple[str, PrepMeeting, list[str]]] = []
    if not folder.is_dir():
        return []
    for p in folder.glob("*.md"):
        fm, body = split_page(p.read_text(encoding="utf-8", errors="replace"))
        if fm.get("type") not in (None, "meeting"):
            continue
        day = str(fm.get("date") or p.stem[:10])
        if day >= before.isoformat():
            continue
        names = {s for a in _as_list(fm.get("attendees")) if (s := _stem_of(index, a))}
        shared = sorted(names & stems)
        if not shared:
            continue
        meeting = PrepMeeting(
            title=str(fm.get("title") or p.stem),
            date=day,
            page=p.relative_to(vault.root).as_posix(),
            summary=_summary(body),
            shared=shared,
        )
        found.append((day, meeting, [str(x) for x in _as_list(fm.get("initiatives"))]))
    found.sort(key=lambda t: (t[0], t[1].page), reverse=True)
    return [(m, goals) for _, m, goals in found[:MAX_MEETINGS]]


def _goal(vault: Vault, link: str) -> PrepGoal | None:
    stem = link_name(link)
    folder = vault.root / "wiki" / "initiatives"
    if not folder.is_dir():
        return None
    for p in folder.glob("*.md"):
        fm, _ = split_page(p.read_text(encoding="utf-8", errors="replace"))
        title = str(fm.get("title") or p.stem)
        if fold(p.stem) == stem or fold(title) == stem:
            return PrepGoal(
                stem=p.stem,
                title=title,
                page=p.relative_to(vault.root).as_posix(),
                status=str(fm.get("status") or ""),
                reason=_clip(str(fm.get("status_reason") or ""), 200),
            )
    return None


_WORDS_RE = re.compile(r"\w+")


def _words(text: str) -> list[str]:
    return _WORDS_RE.findall(fold(text))


def _community(vault: Vault, title: str, today: date) -> PrepCommunity | None:
    """The community whose title, page name or alias the event title holds
    (whole words; the longest name wins)."""
    from fathom.core.status_pages import load_portfolio

    have = _words(title)
    if not have:
        return None
    pf = load_portfolio(vault, today)
    best: tuple[int, Any] | None = None
    for info in pf.communities:
        if info.phase == "closed":
            continue
        names = [info.title, info.stem.replace("-", " ")]
        names += [str(a) for a in _as_list(info.fm.get("aliases"))]
        for name in names:
            want = _words(name)
            n = len(want)
            if not n or n > len(have):
                continue
            if (best is None or n > best[0]) and any(
                have[i : i + n] == want for i in range(len(have) - n + 1)
            ):
                best = (n, info)
    if best is None:
        return None
    info = best[1]
    met = sorted((w or "", stem) for w, stem in pf.meetings.get(fold(info.stem), []))
    todos = [
        PrepTodo(
            id=i.id,
            text=i.text,
            owner=i.owner or "",
            due=i.due.isoformat() if i.due else None,
            overdue=i.due is not None and i.due < today,
            path=i.path,
        )
        for i in sorted(pf.community_tasks(info.stem), key=sort_key)
        if not i.done
    ][:MAX_TODOS]
    return PrepCommunity(
        stem=info.stem,
        title=info.title,
        page=info.path,
        purpose=_clip(info.goal or "", 300),
        cadence=str(info.fm.get("cadence") or ""),
        last_met=pf.last_met(info.stem),
        last_meeting=f"wiki/meetings/{met[-1][1]}.md" if met else None,
        open_todos=todos,
    )


def build_prep(vault: Vault, event: Event, today: date | None = None) -> Prep:
    today = today or date.today()
    index = people_index(vault)
    contacts = {c.stem: c for c in load_contacts(vault)}
    orgs = {c.stem: c.names[0] for c in load_contacts(vault, "org")}
    people: list[PrepPerson] = []
    stems: set[str] = set()
    for name in event.attendees:
        stem = _stem_of(index, name)
        c = contacts.get(stem) if stem else None
        if stem:
            stems.add(stem)
        people.append(
            PrepPerson(
                name=name,
                page=f"wiki/people/{stem}.md" if stem else None,
                role=c.role if c else "",
                org=_org_name(orgs, c.org) if c else "",
            )
        )

    goal_links: list[str] = []
    todos: list[PrepTodo] = []
    for item in sorted(scan_actions(vault), key=sort_key):
        if item.done or not item.owner:
            continue
        if _stem_of(index, item.owner) not in stems:
            continue
        if len(todos) < MAX_TODOS:
            todos.append(
                PrepTodo(
                    id=item.id,
                    text=item.text,
                    owner=item.owner,
                    due=item.due.isoformat() if item.due else None,
                    overdue=item.due is not None and item.due < today,
                    path=item.path,
                )
            )
            goal_links.extend(item.initiatives)

    meetings: list[PrepMeeting] = []
    for meeting, links in _past_meetings(vault, index, stems, today) if stems else []:
        meetings.append(meeting)
        goal_links.extend(links)

    goals: list[PrepGoal] = []
    seen: set[str] = set()
    for link in goal_links:
        if link_name(link) in seen:
            continue
        seen.add(link_name(link))
        if (g := _goal(vault, link)) and g.stem not in {x.stem for x in goals}:
            goals.append(g)
    return Prep(
        event=event,
        people=people,
        todos=todos,
        meetings=meetings,
        goals=goals,
        community=_community(vault, event.title or "", today),
    )


def render(prep: Prep) -> str:
    """Plain-text prep, for the terminal."""
    e = prep.event
    when = f"{e.start}–{e.end}" if e.start and e.end else (e.start or "all day")
    lines = [f"{e.title} ({when})"]
    if e.location:
        lines.append(f"Where: {e.location}")
    if e.join_url:
        lines.append(f"Join: {e.join_url}")
    c = prep.community
    if c is not None:
        lines.append("")
        lines.append(f"Community: {c.title}")
        if c.purpose:
            lines.append(f"  {c.purpose}")
        if c.cadence:
            lines.append(f"  Meets: {c.cadence}")
        lines.append(f"  Last met: {c.last_met or 'no meeting notes yet'}")
        for t in c.open_todos:
            due = f" due {t.due}" + (" (overdue)" if t.overdue else "") if t.due else ""
            who = f" [{t.owner}]" if t.owner else ""
            lines.append(f"  - {t.text}{who}{due}")
    lines.append("")
    lines.append("Who")
    for p in prep.people or []:
        extra = ", ".join(x for x in (p.role, p.org) if x)
        lines.append(f"  {p.name}" + (f" ({extra})" if extra else ""))
    if not prep.people:
        lines.append("  (no attendees listed)")
    lines.append("")
    lines.append("Their open to-dos")
    for t in prep.todos:
        due = f" due {t.due}" + (" (overdue)" if t.overdue else "") if t.due else ""
        lines.append(f"  - {t.text} [{t.owner}]{due}")
    if not prep.todos:
        lines.append("  (none)")
    lines.append("")
    lines.append("Last met")
    for m in prep.meetings:
        lines.append(f"  {m.date} {m.title} ({m.page})")
        if m.summary:
            lines.append(f"    {m.summary}")
    if not prep.meetings:
        lines.append("  (no earlier meeting notes with them)")
    if prep.goals:
        lines.append("")
        lines.append("Goals involved")
        for g in prep.goals:
            status = f" [{g.status}]" if g.status else ""
            reason = f": {g.reason}" if g.reason else ""
            lines.append(f"  {g.title}{status}{reason}")
    return "\n".join(lines)


# --- notices -----------------------------------------------------------------


def _starts(day: date, event: Event) -> datetime | None:
    if not event.start:
        return None
    try:
        hh, mm = (int(x) for x in event.start.split(":"))
        return datetime(day.year, day.month, day.day, hh, mm)
    except ValueError:
        return None


def due_events(
    home: Path, now: datetime, minutes_before: int
) -> list[tuple[Event, int]]:
    """Today's timed events that start within ``minutes_before`` minutes of
    ``now`` (and have not started yet), with the minutes left."""
    agenda = load_agenda(home, now.date())
    if agenda is None:
        return []
    out = []
    for ev in agenda.events:
        start = _starts(now.date(), ev)
        if start is None:
            continue
        left = start - now
        if timedelta(0) <= left <= timedelta(minutes=minutes_before):
            out.append((ev, int(left.total_seconds() // 60)))
    return out


def notice_text(event: Event, minutes: int, details: bool) -> str:
    soon = "now" if minutes <= 0 else f"in {minutes} min"
    if not details:
        return (
            f"a meeting starts {soon} ({event.start}). Its prep is on the Today page."
        )
    who = ", ".join(event.attendees[:3])
    if len(event.attendees) > 3:
        who += f" +{len(event.attendees) - 3}"
    with_who = f" with {who}" if who else ""
    return f"{_clip(event.title, 80)} starts {soon} ({event.start}){with_who}."


def _load_state(home: Path) -> dict[str, list[str]]:
    try:
        data = json.loads((home / STATE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: [str(x) for x in v] for k, v in data.items() if isinstance(v, list)}


def _save_state(home: Path, state: dict[str, list[str]]) -> None:
    fd, tmp = tempfile.mkstemp(dir=home, prefix=".prep-state-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(state, f, sort_keys=True)
        os.replace(tmp, home / STATE_FILE)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def check_and_notify(home: Path, now: datetime | None = None) -> list[str]:
    """Send one notice for each event about to start; return the ids sent.

    An event is announced once (kept in ``<home>/prep-state.json``, today's
    ids only); one whose notice could not be delivered is tried again on the
    next check while it has not started. Never raises."""
    from fathom.core import notify
    from fathom.core.config import load_config

    home = Path(home)
    sent: list[str] = []
    try:
        now = now or datetime.now()
        cfg = load_config(home).prep
        if not cfg.enabled:
            return sent
        day = now.date().isoformat()
        state = _load_state(home)
        done = set(state.get(day, []))
        for ev, minutes in due_events(home, now, cfg.minutes_before):
            if ev.id in done:
                continue
            result = notify.send(
                home,
                NOTICE_NAME,
                "prep",
                force=True,
                text=notice_text(ev, minutes, cfg.details),
            )
            if result.ok:
                done.add(ev.id)
                sent.append(ev.id)
        if sent or set(state) - {day}:
            _save_state(home, {day: sorted(done)})
    except Exception:
        log.warning("meeting prep check failed", exc_info=True)
    return sent


def scheduled_check(home: Path) -> None:
    check_and_notify(home)


def wanted_schedule(cfg: Any) -> str | None:
    """The check's crontab, or None when prep notices are off or there is
    nowhere to send them."""
    if not cfg.prep.enabled or not (cfg.notify.url or cfg.notify.url_env):
        return None
    return CHECK_EVERY
