"""1:1 pages.

For each person the owner meets often, one view to open before a 1:1:

- **They owe you**: their open to-dos (as Waiting on others lists them).
- **You owe them**: your open to-dos that name them, or that came out of a
  meeting they were in.
- **Last time**: the last meetings you both were in, with each summary, and
  the open questions those meetings left.
- **Next agenda**: your own points from the ``## Next 1:1`` section of their
  page first, then what is overdue both ways, the open questions and what is
  due within a week.

"Met often" is at least ``MIN_MEETINGS`` meetings together in the last
``DAYS`` days; ``one_on_one: true`` on a person page adds someone, ``false``
leaves them out. Nothing is written to the vault and no model is called.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from typing import Any

from fathom.core.actions import ActionItem, scan_actions, sort_key
from fathom.core.prep import _as_list, _stem_of, _summary, people_index
from fathom.core.text import fold, link_name, split_page, wikilinks
from fathom.core.vault import Vault
from fathom.core.waiting_on import is_mine, my_keys

DAYS = 60
MIN_MEETINGS = 2
LAST_MEETINGS = 3
SOON_DAYS = 7
NEXT = "Next 1:1"
_BULLET_RE = re.compile(r"^[-*]\s+(?!\[[ xX]\])(.+?)\s*$")
_H2_RE = re.compile(r"^## (.+?)\s*$", re.MULTILINE)
_NONE = {"none", "none.", "(none)", "-", "n/a"}


def _section(body: str, heading: str) -> str:
    ms = list(_H2_RE.finditer(body))
    for i, m in enumerate(ms):
        if m.group(1).strip().lower() == heading.lower():
            end = ms[i + 1].start() if i + 1 < len(ms) else len(body)
            return body[m.end() : end]
    return ""


def _bullets(text: str) -> list[str]:
    out = []
    for line in text.splitlines():
        m = _BULLET_RE.match(line)
        if m and m[1].strip().lower() not in _NONE:
            out.append(m[1].strip())
    return out


@dataclass
class Meeting:
    stem: str
    title: str
    date: str
    summary: str
    attendees: set[str] = field(default_factory=set)  # person stems
    questions: list[str] = field(default_factory=list)


_ISO_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _meetings(vault: Vault, index: dict[str, str]) -> list[Meeting]:
    folder = vault.root / "wiki" / "meetings"
    out = []
    for p in sorted(folder.glob("*.md")) if folder.is_dir() else []:
        try:
            fm, body = split_page(p.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        if fm.get("type") not in (None, "meeting"):
            continue
        day = str(fm.get("date") or "")[:10]
        if not _ISO_DAY.match(day):
            day = p.stem[:10] if _ISO_DAY.match(p.stem[:10]) else ""
        if not day:
            continue
        people = {s for a in _as_list(fm.get("attendees")) if (s := _stem_of(index, a))}
        out.append(
            Meeting(
                stem=p.stem,
                title=str(fm.get("title") or p.stem),
                date=day,
                summary=_summary(body),
                attendees=people,
                questions=_bullets(_section(body, "Open questions")),
            )
        )
    return sorted(out, key=lambda m: (m.date, m.stem), reverse=True)


def _person_pages(vault: Vault) -> dict[str, tuple[dict, str]]:
    folder = vault.root / "wiki" / "people"
    out = {}
    for p in sorted(folder.glob("*.md")) if folder.is_dir() else []:
        try:
            out[p.stem] = split_page(p.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
    return out


def frequent(vault: Vault, me: list[str], today: date | None = None) -> list[dict]:
    """The people met often (or marked ``one_on_one: true``), most met first:
    ``{"stem", "title", "meetings", "last"}``."""
    today = today or date.today()
    index = people_index(vault)
    mine = my_keys(vault, me)
    since = (today - timedelta(days=DAYS)).isoformat()
    counts: dict[str, list[str]] = {}
    for m in _meetings(vault, index):
        if not (since <= m.date <= today.isoformat()):
            continue
        for stem in m.attendees - mine:
            counts.setdefault(stem, []).append(m.date)
    out = []
    for stem, (fm, _) in _person_pages(vault).items():
        flag = fm.get("one_on_one")
        dates = counts.get(stem, [])
        if stem in mine or flag is False or str(flag).lower() == "false":
            continue
        if len(dates) >= MIN_MEETINGS or flag is True or str(flag).lower() == "true":
            out.append(
                {
                    "stem": stem,
                    "title": str(fm.get("title") or stem),
                    "meetings": len(dates),
                    "last": max(dates) if dates else None,
                }
            )
    return sorted(out, key=lambda p: (-p["meetings"], fold(p["title"])))


@dataclass
class Item:
    id: str
    text: str
    due: str | None
    overdue: bool
    path: str


@dataclass
class OneOnOne:
    stem: str
    title: str
    path: str
    knows_me: bool  # False when config.yaml has no ``me:`` (no "you owe")
    theirs: list[Item] = field(default_factory=list)
    mine: list[Item] = field(default_factory=list)
    meetings: list[dict] = field(default_factory=list)
    questions: list[dict] = field(default_factory=list)
    agenda: list[str] = field(default_factory=list)
    own_points: list[str] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return asdict(self)


def _item(it: ActionItem, today: date) -> Item:
    return Item(
        it.id,
        it.text,
        it.due.isoformat() if it.due else None,
        it.due is not None and it.due < today,
        it.path,
    )


def _plain(text: str) -> str:
    return re.sub(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|([^\]]+))?\]\]", lambda m: m[2] or m[1], text)


def build(
    vault: Vault, person: str, me: list[str], today: date | None = None
) -> OneOnOne:
    """The 1:1 view of ``person`` (a page stem, title or alias)."""
    today = today or date.today()
    index = people_index(vault)
    stem = index.get(link_name(person)) or index.get(fold(person).strip())
    pages = _person_pages(vault)
    if stem is None or stem not in pages:
        raise ValueError(f"no person page for {person!r}")
    fm, body = pages[stem]
    mine_keys = my_keys(vault, me)
    view = OneOnOne(
        stem=stem,
        title=str(fm.get("title") or stem),
        path=f"wiki/people/{stem}.md",
        knows_me=bool(mine_keys),
        own_points=[_plain(b) for b in _bullets(_section(body, NEXT))],
    )
    upto = today.isoformat()
    together = [m for m in _meetings(vault, index) if stem in m.attendees and m.date <= upto]
    shared_pages = {f"wiki/meetings/{m.stem}.md" for m in together}
    soon = today + timedelta(days=SOON_DAYS)
    for it in sorted(scan_actions(vault), key=sort_key):
        if it.done or it.snoozed(today) or not it.owner:
            continue
        owner = index.get(link_name(it.owner))
        if owner == stem:
            view.theirs.append(_item(it, today))
        elif mine_keys and is_mine(it.owner, mine_keys, index):
            named = {index.get(link_name(t)) for t in wikilinks(it.text)}
            if stem in named or it.path in shared_pages:
                view.mine.append(_item(it, today))
    for m in together[:LAST_MEETINGS]:
        view.meetings.append(
            {"stem": m.stem, "title": m.title, "date": m.date, "summary": _plain(m.summary)}
        )
    if together:
        last = together[0]
        view.questions = [
            {"text": _plain(q), "meeting": last.stem, "date": last.date}
            for q in last.questions
        ]
    first = view.title.split()[0] if view.title.split() else view.title
    agenda = list(view.own_points)
    agenda += [f"{first} owes: {_plain(i.text)} (overdue since {i.due})" for i in view.theirs if i.overdue]
    agenda += [f"You owe: {_plain(i.text)} (overdue since {i.due})" for i in view.mine if i.overdue]
    agenda += [f"Open from {q['date']}: {q['text']}" for q in view.questions]
    agenda += [
        f"Due soon: {_plain(i.text)} ({i.due})"
        for i in [*view.theirs, *view.mine]
        if i.due and not i.overdue and i.due <= soon.isoformat()
    ]
    view.agenda = agenda
    return view


def markdown(view: OneOnOne) -> str:
    """The view as Markdown, to paste into a meeting page or a chat."""
    lines = [f"## 1:1 with {view.title}", "", "### Agenda", ""]
    lines += [f"- {a}" for a in view.agenda] or ["- (nothing yet)"]
    lines += ["", f"### {view.title.split()[0]} owes you", ""]
    lines += [f"- [ ] {_plain(i.text)}" + (f" (due {i.due})" if i.due else "") for i in view.theirs] or ["- (nothing)"]
    if view.knows_me:
        lines += ["", "### You owe", ""]
        lines += [f"- [ ] {_plain(i.text)}" + (f" (due {i.due})" if i.due else "") for i in view.mine] or ["- (nothing)"]
    if view.meetings:
        lines += ["", "### Last time", ""]
        lines += [f"- {m['date']} [[{m['stem']}]]: {m['summary']}".rstrip(": ") for m in view.meetings]
    return "\n".join(lines) + "\n"
