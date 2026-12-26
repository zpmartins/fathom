"""Status pages: initiatives, platforms and communities on one engine, plus
people involvement.

Communities (F-023) are the recurring gatherings on a subject: communities of
practice, guilds, cross-team forums. They have members, a cadence, open
actions and meetings, but no status.

Each kind is a ``PageKind`` declaration. Cross-kind facts (scope rows, the
initiatives touching a platform, a person's involvement) come from one
``Portfolio`` built per refresh. Generated blocks are written with
``replace_block``; text outside them stays byte-identical.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Literal

from fathom.core import decisions as decision_log
from fathom.core.actions import ActionItem, format_item, scan_actions, sort_key
from fathom.core.blocks import block_error, has_block, replace_block
from fathom.core.text import fold, link_name, split_page, wikilinks
from fathom.core.vault import Vault

STATUSES = ("green", "amber", "red")
TRENDS = ("up", "flat", "down")
PHASES = ("planned", "active", "closed")
STATES = ("not-started", "in-progress", "closed")
_STATUS_ORDER = {"red": 0, "amber": 1, "green": 2}
_STATE_ORDER = {"in-progress": 0, "not-started": 1, "closed": 2}
_H2_RE = re.compile(r"^##[ \t]+(.+?)[ \t]*$", re.MULTILINE)
_BULLET_RE = re.compile(r"^[ \t]*[-*][ \t]+(.+?)[ \t]*$")
_LINK_RE = re.compile(r"\[\[([^\]|#]+)")
PEOPLE_FOLDER = "people"
INVOLVEMENT = ("involvement", "## Involved in")
# Files received about a page (F-020): written only where there are some, or
# where the block already is, so pages with no files stay as they are.
FILES = ("files", "## Files")
SOURCES_FOLDER = "sources"
_NAME_UNSAFE_RE = re.compile(r"[<>\[\]|]")


# -- small helpers ------------------------------------------------------------


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _str(value) -> str | None:
    if value is None or isinstance(value, dict | list):
        return None
    s = value.isoformat() if isinstance(value, date) else str(value).strip()
    return s or None


def _values(value) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _target(value) -> str | None:
    """Unfolded target of ``[[x]]`` (or the plain string), else None."""
    s = _str(value)
    if s is None:
        return None
    m = _LINK_RE.search(s)
    return (m.group(1) if m else s).strip() or None


def _strings(value) -> list[str]:
    return [s for s in (_str(v) for v in _values(value)) if s]


def _link_values(value) -> list[str]:
    """String entries of a link-list field; mappings and numbers are skipped."""
    return [v for v in _values(value) if isinstance(v, str) and v.strip()]


def _sections(body: str) -> dict[str, str]:
    """H2 heading -> the text under it (up to the next H2)."""
    ms = list(_H2_RE.finditer(body))
    out: dict[str, str] = {}
    for i, m in enumerate(ms):
        end = ms[i + 1].start() if i + 1 < len(ms) else len(body)
        out.setdefault(m.group(1).strip(), body[m.end() : end])
    return out


def _top_risk(section: str | None) -> str | None:
    for line in (section or "").splitlines():
        m = _BULLET_RE.match(line)
        if m:
            return m.group(1)
    return None


def _as_date(value) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError:
        return None


def _next_milestone(milestones, today: date) -> str | None:
    best: tuple[date, str] | None = None
    for m in milestones if isinstance(milestones, list) else []:
        if not isinstance(m, dict):
            continue
        d = _as_date(m.get("date"))
        if d is None or d < today:
            continue
        if best is None or d < best[0]:
            best = (d, str(m.get("name") or "").strip())
    return f"{best[1]} ({best[0].isoformat()})" if best else None


def _cell(value: str | None) -> str:
    if not value:
        return ""
    return " ".join(value.replace("|", "\\|").split())


def _state_text(state: str) -> str:
    return state.replace("-", " ")


def _sub_lists(parts: list[tuple[str, list[str]]]) -> str:
    """``**Label:**`` sub-lists, each omitted when empty; ``None.`` when all are."""
    chunks = [f"**{label}:**\n\n" + "\n".join(lines) for label, lines in parts if lines]
    return "\n\n".join(chunks) or "None."


# -- data ---------------------------------------------------------------------


@dataclass
class PageInfo:
    kind: str
    stem: str
    title: str
    path: str
    status: str | None
    status_reason: str | None
    status_date: str | None
    trend: str | None
    goal: str | None
    top_risk: str | None
    next_milestone: str | None
    phase: str | None
    fm: dict = field(default_factory=dict, repr=False)


@dataclass
class Person:
    stem: str
    title: str
    path: str


@dataclass
class ScopeRow:
    platform: str
    listed: bool
    state: Literal["not-started", "in-progress", "closed"]
    explicit: bool
    done: int
    total: int
    topics: list[str]
    contacts: list[str]
    tasks: list[ActionItem]
    title: str = ""


@dataclass
class _Entry:
    target: str | None
    contacts: list[str]
    topics: list[str]
    state: str | None


def _entries(fm: dict) -> list[_Entry]:
    out = []
    for e in _values(fm.get("platforms")):
        if isinstance(e, dict):
            state = _str(e.get("state"))
            out.append(
                _Entry(
                    _target(e.get("platform")),
                    [t for t in (_target(c) for c in _values(e.get("contacts"))) if t],
                    _strings(e.get("topics")),
                    state.lower() if state else None,
                )
            )
        else:
            out.append(_Entry(_target(e), [], [], None))
    return out


def _team(fm: dict, field_name: str = "team") -> list[tuple[str | None, str | None]]:
    out = []
    for e in _values(fm.get(field_name)):
        if isinstance(e, dict):
            out.append((_target(e.get("person")), _str(e.get("role"))))
        else:
            out.append((_target(e), None))
    return out


def _members(fm: dict) -> list[tuple[str | None, str | None]]:
    """A community's people: its ``host`` (role "host") first, then its
    ``members``; each person once. A host also listed under ``members`` with a
    role keeps both ("host, Sponsor")."""
    out: list[tuple[str | None, str | None]] = []
    seen: set[str] = set()
    for host in _values(fm.get("host")):
        who = _target(host)
        if who and fold(who) not in seen:
            seen.add(fold(who))
            out.append((who, "host"))
    for who, role in _team(fm, "members"):
        if who is None:
            out.append((None, role))
        elif fold(who) not in seen:
            seen.add(fold(who))
            out.append((who, role))
        elif role:  # listed again with a role: add it to the first one
            out = [
                (w, f"{r}, {role}" if r else role)
                if w and fold(w) == fold(who)
                else (w, r)
                for w, r in out
            ]
    return out


def _hosts(fm: dict) -> set[str]:
    """The folded names of a community's hosts."""
    return {fold(w) for w in (_target(h) for h in _values(fm.get("host"))) if w}


@dataclass
class Portfolio:
    initiatives: list[PageInfo]
    platforms: list[PageInfo]
    items: list[ActionItem]
    meetings: dict[str, list[tuple[str | None, str]]]
    people: list[Person] = field(default_factory=list)
    communities: list[PageInfo] = field(default_factory=list)
    # attached files by the folded stem of each initiative or platform they
    # name: (received date, source page stem, filename)
    files: dict[str, list[tuple[str, str, str]]] = field(default_factory=dict)
    # decisions by the folded stem of each page they concern, newest first,
    # and every decision (the log page's list)
    decisions: dict[str, list[decision_log.Decision]] = field(default_factory=dict)
    all_decisions: list[decision_log.Decision] = field(default_factory=list)
    _scope: dict[str, list[ScopeRow]] = field(default_factory=dict, repr=False)

    # lookups
    def _by(self, pages: list, name: str):
        key = fold(name.strip())
        for p in pages:
            if fold(p.stem) == key:
                return p
        for p in pages:
            if fold(p.title) == key:
                return p
        return None

    def initiative(self, name: str) -> PageInfo | None:
        return self._by(self.initiatives, name)

    def platform(self, name: str) -> PageInfo | None:
        return self._by(self.platforms, name)

    def community(self, name: str) -> PageInfo | None:
        return self._by(self.communities, name)

    def pages(self, kind: PageKind) -> list[PageInfo]:
        """The pages of one kind."""
        return {
            "initiative": self.initiatives,
            "platform": self.platforms,
            "community": self.communities,
        }[kind.name]

    def person(self, name: str) -> Person | None:
        return self._by(self.people, name)

    def person_link(self, name: str) -> str:
        """The people page stem for ``name`` (stem or title match), else ``name``."""
        page = self.person(name)
        return page.stem if page else name

    def _tag_page(self, slug: str, pages: list[PageInfo]) -> PageInfo | None:
        return next((p for p in pages if fold(p.stem) == fold(slug)), None)

    def tag_ref(self, slug: str, tag: str) -> tuple[str, str]:
        """``(link stem, title)`` for a tag slug: the page's when one exists.

        ``tag`` is a ``PageKind.tag`` (``#<tag>/<slug>``).
        """
        pages = {
            INITIATIVE.tag: self.initiatives,
            COMMUNITY.tag: self.communities,
        }.get(tag, self.platforms)
        page = self._tag_page(slug, pages)
        return (page.stem, page.title) if page else (slug, slug)

    # initiatives
    def initiative_tasks(self, initiative_stem: str) -> list[ActionItem]:
        key = fold(initiative_stem)
        return [i for i in self.items if key in {fold(t) for t in i.initiatives}]

    def scope(self, initiative_stem: str) -> list[ScopeRow]:
        key = fold(initiative_stem)
        if key in self._scope:
            return self._scope[key]
        init = self.initiative(initiative_stem)
        rows: dict[str, ScopeRow] = {}
        for e in _entries(init.fm) if init else []:
            if not e.target:
                continue
            page = self.platform(e.target)
            stem = page.stem if page else e.target
            if fold(stem) in rows:
                continue
            explicit = e.state in STATES
            rows[fold(stem)] = ScopeRow(
                platform=stem,
                listed=True,
                state=e.state if explicit else "not-started",  # type: ignore[arg-type]
                explicit=explicit,
                done=0,
                total=0,
                topics=e.topics,
                contacts=e.contacts,
                tasks=[],
                title=page.title if page else stem,
            )
        for it in self.initiative_tasks(initiative_stem):
            for slug in it.platforms:
                k = fold(slug)
                if k not in rows:
                    page = self._tag_page(slug, self.platforms)
                    rows[k] = ScopeRow(
                        platform=page.stem if page else slug,
                        listed=False,
                        state="not-started",
                        explicit=False,
                        done=0,
                        total=0,
                        topics=[],
                        contacts=[],
                        tasks=[],
                        title=page.title if page else slug,
                    )
                if not any(t is it for t in rows[k].tasks):
                    rows[k].tasks.append(it)
        for r in rows.values():
            r.tasks.sort(key=lambda i: (not i.done, sort_key(i)))
            r.total = len(r.tasks)
            r.done = sum(1 for t in r.tasks if t.done)
            if not r.explicit:
                if r.done == 0:
                    r.state = "not-started"
                elif r.done < r.total:
                    r.state = "in-progress"
                else:
                    r.state = "closed"
        out = sorted(
            rows.values(),
            key=lambda r: (_STATE_ORDER[r.state], fold(r.title), fold(r.platform)),
        )
        self._scope[key] = out
        return out

    def unscoped_tasks(self, initiative_stem: str) -> list[ActionItem]:
        tasks = [i for i in self.initiative_tasks(initiative_stem) if not i.platforms]
        return sorted(tasks, key=lambda i: (not i.done, sort_key(i)))

    # platforms
    def initiatives_for(self, platform_stem: str) -> list[tuple[PageInfo, ScopeRow]]:
        key = fold(platform_stem)
        out = []
        for init in self.initiatives:
            for row in self.scope(init.stem):
                if fold(row.platform) == key:
                    out.append((init, row))
        return sorted(out, key=lambda x: (fold(x[0].title), x[0].stem))

    def platform_tasks(self, platform_stem: str) -> list[ActionItem]:
        key = fold(platform_stem)
        return [i for i in self.items if key in {fold(t) for t in i.platforms}]

    def connected_from(self, platform_stem: str) -> list[PageInfo]:
        key = fold(platform_stem)
        out = []
        for p in self.platforms:
            for t in _link_values(p.fm.get("connects_to")):
                target = self.platform(_target(t) or "")
                if target and fold(target.stem) == key and p.stem != target.stem:
                    out.append(p)
                    break
        return sorted(out, key=lambda p: (fold(p.title), p.stem))

    # communities
    def community_tasks(self, community_stem: str) -> list[ActionItem]:
        key = fold(community_stem)
        return [i for i in self.items if key in {fold(t) for t in i.communities}]

    def last_met(self, community_stem: str) -> str | None:
        """The date of the community's latest dated meeting, if any."""
        dated = [w for w, _ in self.meetings.get(fold(community_stem), []) if w]
        return max(dated) if dated else None

    # people
    def _person_keys(self, person: str) -> set[str]:
        keys = {link_name(person)}
        page = self.person(_target(person) or person)
        if page:
            keys |= {fold(page.stem), fold(page.title)}
        return keys

    def involvement(self, person: str) -> dict:
        """``platforms``: [(platform, role)], ``initiatives``: [(initiative, row)]
        (non-closed initiatives where the person is a contact), ``communities``:
        [(community, role)] (non-closed ones the person hosts or belongs to),
        ``open_tasks``: [(tag kind, link stem, title, count)] grouped by
        initiative tag, else platform tag, else community tag.
        """
        keys = self._person_keys(person)
        platforms = []
        for plat in sorted(self.platforms, key=lambda p: (fold(p.title), p.stem)):
            for who, role in _team(plat.fm):
                if who and fold(who) in keys:
                    platforms.append((plat, role))
                    break
        initiatives = []
        for init in sorted(self.initiatives, key=lambda p: (fold(p.title), p.stem)):
            if init.phase == "closed":
                continue
            for row in self.scope(init.stem):
                if any(fold(c) in keys for c in row.contacts):
                    initiatives.append((init, row))
        communities = []
        for com in sorted(self.communities, key=lambda p: (fold(p.title), p.stem)):
            if com.phase == "closed":
                continue
            for who, role in _members(com.fm):
                if who and fold(who) in keys:
                    communities.append((com, role))
                    break
        counts: dict[tuple[str, str], list] = {}
        for it in self.items:
            if it.done or not it.owner or fold(it.owner) not in keys:
                continue
            if it.initiatives:
                tag, slugs = INITIATIVE.tag, it.initiatives
            elif it.platforms:
                tag, slugs = PLATFORM.tag, it.platforms
            else:
                tag, slugs = COMMUNITY.tag, it.communities
            for slug in slugs:
                k = (tag, fold(slug))
                if k not in counts:
                    counts[k] = [tag, *self.tag_ref(slug, tag), 0]
                counts[k][3] += 1
        open_tasks = sorted(
            (tuple(c) for c in counts.values()), key=lambda c: (fold(c[2]), c[0], c[1])
        )
        return {
            "platforms": platforms,
            "initiatives": initiatives,
            "communities": communities,
            "open_tasks": open_tasks,
        }


# -- block renderers ----------------------------------------------------------


def _meetings_block(entries: list[tuple[str | None, str]]) -> str:
    entries = list(dict.fromkeys(entries))
    dated = sorted((e for e in entries if e[0]), reverse=True)
    undated = sorted(e for e in entries if not e[0])
    lines = [f"- [[{stem}]] ({when})" for when, stem in dated]
    lines += [f"- [[{stem}]]" for _, stem in undated]
    return "\n".join(lines) or "- (none)"


def _scope_block(info: PageInfo, pf: Portfolio) -> str:
    rows = pf.scope(info.stem)
    loose = pf.unscoped_tasks(info.stem)
    parts: list[str] = []
    if rows:
        table = [
            "| Platform | State | Tasks | Topics | Contacts |",
            "| --- | --- | --- | --- | --- |",
        ]
        for r in rows:
            state = _state_text(r.state) + (" (set)" if r.explicit else "")
            contacts = ", ".join(f"[[{pf.person_link(c)}]]" for c in r.contacts)
            table.append(
                f"| [[{_cell(r.platform)}]] | {state} | {r.done}/{r.total} | "
                f"{_cell(', '.join(r.topics))} | {_cell(contacts)} |"
            )
        parts.append("\n".join(table))
        for r in rows:
            lines = [format_item(t) for t in r.tasks] or ["- None."]
            parts.append(f"### [[{r.platform}]]\n\n" + "\n".join(lines))
    if loose:
        parts.append("### No platform\n\n" + "\n".join(format_item(t) for t in loose))
    return "\n\n".join(parts) or "None."


def _profile_block(info: PageInfo, pf: Portfolio) -> str:
    fm = info.fm
    team = [
        f"- [[{pf.person_link(who)}]] — {role}"
        if role
        else f"- [[{pf.person_link(who)}]]"
        for who, role in _team(fm)
        if who
    ]
    connects = []
    for t in _link_values(fm.get("connects_to")):
        name = _target(t)
        page = pf.platform(name or "")
        if page is not None and page.stem == info.stem:
            continue
        connects.append(f"- [[{page.stem if page else name}]]")
    return _sub_lists(
        [
            ("Team", team),
            (
                "Functional design",
                [f"- {v}" for v in _strings(fm.get("functional_design"))],
            ),
            ("Technologies", [f"- {v}" for v in _strings(fm.get("technologies"))]),
            ("Repositories", [f"- {v}" for v in _strings(fm.get("repositories"))]),
            ("Connects to", connects),
            (
                "Connected from",
                [f"- [[{p.stem}]]" for p in pf.connected_from(info.stem)],
            ),
        ]
    )


def _initiatives_block(info: PageInfo, pf: Portfolio) -> str:
    open_, closed = [], []
    for init, row in pf.initiatives_for(info.stem):
        line = (
            f"- [[{init.stem}]] — {init.status or 'no status'} — "
            f"{_state_text(row.state)} {row.done}/{row.total}"
        )
        (closed if init.phase == "closed" else open_).append(line)
    parts = []
    if open_:
        parts.append("\n".join(open_))
    if closed:
        parts.append("**Closed:**\n\n" + "\n".join(closed))
    return "\n\n".join(parts) or "None."


def _actions_block(info: PageInfo, pf: Portfolio) -> str:
    mine = sorted((i for i in pf.platform_tasks(info.stem) if not i.done), key=sort_key)
    groups: dict[str, tuple[str, str, list[ActionItem]]] = {}
    loose = []
    for it in mine:
        if not it.initiatives:
            loose.append(it)
        for slug in it.initiatives:
            stem, title = pf.tag_ref(slug, INITIATIVE.tag)
            groups.setdefault(fold(slug), (title, stem, []))[2].append(it)
    parts = [
        f"### [[{stem}]]\n\n" + "\n".join(format_item(i) for i in its)
        for _, stem, its in sorted(groups.values(), key=lambda g: (fold(g[0]), g[1]))
    ]
    if loose:
        parts.append("### No initiative\n\n" + "\n".join(format_item(i) for i in loose))
    return "\n\n".join(parts) or "- (none)"


def _members_block(info: PageInfo, pf: Portfolio) -> str:
    fm = info.fm
    people = [
        f"- [[{pf.person_link(who)}]] — {role}"
        if role
        else f"- [[{pf.person_link(who)}]]"
        for who, role in _members(fm)
        if who
    ]
    facts = []
    for label, key in (("Kind", "format"), ("Cadence", "cadence")):
        value = _str(fm.get(key))
        if value:
            facts.append(f"- {label}: {_cell(value)}")
    last = pf.last_met(info.stem)
    if last:
        facts.append(f"- Last met: {last}")
    return _sub_lists(
        [
            ("About", facts),
            ("Members", people),
            ("Topics", [f"- {v}" for v in _strings(fm.get("topics"))]),
            ("Channels", [f"- {v}" for v in _strings(fm.get("channels"))]),
        ]
    )


def _community_actions_block(info: PageInfo, pf: Portfolio) -> str:
    mine = sorted(
        (i for i in pf.community_tasks(info.stem) if not i.done), key=sort_key
    )
    return "\n".join(format_item(i) for i in mine) or "- (none)"


def _page_decisions(info: PageInfo, pf: Portfolio) -> str:
    return decision_log.page_block(pf.decisions.get(fold(info.stem), []))


def _page_meetings(info: PageInfo, pf: Portfolio) -> str:
    return _meetings_block(pf.meetings.get(fold(info.stem), []))


def _involvement_block(person: Person, pf: Portfolio) -> str | None:
    inv = pf.involvement(person.stem)
    if not (
        inv["platforms"]
        or inv["initiatives"]
        or inv["communities"]
        or inv["open_tasks"]
    ):
        return None
    return _sub_lists(
        [
            (
                "Platforms",
                [
                    f"- [[{p.stem}]] — {role}" if role else f"- [[{p.stem}]]"
                    for p, role in inv["platforms"]
                ],
            ),
            (
                "Initiatives",
                [
                    f"- [[{i.stem}]] (contact for [[{r.platform}]])"
                    for i, r in inv["initiatives"]
                ],
            ),
            (
                "Communities",
                [
                    f"- [[{c.stem}]] — {role}" if role else f"- [[{c.stem}]]"
                    for c, role in inv["communities"]
                ],
            ),
            ("Open tasks", [f"- [[{t[1]}]]: {t[3]}" for t in inv["open_tasks"]]),
        ]
    )


def _files_block(info: PageInfo, pf: Portfolio) -> str | None:
    entries = pf.files.get(fold(info.stem), [])
    if not entries:
        return None
    return "\n".join(
        f"- [[{stem}]]: {_NAME_UNSAFE_RE.sub('', name)}"
        + (f" (received {when})" if when else "")
        for when, stem, name in sorted(entries, reverse=True)
    )


_RENDER: dict[str, Callable[[PageInfo, Portfolio], str]] = {
    "scope": _scope_block,
    "profile": _profile_block,
    "initiatives": _initiatives_block,
    "actions": _actions_block,
    "meetings": _page_meetings,
    "decisions": _page_decisions,
    "members": _members_block,
    "community-actions": _community_actions_block,
}


# -- portfolio rows -------------------------------------------------------------


def _initiative_row(info: PageInfo, pf: Portfolio) -> list[str]:
    rows = pf.scope(info.stem)
    count = {s: sum(1 for r in rows if r.state == s) for s in STATES}
    return [
        f"[[{_cell(info.stem)}]]",
        info.status or "",
        info.trend or "",
        f"{count['closed']}/{count['in-progress']}/{count['not-started']}",
        _cell(info.next_milestone),
        _cell(info.top_risk),
        info.status_date or "",
    ]


def _active_initiatives(
    info: PageInfo, pf: Portfolio
) -> list[tuple[PageInfo, ScopeRow]]:
    return [(i, r) for i, r in pf.initiatives_for(info.stem) if i.phase != "closed"]


def _platform_row(info: PageInfo, pf: Portfolio) -> list[str]:
    return [
        f"[[{_cell(info.stem)}]]",
        info.status or "",
        info.trend or "",
        str(sum(1 for who, _ in _team(info.fm) if who)),
        str(len(_active_initiatives(info, pf))),
        _cell(info.top_risk),
        info.status_date or "",
    ]


def _community_row(info: PageInfo, pf: Portfolio) -> list[str]:
    host = _hosts(info.fm)
    hosts = [pf.person_link(w) for w, _ in _members(info.fm) if w and fold(w) in host]
    return [
        f"[[{_cell(info.stem)}]]",
        _cell(_str(info.fm.get("cadence"))),
        ", ".join(f"[[{_cell(h)}]]" for h in hosts),
        str(sum(1 for who, _ in _members(info.fm) if who)),
        str(sum(1 for t in pf.community_tasks(info.stem) if not t.done)),
        pf.last_met(info.stem) or "",
    ]


# -- kind-specific checks ----------------------------------------------------------


def _initiative_checks(info: PageInfo, pf: Portfolio) -> list[str]:
    problems = []
    raw = info.fm.get("phase")
    phase = _str(raw)
    unset = raw is None or (isinstance(raw, str) and not raw.strip())
    if not unset and (phase or "").lower() not in PHASES:
        problems.append(f"invalid phase '{phase if phase is not None else raw}'")
    for e in _entries(info.fm):
        if not e.target:
            problems.append("platforms entry has no platform")
            continue
        if pf.platform(e.target) is None:
            problems.append(f"platforms entry [[{e.target}]] has no platform page")
        if e.state is not None and e.state not in STATES:
            problems.append(f"invalid state '{e.state}' for [[{e.target}]]")
    listed = {fold(r.platform) for r in pf.scope(info.stem) if r.listed}
    seen: set[str] = set()
    for it in pf.initiative_tasks(info.stem):
        for slug in it.platforms:
            if fold(slug) not in listed and fold(slug) not in seen:
                seen.add(fold(slug))
                problems.append(
                    f"task tagged [[{slug}]] but {slug} is not in platforms"
                )
    return problems


def _platform_checks(info: PageInfo, pf: Portfolio) -> list[str]:
    problems = []
    for who, role in _team(info.fm):
        if not who:
            problems.append("team entry has no person")
        elif not role:
            problems.append(f"team entry [[{who}]] has no role")
    for t in _values(info.fm.get("connects_to")):
        if not isinstance(t, str) or not t.strip():
            problems.append("connects_to entry is not a link")
            continue
        name = _target(t) or t
        page = pf.platform(name)
        if page is None:
            problems.append(f"connects_to [[{name}]] has no platform page")
        elif page.stem == info.stem:
            problems.append("platform lists itself in connects_to")
    for tech in _strings(info.fm.get("technologies")):
        page = pf.platform(tech)
        if page is not None:
            problems.append(
                f"technology '{tech}' has the same name as platform [[{page.stem}]]"
            )
    return problems


def _community_checks(info: PageInfo, pf: Portfolio) -> list[str]:
    problems = []
    raw = info.fm.get("phase")
    phase = _str(raw)
    unset = raw is None or (isinstance(raw, str) and not raw.strip())
    if not unset and (phase or "").lower() not in PHASES:
        problems.append(f"invalid phase '{phase if phase is not None else raw}'")
    if not _str(info.fm.get("purpose")):
        problems.append("purpose is missing")
    if not _str(info.fm.get("cadence")):
        problems.append("cadence is missing (how often it meets)")
    people = _members(info.fm)
    if not any(who for who, _ in people):
        problems.append("no members or host")
    for who, _ in people:
        if not who:
            problems.append("members entry has no person")
    return problems


# -- declarations ------------------------------------------------------------------


@dataclass(frozen=True)
class PageKind:
    name: str
    folder: str
    sections: tuple[str, ...]
    tag: str
    blocks: tuple[tuple[str, str], ...]
    row: Callable[[PageInfo, Portfolio], list[str]]
    columns: tuple[str, ...]
    extra_checks: Callable[[PageInfo, Portfolio], list[str]]
    # initiatives and platforms carry a status (green/amber/red, cited);
    # communities do not
    has_status: bool = True

    @property
    def portfolio_block(self) -> tuple[str, str]:
        return f"portfolio-{self.folder}", f"## {self.folder.capitalize()}"


INITIATIVE = PageKind(
    name="initiative",
    folder="initiatives",
    sections=(
        "Status",
        "Goal",
        "Objectives",
        "Scope",
        "People",
        "Recent decisions",
        "Next steps",
        "Risks and issues",
        "Meetings",
        "Network diagram",
    ),
    tag="initiative",
    blocks=(
        ("scope", "## Scope"),
        ("decisions", "## Decision log"),
        ("meetings", "## Meetings"),
        ("graph", "## Network diagram"),
    ),
    row=_initiative_row,
    columns=(
        "Initiative",
        "Status",
        "Trend",
        "Platforms (done/in progress/not started)",
        "Next milestone",
        "Top risk",
        "Updated",
    ),
    extra_checks=_initiative_checks,
)

PLATFORM = PageKind(
    name="platform",
    folder="platforms",
    sections=(
        "Status",
        "Goal",
        "Profile",
        "Initiatives",
        "Recent decisions",
        "Next steps",
        "Risks and issues",
        "Open actions",
        "Meetings",
        "Network diagram",
    ),
    tag="platform",
    blocks=(
        ("profile", "## Profile"),
        ("initiatives", "## Initiatives"),
        ("actions", "## Open actions"),
        ("decisions", "## Decision log"),
        ("meetings", "## Meetings"),
        ("graph", "## Network diagram"),
    ),
    row=_platform_row,
    columns=(
        "Platform",
        "Status",
        "Trend",
        "Team",
        "Active initiatives",
        "Top risk",
        "Updated",
    ),
    extra_checks=_platform_checks,
)

COMMUNITY = PageKind(
    name="community",
    folder="communities",
    sections=(
        "Purpose",
        "Members",
        "Recent decisions",
        "Next steps",
        "Open actions",
        "Meetings",
        "Network diagram",
    ),
    tag="community",
    blocks=(
        ("members", "## Members"),
        ("community-actions", "## Open actions"),
        ("decisions", "## Decision log"),
        ("meetings", "## Meetings"),
        ("graph", "## Network diagram"),
    ),
    row=_community_row,
    columns=("Community", "Cadence", "Host", "Members", "Open actions", "Last met"),
    extra_checks=_community_checks,
    has_status=False,
)

KINDS: dict[str, PageKind] = {
    "initiative": INITIATIVE,
    "platform": PLATFORM,
    "community": COMMUNITY,
}


# -- loading -------------------------------------------------------------------------


def kind_pages(vault: Vault, kind: PageKind) -> list[Path]:
    d = vault.root / "wiki" / kind.folder
    return sorted(d.glob("*.md")) if d.is_dir() else []


def people_pages(vault: Vault) -> list[Path]:
    d = vault.root / "wiki" / PEOPLE_FOLDER
    return sorted(d.glob("*.md")) if d.is_dir() else []


def _info(vault: Vault, kind: PageKind, page: Path, today: date) -> PageInfo:
    fm, body = split_page(_read(page))
    status = (_str(fm.get("status")) or "").lower()
    trend = (_str(fm.get("trend")) or "").lower()
    phase = None
    if kind is not PLATFORM:
        phase = (_str(fm.get("phase")) or "active").lower()
        phase = phase if phase in PHASES else "active"
    return PageInfo(
        kind=kind.name,
        stem=page.stem,
        title=_str(fm.get("title")) or page.stem,
        path=page.relative_to(vault.root).as_posix(),
        status=status if status in STATUSES else None,
        status_reason=_str(fm.get("status_reason")),
        status_date=_str(fm.get("status_date")),
        trend=trend if trend in TRENDS else None,
        goal=_str(fm.get("goal") if kind.has_status else fm.get("purpose")),
        top_risk=_top_risk(_sections(body).get("Risks and issues")),
        next_milestone=_next_milestone(fm.get("milestones"), today),
        phase=phase,
        fm=fm,
    )


def _lookups(pf: Portfolio):
    return (
        ("initiatives", pf.initiative),
        ("platforms", pf.platform),
        ("communities", pf.community),
    )


def _meetings(vault: Vault, pf: Portfolio) -> dict[str, list[tuple[str | None, str]]]:
    """Meetings by the folded stem of each initiative, platform or community
    they name."""
    d = vault.root / "wiki" / "meetings"
    found: dict[str, list[tuple[str | None, str]]] = {}
    for p in sorted(d.glob("*.md")) if d.is_dir() else []:
        fm, _ = split_page(_read(p))
        when = _str(fm.get("date"))
        keys: set[str] = set()
        for fld, lookup in _lookups(pf):
            for v in _values(fm.get(fld)):
                name = _target(v)
                if name:
                    page = lookup(name)
                    keys.add(fold(page.stem) if page else fold(name))
        for key in sorted(keys):
            found.setdefault(key, []).append((when, p.stem))
    return found


def _files(vault: Vault, pf: Portfolio) -> dict[str, list[tuple[str, str, str]]]:
    """Attached files (source pages of kind ``file``) by the folded stem of
    each initiative, platform or community they name."""
    d = vault.root / "wiki" / SOURCES_FOLDER
    found: dict[str, list[tuple[str, str, str]]] = {}
    for p in sorted(d.glob("*.md")) if d.is_dir() else []:
        fm, _ = split_page(_read(p))
        if fm.get("type") != "source" or fm.get("kind") != "file":
            continue
        when = _str(fm.get("received")) or ""
        name = " ".join((_str(fm.get("filename")) or p.stem).split())
        keys: set[str] = set()
        for fld, lookup in _lookups(pf):
            for v in _values(fm.get(fld)):
                target = _target(v)
                if target:
                    page = lookup(target)
                    keys.add(fold(page.stem) if page else fold(target))
        for key in keys:
            found.setdefault(key, []).append((when, p.stem, name))
    return found


def _decision_pages(pf: Portfolio, d: decision_log.Decision) -> list[PageInfo]:
    """The status pages a decision concerns (each once)."""
    lookup = {"initiatives": pf.initiative, "platforms": pf.platform, "communities": pf.community}
    out: dict[str, PageInfo] = {}
    for fld, name in d.scopes:
        page = lookup[fld](name)
        if page is not None:
            out.setdefault(page.path, page)
    return list(out.values())


def _decisions(vault: Vault, pf: Portfolio) -> None:
    pf.all_decisions = decision_log.scan(vault)
    pf.decisions = {}
    for d in pf.all_decisions:
        for page in _decision_pages(pf, d):
            pf.decisions.setdefault(fold(page.stem), []).append(d)


def decisions_all_block(pf: Portfolio) -> str:
    """Every decision by the page it concerns (A to Z), then the ones that name
    none; a decision for two pages is listed under both."""
    groups: dict[str, tuple[str, list[decision_log.Decision]]] = {}
    loose: list[decision_log.Decision] = []
    for d in pf.all_decisions:
        pages = _decision_pages(pf, d)
        if not pages:
            loose.append(d)
        for page in pages:
            groups.setdefault(page.stem, (page.title, []))[1].append(d)
    parts = []
    for stem, (title, found) in sorted(groups.items(), key=lambda g: (fold(g[1][0]), g[0])):
        parts.append(f"### [[{stem}|{title}]]\n\n" + "\n".join(decision_log.line(d) for d in found))
    if loose:
        parts.append("### Not linked to a page\n\n" + "\n".join(decision_log.line(d) for d in loose))
    return "\n\n".join(parts) or "None yet."


def update_decision_log(vault: Vault, pf: Portfolio) -> bool:
    """Write the log page's list. The page is made once there is a decision."""
    page = vault.root / decision_log.LOG
    if not page.is_file():
        if not pf.all_decisions:
            return False
        page.parent.mkdir(parents=True, exist_ok=True)
        page.write_text(decision_log._TEMPLATE, encoding="utf-8")
    name, heading = decision_log.ALL_BLOCK
    return _write_blocks(page, [name], [(name, heading, decisions_all_block(pf))])


def load_portfolio(vault: Vault, today: date | None = None) -> Portfolio:
    today = today or date.today()
    pf = Portfolio(
        initiatives=[
            _info(vault, INITIATIVE, p, today) for p in kind_pages(vault, INITIATIVE)
        ],
        platforms=[
            _info(vault, PLATFORM, p, today) for p in kind_pages(vault, PLATFORM)
        ],
        items=scan_actions(vault),
        meetings={},
        communities=[
            _info(vault, COMMUNITY, p, today) for p in kind_pages(vault, COMMUNITY)
        ],
    )
    for p in people_pages(vault):
        fm, _ = split_page(_read(p))
        pf.people.append(
            Person(
                p.stem,
                _str(fm.get("title")) or p.stem,
                p.relative_to(vault.root).as_posix(),
            )
        )
    pf.meetings = _meetings(vault, pf)
    pf.files = _files(vault, pf)
    _decisions(vault, pf)
    return pf


# -- writing ---------------------------------------------------------------------------


def _write_blocks(
    page: Path, names: list[str], blocks: list[tuple[str, str, str]]
) -> bool:
    """Write ``(name, heading, content)`` blocks; skip the page if any of ``names``
    has malformed markers. True when the file changed."""
    text = _read(page) if page.is_file() else ""
    if any(block_error(text, n) for n in names):
        return False
    new = text
    for name, heading, content in blocks:
        new = replace_block(new, name, content, heading=heading)
    if new == text:
        return False
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text(new, encoding="utf-8")
    return True


def update_status_blocks(vault: Vault, portfolio: Portfolio) -> list[Path]:
    """Regenerate every initiative, platform and community block (the ``graph``
    block is the graph step's) and the ``involvement`` block of people pages.

    A page with malformed markers on any of its blocks is left untouched.
    Returns the changed paths.
    """
    changed: list[Path] = []
    for kind in KINDS.values():
        for info in portfolio.pages(kind):
            page = vault.root / info.path
            blocks = [
                (name, heading, _RENDER[name](info, portfolio))
                for name, heading in kind.blocks
                if name in _RENDER
            ]
            fname, fheading = FILES
            files = _files_block(info, portfolio)
            if files is None and has_block(_read(page), fname):
                files = "None."
            if files is not None:
                blocks.append((fname, fheading, files))
            if _write_blocks(page, [n for n, _ in kind.blocks] + [fname], blocks):
                changed.append(page)
    name, heading = INVOLVEMENT
    for person in portfolio.people:
        page = vault.root / person.path
        content = _involvement_block(person, portfolio)
        if content is None:
            if not has_block(_read(page), name):
                continue
            content = "None."
        if _write_blocks(page, [name], [(name, heading, content)]):
            changed.append(page)
    if update_decision_log(vault, portfolio):
        changed.append(vault.root / decision_log.LOG)
    return changed


def sort_infos(infos: list[PageInfo]) -> list[PageInfo]:
    """Red, amber, green, none; then by title, then stem."""
    return sorted(
        infos,
        key=lambda p: (_STATUS_ORDER.get(p.status or "", 3), fold(p.title), p.stem),
    )


def portfolio_rows(
    kind: PageKind, pf: Portfolio, include_closed: bool = False
) -> list[tuple[PageInfo, list[str]]]:
    """Sorted ``(page, row cells)`` of a kind; closed pages only on request."""
    infos = pf.pages(kind)
    return [
        (info, kind.row(info, pf))
        for info in sort_infos(
            [i for i in infos if include_closed or i.phase != "closed"]
        )
    ]


def portfolio_table(kind: PageKind, pf: Portfolio) -> str:
    lines = [
        "| " + " | ".join(kind.columns) + " |",
        "| " + " | ".join("---" for _ in kind.columns) + " |",
    ]
    for _, cells in portfolio_rows(kind, pf):
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def update_overview(vault: Vault, portfolio: Portfolio) -> bool:
    """Regenerate the portfolio tables of wiki/overview.md (initiatives,
    platforms, communities); True when written."""
    path = vault.root / "wiki" / "overview.md"
    text = _read(path) if path.is_file() else ""
    names = [k.portfolio_block[0] for k in KINDS.values()]
    if any(block_error(text, n) for n in names):
        return False
    new = text
    prev: str | None = None
    for kind in KINDS.values():
        name, heading = kind.portfolio_block
        prev_end = f"<!-- {prev}:end -->" if prev else None
        if (
            prev_end
            and prev_end in new
            and not has_block(new, name)
            and not re.search(rf"^{re.escape(heading)}[ \t]*$", new, re.MULTILINE)
        ):
            # a table new to an existing overview goes right after the one
            # before it, not at the end below the owner's own sections
            at = new.index(prev_end) + len(prev_end)
            new = f"{new[:at]}\n\n{heading}{new[at:]}"
        new = replace_block(
            new, name, portfolio_table(kind, portfolio), heading=heading
        )
        prev = name
    if new == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(new, encoding="utf-8")
    return True


# -- checks ------------------------------------------------------------------------------


_SHARED = "pages of two kinds (initiative, platform, community) share the stem "


def _find(pf: Portfolio, page: str) -> list[tuple[PageKind, PageInfo]]:
    raw = page.strip().replace("\\", "/")
    kinds = list(KINDS.values())
    if "/" in raw or raw.endswith(".md"):
        parts = raw.split("/")
        stem = parts[-1].removesuffix(".md")
        folder = parts[-2] if len(parts) > 1 else ""
        kinds = [k for k in kinds if k.folder == folder] or kinds
    else:
        stem = raw
    hits = []
    for kind in kinds:
        infos = pf.pages(kind)
        found = next((i for i in infos if fold(i.stem) == fold(stem)), None)
        if found:
            hits.append((kind, found))
    return hits


def status_check(
    vault: Vault, page: str, portfolio: Portfolio | None = None
) -> list[str]:
    """Problems with an initiative, platform or community page; an empty list
    means OK.

    ``page`` is a stem or a path under ``wiki/initiatives/``,
    ``wiki/platforms/`` or ``wiki/communities/``.
    """
    pf = portfolio or load_portfolio(vault)
    hits = _find(pf, page)
    if not hits:
        return [f"no initiative, platform or community page named {page}"]
    problems: list[str] = []
    for kind, info in hits:
        for p in _check_page(vault, pf, kind, info):
            if not (p.startswith(_SHARED) and p in problems):
                problems.append(p)
    return problems


def _check_page(
    vault: Vault, pf: Portfolio, kind: PageKind, info: PageInfo
) -> list[str]:
    fm = info.fm
    _, body = split_page(_read(vault.root / info.path))
    problems: list[str] = []
    sections = _sections(body)
    if kind.has_status:
        status = _str(fm.get("status"))
        if (status or "").lower() not in STATUSES:
            problems.append(
                f"status must be green, amber or red (got {status or 'nothing'})"
            )
        if not _str(fm.get("status_reason")):
            problems.append("status_reason is missing")
        if not _str(fm.get("status_date")):
            problems.append("status_date is missing")
        if "Status" in sections and not wikilinks(sections["Status"]):
            problems.append("status has no cited source")
    for name in kind.sections:
        if name not in sections:
            problems.append(f"missing section: ## {name}")
    if kind.has_status and not _str(fm.get("goal")):
        problems.append("goal is missing")
    problems += kind.extra_checks(info, pf)
    others = [k for k in KINDS.values() if k is not kind]
    if any(fold(o.stem) == fold(info.stem) for k in others for o in pf.pages(k)):
        problems.append(f"{_SHARED}{info.stem}")
    return problems


# -- dashboard ---------------------------------------------------------------------------


def _task(it: ActionItem) -> dict:
    return {
        "id": it.id,
        "text": it.text,
        "done": it.done,
        "owner": it.owner,
        "due": it.due.isoformat() if it.due else None,
        "path": it.path,
        "line_no": it.line_no,
        "initiatives": list(it.initiatives),
        "platforms": list(it.platforms),
        "communities": list(it.communities),
    }


def _split_tasks(tasks: list[ActionItem]) -> dict:
    return {
        "done": [_task(t) for t in tasks if t.done],
        "open": [_task(t) for t in tasks if not t.done],
    }


def _base(info: PageInfo) -> dict:
    return {
        "stem": info.stem,
        "title": info.title,
        "path": info.path,
        "status": info.status,
        "status_reason": info.status_reason,
        "status_date": info.status_date,
        "trend": info.trend,
        "goal": info.goal,
        "top_risk": info.top_risk,
    }


def _ref(info: PageInfo | Person) -> dict:
    return {"stem": info.stem, "title": info.title, "path": info.path}


def _milestones(value) -> list[dict]:
    out = []
    for m in _values(value):
        if isinstance(m, dict):
            when = _as_date(m.get("date"))
            name = _str(m.get("name"))
            if name and when:
                out.append({"name": name, "date": when.isoformat()})
    return sorted(out, key=lambda m: m["date"])


def _meeting_title(vault: Vault, stem: str) -> str:
    """A meeting page's title (its stem when it has none)."""
    page = vault.root / "wiki" / "meetings" / f"{stem}.md"
    try:
        fm, _ = split_page(_read(page))
    except OSError:
        return stem
    return _str(fm.get("title")) or stem


# [[target|label]] or [[target]] -> its label, for plain text on screen
_WIKILINK_TEXT = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|([^\]]+))?\]\]")


def dashboard_data(
    vault: Vault, today: date | None = None, include_closed: bool = False
) -> dict:
    """Plain JSON-ready data for the initiatives, platforms, communities and
    people screens.

    Closed initiatives and communities are left out unless ``include_closed``.
    """
    pf = load_portfolio(vault, today)
    initiatives = []
    shown = [i for i in pf.initiatives if include_closed or i.phase != "closed"]
    for info in sort_infos(shown):
        initiatives.append(
            _base(info)
            | {
                "phase": info.phase,
                "next_milestone": info.next_milestone,
                "milestones": _milestones(info.fm.get("milestones")),
                "scope": [
                    {
                        "platform": r.platform,
                        "title": r.title,
                        "listed": r.listed,
                        "state": r.state,
                        "explicit": r.explicit,
                        "done": r.done,
                        "total": r.total,
                        "topics": list(r.topics),
                        "contacts": list(r.contacts),
                        "tasks": _split_tasks(r.tasks),
                    }
                    for r in pf.scope(info.stem)
                ],
                "no_platform": _split_tasks(pf.unscoped_tasks(info.stem)),
            }
        )
    platforms = []
    for info in sort_infos(pf.platforms):
        platforms.append(
            _base(info)
            | {
                "team": [{"person": w, "role": r} for w, r in _team(info.fm) if w],
                "technologies": _strings(info.fm.get("technologies")),
                "repositories": _strings(info.fm.get("repositories")),
                "connects_to": [
                    _target(t) for t in _link_values(info.fm.get("connects_to"))
                ],
                "connected_from": [p.stem for p in pf.connected_from(info.stem)],
                "initiatives": [
                    _ref(i)
                    | {
                        "phase": i.phase,
                        "status": i.status,
                        "state": r.state,
                        "done": r.done,
                        "total": r.total,
                    }
                    for i, r in pf.initiatives_for(info.stem)
                ],
                "open_tasks": sum(
                    1 for t in pf.platform_tasks(info.stem) if not t.done
                ),
                "tasks": _split_tasks(pf.platform_tasks(info.stem)),
            }
        )
    communities = []
    shown_c = [c for c in pf.communities if include_closed or c.phase != "closed"]
    for info in sorted(shown_c, key=lambda p: (fold(p.title), p.stem)):
        tasks = pf.community_tasks(info.stem)
        meetings = list(dict.fromkeys(pf.meetings.get(fold(info.stem), [])))
        communities.append(
            _ref(info)
            | {
                "purpose": info.goal,
                "phase": info.phase,
                "format": _str(info.fm.get("format")),
                "cadence": _str(info.fm.get("cadence")),
                "members": [
                    {"person": w, "role": r, "host": fold(w) in _hosts(info.fm)}
                    for w, r in _members(info.fm)
                    if w
                ],
                "topics": _strings(info.fm.get("topics")),
                "channels": _strings(info.fm.get("channels")),
                "last_met": pf.last_met(info.stem),
                "meetings": [
                    {"stem": stem, "date": when, "title": _meeting_title(vault, stem)}
                    for when, stem in sorted(
                        meetings, key=lambda m: (m[0] or "", m[1]), reverse=True
                    )
                ],
                "open_tasks": sum(1 for t in tasks if not t.done),
                "tasks": _split_tasks(tasks),
            }
        )
    people = []
    for person in sorted(pf.people, key=lambda p: (fold(p.title), p.stem)):
        inv = pf.involvement(person.stem)
        people.append(
            _ref(person)
            | {
                "platforms": [_ref(p) | {"role": role} for p, role in inv["platforms"]],
                "initiatives": [
                    _ref(i) | {"platform": r.platform, "platform_title": r.title}
                    for i, r in inv["initiatives"]
                ],
                "communities": [
                    _ref(c) | {"role": role} for c, role in inv["communities"]
                ],
                "open_tasks": [
                    {"kind": k, "slug": s, "title": t, "count": n}
                    for k, s, t, n in inv["open_tasks"]
                ],
            }
        )
    for item in [*initiatives, *platforms, *communities]:
        item["decisions"] = [
            {
                "date": d.when,
                "text": _WIKILINK_TEXT.sub(lambda m: m[2] or m[1], d.text),
                "page": d.page,
                "origin": d.origin,
            }
            for d in pf.decisions.get(fold(item["stem"]), [])
        ]
    return {
        "initiatives": initiatives,
        "platforms": platforms,
        "communities": communities,
        "people": people,
    }
