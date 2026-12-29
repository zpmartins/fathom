"""The worklog: what the owner worked on, day by day (F-021).

Two kinds of entry:

- **Written entries.** The owner types a line such as "checked the rollout
  with Ana of the project billing in the scope of the initiative Atlas". The
  names in it are matched, with no model call, to person, platform
  ("project"), initiative and community ("guild") pages, and become
  ``[[links]]``; the line is
  kept on a day page, ``wiki/worklog/<YYYY-MM-DD>.md``, in its own commit
  (``worklog: ...``). Words like "yesterday", "on monday", "at 14:30" and
  "for 45m" set the day, the time and the time spent.
- **Activity entries**, read back (never stored) from what Fathom already
  keeps: the vault's commits (the owner's page edits, chat turns, captures,
  to-dos ticked off, meetings, received files, imports, undos), the owner's
  approval answers (``<home>/audit.jsonl``) and the chat turns the owner
  started (``<home>/turns.jsonl``, which also says which commit was whose).
  Scheduled routines and other automatic runs are left out.

Every entry says which people, initiatives, platforms and communities it is
about, so the log can be filtered by any of them and shown on their pages.

Entry line on a day page::

    - 10:15 Checked the rollout with [[Ana Silva|Ana]] of the project [[billing]] ⏱ 45m ^w-3k9a
"""

from __future__ import annotations

import itertools
import json
import logging
import os
import re
import secrets
import string
import subprocess
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from functools import cached_property
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from fathom.core import names
from fathom.core.actions import ACTIONS_FILE, scan_actions
from fathom.core.config import fathom_home
from fathom.core.derived import refresh_derived
from fathom.core.text import fold, split_page
from fathom.core.vault import Vault

log = logging.getLogger(__name__)

WORKLOG_DIR = "wiki/worklog"
TURNS_FILE = "turns.jsonl"
AUDIT_FILE = "audit.jsonl"
MAX_TEXT = 1000
MAX_DAYS = 62
MAX_LINKS = 4  # pages named in an activity entry's text
Kind = Literal["person", "initiative", "platform", "community"]
KINDS: tuple[Kind, ...] = ("person", "initiative", "platform", "community")
KIND_DIRS: dict[str, str] = {
    "person": "wiki/people",
    "initiative": "wiki/initiatives",
    "platform": "wiki/platforms",
    "community": "wiki/communities",
}
_ID_CHARS = string.ascii_lowercase + string.digits

# Words that, just before a name, say what kind of page it is (in any of the
# web UI's built-in naming styles: plain "project"/"goal", formal, nautical ...;
# the owner's own styles add theirs, see ``_own_cues``).
_CUES: dict[str, set[str]] = {
    "person": {"with", "and", "met", "called", "asked", "told"},
    "platform": {
        "project",
        "projects",
        "platform",
        "platforms",
        "ship",
        "ships",
        "starship",
        "starships",
        "realm",
        "realms",
        "galleon",
        "galleons",
        "system",
    },
    "initiative": {
        "initiative",
        "initiatives",
        "goal",
        "goals",
        "expedition",
        "expeditions",
        "mission",
        "missions",
        "quest",
        "quests",
        "voyage",
        "voyages",
        "programme",
        "program",
    },
    # communities of practice and other recurring subject meetings (F-023):
    # plain "group", formal "community", nautical "guild" ...
    "community": {
        "guild",
        "guilds",
        "enclave",
        "enclaves",
        "fellowship",
        "fellowships",
        "cove",
        "coves",
        "community",
        "communities",
        "group",
        "groups",
        "forum",
        "forums",
        "chapter",
        "chapters",
        "cop",
    },
}
_SKIP_BACK = {"the", "a", "an", "our", "my", "their", "his", "her"}
# Never a name on their own, whatever pages exist.
_STOP = {
    "i", "me", "we", "you", "the", "a", "an", "with", "of", "in", "on", "and",
    "or", "to", "for", "at", "by", "this", "that", "topic", "project", "initiative",
    "guild", "community", "group",
    "scope", "about", "from", "it", "is", "was", "be", "have", "has", "been",
}  # fmt: skip
_WORD_RE = re.compile(r"[\w'’-]+")
_LINK_RE = re.compile(
    r"\[\[(?P<t>[^\]|#\n]{1,120})(?:#[^\]|\n]*)?(?:\|(?P<a>[^\]\n]*))?\]\]"
)
_AT_RE = re.compile(r'(?<![\w@])@(?:"(?P<q>[^"\n]{1,80})"|(?P<w>[\w.\'’-]{1,60}))')

# -- day, time and time spent ------------------------------------------------------

_DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_DAY_ALT = "|".join(_DAYS + [d[:3] for d in _DAYS])
_WHEN_RE = re.compile(
    r"(?<![\w'’/-])(?:(?P<y>yesterday)|(?P<t>today)"
    r"|(?P<on>on|last)\s+(?P<wd>" + _DAY_ALT + r")"
    r"|(?:on\s+)?(?P<iso>\d{4}-\d{2}-\d{2}))(?![\w'’/-])",
    re.IGNORECASE,
)
_AT_TIME_RE = re.compile(
    r"(?:(?<![\w'’/-])at\s+|^)(?P<h>[01]?\d|2[0-3])[:.](?P<m>[0-5]\d)(?![\w'’/:-])",
    re.IGNORECASE,
)
_UNIT_H = r"(?:h|hr|hrs|hour|hours)"
_UNIT_M = r"(?:m|min|mins|minute|minutes)"
_SPENT = (
    r"(?:\d{1,2}(?:[.,]\d{1,2})?\s*" + _UNIT_H
    + r"(?:\s*\d{1,2}\s*" + _UNIT_M + r"?)?"
    + r"|\d{1,3}\s*" + _UNIT_M + r")"
)  # fmt: skip
_SPENT_RE = re.compile(
    r"(?:(?<![\w'’/-])for\s+" + _SPENT + r"(?![\w'’/-])|\(\s*" + _SPENT + r"\s*\))",
    re.IGNORECASE,
)
_SPENT_LINE_RE = re.compile(r"\s+⏱\s*(?P<d>(?:\d+h)?(?:\d+m)?)(?=\s|$)")
_ID_LINE_RE = re.compile(r"\s+\^w-(?P<id>[a-z0-9]{4})\s*$")
_ENTRY_RE = re.compile(r"^- (?:(?P<time>\d{1,2}:\d{2})\s+)?(?P<rest>.+)$")


def fmt_minutes(minutes: int) -> str:
    h, m = divmod(max(0, minutes), 60)
    return (f"{h}h" if h else "") + (f"{m}m" if m or not h else "")


def _minutes_from(text: str) -> int | None:
    m = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?", text.strip())
    if not m or not (m[1] or m[2]):
        return None
    return int(m[1] or 0) * 60 + int(m[2] or 0)


def _past_day(word: str, today: date) -> date:
    """The last ``word`` day up to today ("on friday" said on a Friday: today)."""
    w = word.lower()
    i = next(n for n, d in enumerate(_DAYS) if w in (d, d[:3]))
    return today - timedelta(days=(today.weekday() - i) % 7)


# -- the pages names can point to --------------------------------------------------


@dataclass(frozen=True)
class PageRef:
    path: str  # vault-relative, wiki/people/ana-silva.md
    title: str
    type: str  # person | initiative | platform | meeting | ...

    @property
    def stem(self) -> str:
        return PurePosixPath(self.path).stem

    def as_json(self) -> dict[str, str]:
        return {
            "path": self.path,
            "stem": self.stem,
            "title": self.title,
            "type": self.type,
        }


def _key(text: str) -> str:
    return " ".join(fold(w) for w in _WORD_RE.findall(text))


def _as_list(value: Any) -> list[str]:
    if value is None or value == "":
        return []
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value if str(v).strip()]
    return [str(value)]


class Pages:
    """People, initiative and platform pages by every name they go by, and
    any other wiki page by its file name (for ``[[links]]``)."""

    def __init__(self, vault: Vault) -> None:
        self.vault = vault
        self.by_key: dict[str, list[PageRef]] = {}
        self.first: dict[str, list[PageRef]] = {}  # a person's first name
        self.kinds: dict[str, list[PageRef]] = {k: [] for k in KINDS}
        self._stems: dict[str, str] | None = None
        self._fm: dict[str, dict] = {}
        for kind in KINDS:
            folder = vault.root / KIND_DIRS[kind]
            if not folder.is_dir():
                continue
            for p in sorted(folder.glob("*.md")):
                if p.is_symlink():
                    continue
                fm, _ = split_page(p.read_text(encoding="utf-8", errors="replace"))
                title = str(fm.get("title") or fm.get("name") or "").strip() or p.stem
                ref = PageRef(f"{KIND_DIRS[kind]}/{p.name}", title, kind)
                self.kinds[kind].append(ref)
                self._fm[ref.path] = fm
                names = [title, *_as_list(fm.get("aliases"))]
                for n in [*names, p.stem]:
                    k = _key(n)
                    if k and ref not in self.by_key.setdefault(k, []):
                        self.by_key[k].append(ref)
                if kind == "person":
                    for n in [title, *_as_list(fm.get("aliases"))]:
                        words = _key(n).split()
                        if len(words) > 1:
                            lst = self.first.setdefault(words[0], [])
                            if ref not in lst:
                                lst.append(ref)

    # -- lookups ---------------------------------------------------------------
    @cached_property
    def own_cues(self) -> list[tuple[tuple[str, ...], str]]:
        return _own_cues()

    def _stem_index(self) -> dict[str, str]:
        if self._stems is None:
            self._stems = {}
            wiki = self.vault.root / "wiki"
            if wiki.is_dir():
                for p in sorted(wiki.rglob("*.md")):
                    rel = p.relative_to(self.vault.root).as_posix()
                    self._stems.setdefault(fold(p.stem), rel)
        return self._stems

    def front(self, rel: str) -> dict:
        """A page's frontmatter (read once)."""
        if rel not in self._fm:
            path = self.vault.root / rel
            fm: dict = {}
            if path.is_file() and not path.is_symlink():
                try:
                    fm, _ = split_page(
                        path.read_text(encoding="utf-8", errors="replace")
                    )
                except OSError:
                    fm = {}
            self._fm[rel] = fm
        return self._fm[rel]

    def page(self, rel: str) -> PageRef | None:
        """The page at ``rel`` (its title and type), if it exists."""
        for refs in self.kinds.values():
            for r in refs:
                if r.path == rel:
                    return r
        if not (self.vault.root / rel).is_file():
            return None
        fm = self.front(rel)
        title = str(fm.get("title") or "").strip() or PurePosixPath(rel).stem
        return PageRef(rel, title, str(fm.get("type") or "page"))

    def resolve(self, target: str) -> PageRef | None:
        """The page a ``[[target]]`` points to: a person, initiative or
        platform by any of its names, else any wiki page by file name."""
        refs = self.by_key.get(_key(target))
        if refs:
            return refs[0]
        rel = self._stem_index().get(fold(target.strip()))
        return self.page(rel) if rel else None

    def by_stem(self, kind: str, stem: str) -> PageRef | None:
        for r in self.kinds.get(kind, []):
            if r.stem == stem:
                return r
        return None

    def related(self, rel: str) -> list[PageRef]:
        """The people, initiatives and platforms a page is about: itself, for
        one of those; else the ones its frontmatter names."""
        ref = self.page(rel)
        if ref is None:
            return []
        if ref.type in KINDS:
            return [ref]
        fm = self.front(rel)
        out: list[PageRef] = []
        for fld in (
            "people",
            "attendees",
            "initiatives",
            "platforms",
            "communities",
            "from",
        ):
            for v in _as_list(fm.get(fld)):
                m = _LINK_RE.search(v)
                r = self.resolve(m["t"] if m else v)
                if r is not None and r.type in KINDS and r not in out:
                    out.append(r)
        return out


# -- reading names in a line of text -----------------------------------------------


@dataclass
class Linked:
    """A line with its names matched to pages."""

    text: str  # with [[links]]
    pages: list[PageRef] = field(default_factory=list)  # people/initiatives/platforms
    unknown: list[dict[str, str]] = field(default_factory=list)  # {"kind", "name"}
    # pages named right after a word that says their kind ("the guild Data")
    cued: list[PageRef] = field(default_factory=list)


def _own_cues() -> list[tuple[tuple[str, ...], str]]:
    """The words of the owner's naming styles (F-050) as folded tokens, longest
    first: "Space station" is two."""
    out = []
    for text, kind in names.cues(fathom_home()):
        tokens = tuple(fold(w) for w in _WORD_RE.findall(text))
        if tokens and tokens[-1] not in _SKIP_BACK | _CUES["person"]:
            out.append((tokens, kind))
    return sorted(out, key=lambda c: -len(c[0]))


def _cue(
    words: list[tuple[int, int, str]],
    i: int,
    own: list[tuple[tuple[str, ...], str]],
) -> tuple[str, ...]:
    """The kinds the words just before token ``i`` point to, likeliest first:
    the owner's own word for a kind, then the built-in styles'."""
    j = i - 1
    while j >= 0 and fold(words[j][2]) in _SKIP_BACK and i - j < 4:
        j -= 1
    if j < 0:
        return ()
    before = tuple(fold(w[2]) for w in words[max(0, j - 7) : j + 1])
    kinds = [kind for tokens, kind in own if before[-len(tokens) :] == tokens]
    kinds += [kind for kind, cues in _CUES.items() if before[-1] in cues]
    return tuple(dict.fromkeys(kinds))


def _pick(refs: list[PageRef], cues: tuple[str, ...]) -> PageRef | None:
    for cue in cues:
        same = [r for r in refs if r.type == cue]
        if same:
            return same[0]
    for kind in KINDS:
        same = [r for r in refs if r.type == kind]
        if same:
            return same[0]
    return None


def page_link(ref: PageRef, pages: Pages, shown: str | None = None) -> str:
    """A ``[[link]]`` to ``ref`` that leads there (by file name when another
    page has the same title), showing ``shown`` (default: its title)."""
    shown = shown or ref.title
    # People by name, as the vault writes them ([[Ana Silva]]); initiatives,
    # platforms and other pages by file name ([[billing]]), as their tags do.
    unique = pages.resolve(ref.title) == ref
    target = ref.title if ref.type == "person" and unique else ref.stem
    return f"[[{target}]]" if shown == target else f"[[{target}|{shown}]]"


def link_names(text: str, pages: Pages, unknown: bool = True) -> Linked:
    """Match the names in ``text`` to pages and turn them into ``[[links]]``.

    Full names, aliases and file names match anywhere (a single word in
    lower case only right after a word that says its kind, as in "the
    project billing"); a first name matches when one person alone has it.
    "with", "project", "initiative" (and the other naming styles' words, the
    owner's own styles included)
    say which kind of page a name means when it could be more than one.
    ``@Name`` always means a person. Existing ``[[links]]`` are kept. Names
    after such words that match no page are returned as ``unknown``."""
    out = Linked(text)
    found: list[tuple[int, int, str, PageRef | None]] = []  # start, end, new text

    # 1. links already written
    for m in _LINK_RE.finditer(text):
        ref = pages.resolve(m["t"])
        found.append((m.start(), m.end(), m[0], ref))
    taken = [(s, e) for s, e, _, _ in found]

    def free(s: int, e: int) -> bool:
        return all(e <= a or s >= b for a, b in taken)

    # 2. @Name: a person
    for m in _AT_RE.finditer(text):
        if not free(m.start(), m.end()):
            continue
        name = (m["q"] or m["w"]).rstrip(".'’-")
        end = m.start() + 1 + (len(m["q"]) + 2 if m["q"] else len(name))
        refs = [r for r in pages.by_key.get(_key(name), []) if r.type == "person"]
        if not refs and len(_key(name).split()) == 1:
            refs = pages.first.get(_key(name), [])
            refs = refs if len(refs) == 1 else []
        if refs:
            found.append((m.start(), end, page_link(refs[0], pages, name), refs[0]))
        else:
            found.append((m.start(), end, name, None))
            if unknown:
                out.unknown.append({"kind": "person", "name": name})
        taken.append((m.start(), end))

    # 3. names in the words
    words = [
        (m.start(), m.end(), m[0])
        for m in _WORD_RE.finditer(text)
        if free(m.start(), m.end())
    ]
    own = pages.own_cues
    i = 0
    while i < len(words):
        hit = None
        for n in range(min(6, len(words) - i), 0, -1):
            chunk = words[i : i + n]
            # one run of words: only spaces between them
            if any(text[a[1] : b[0]].strip() for a, b in itertools.pairwise(chunk)):
                continue
            key = " ".join(fold(w[2]) for w in chunk)
            if n == 1 and key in _STOP:
                continue
            cues = _cue(words, i, own)
            refs = pages.by_key.get(key, [])
            typed = text[chunk[0][0] : chunk[-1][1]]
            if refs and n == 1 and not typed[:1].isupper():
                # one word in lower case ("billing"): only after a word that
                # says its kind ("the project billing")
                refs = [r for r in refs if r.type in cues]
            if not refs and n == 1 and (typed[:1].isupper() or "person" in cues):
                firsts = pages.first.get(key, [])
                refs = firsts if len(firsts) == 1 else []
            ref = _pick(refs, cues) if refs else None
            if ref is not None:
                hit = (chunk[0][0], chunk[-1][1], page_link(ref, pages, typed), ref, n)
                if ref.type in cues and ref not in out.cued:
                    out.cued.append(ref)
                break
        if hit is not None:
            found.append(hit[:4])
            i += hit[4]
            continue
        # a name after "with" / "project" / "initiative" that no page has
        cues = _cue(words, i, own)
        w = words[i][2]
        if unknown and cues and w[:1].isupper() and fold(w) not in _CUES["person"]:
            run = [words[i]]
            while (
                len(run) < 4
                and i + len(run) < len(words)
                and words[i + len(run)][2][:1].isupper()
                and not text[run[-1][1] : words[i + len(run)][0]].strip()
            ):
                run.append(words[i + len(run)])
            out.unknown.append({"kind": cues[0], "name": text[run[0][0] : run[-1][1]]})
            i += len(run)
            continue
        i += 1

    # rebuild the text
    found.sort(key=lambda f: f[0])
    parts: list[str] = []
    at = 0
    for s, e, new, ref in found:
        parts.append(text[at:s])
        parts.append(new)
        at = e
        if ref is not None and ref.type in KINDS and ref not in out.pages:
            out.pages.append(ref)
    parts.append(text[at:])
    out.text = "".join(parts)
    seen: set[tuple[str, str]] = set()
    uniq = []
    for u in out.unknown:
        k = (u["kind"], fold(u["name"]))
        if k not in seen:
            seen.add(k)
            uniq.append(u)
    out.unknown = uniq
    return out


# -- written entries ---------------------------------------------------------------


@dataclass
class Draft:
    """A typed entry, read but not saved yet."""

    day: date
    time: str | None  # "HH:MM"
    minutes: int | None
    text: str  # with [[links]]
    pages: list[PageRef]
    unknown: list[dict[str, str]]

    def line(self, entry_id: str) -> str:
        head = f"- {self.time} " if self.time else "- "
        spent = f" ⏱ {fmt_minutes(self.minutes)}" if self.minutes else ""
        return f"{head}{self.text}{spent} ^w-{entry_id}"


def _cut(text: str, m: re.Match[str]) -> str:
    text = " ".join((text[: m.start()] + " " + text[m.end() :]).split())
    return re.sub(r"\s+([.,;:!?])(?=\s|$)", r"\1", text)


def _outside_links(text: str, rx: re.Pattern[str]) -> re.Match[str] | None:
    masked = _LINK_RE.sub(lambda x: "\0" * len(x[0]), text)
    hits = list(rx.finditer(masked))
    return hits[-1] if hits else None


def _spent(m: re.Match[str]) -> int | None:
    """Minutes in a "for 1h30" / "(45m)" match (None: zero or over a day)."""
    span = m[0].lower()
    nums = re.findall(r"\d{1,3}(?:[.,]\d{1,2})?", span)
    if re.search(r"\d\s*" + _UNIT_H, span):
        total = round(float(nums[0].replace(",", ".")) * 60)
        total += int(nums[1]) if len(nums) > 1 else 0
    else:
        total = int(float(nums[0].replace(",", ".")))
    return total if 0 < total <= 24 * 60 else None


def parse_entry(text: str, pages: Pages, now: datetime) -> Draft:
    """Read a typed worklog line: its day, time, time spent and names."""
    text = " ".join(text.split())[:MAX_TEXT]
    if not text:
        raise ValueError("nothing to log")
    today = now.date()
    day = today
    time: str | None = None
    m = _outside_links(text, _WHEN_RE)
    if m:
        if m["y"]:
            day = today - timedelta(days=1)
        elif m["wd"]:
            day = _past_day(m["wd"], today)
            if m["on"].lower() == "last" and day == today:
                day -= timedelta(days=7)
        elif m["iso"]:
            try:
                day = date.fromisoformat(m["iso"])
            except ValueError:
                raise ValueError(f"not a date: {m['iso']}") from None
        if day > today:
            raise ValueError("a worklog entry cannot be in the future")
        text = _cut(text, m)
    m = _outside_links(text, _AT_TIME_RE)
    if m:
        time = f"{int(m['h']):02d}:{m['m']}"
        text = _cut(text, m)
    minutes = None
    m = _outside_links(text, _SPENT_RE)
    if m:
        minutes = _spent(m)
        if minutes:
            text = _cut(text, m)
    if time is None and day == today:
        time = f"{now:%H:%M}"
    # one line, none of the line's own markers
    text = text.replace("^w-", "^ w-").replace("⏱", "")
    text = " ".join(text.split()).strip(" ,;-") or "(no text)"
    if text.split()[0].islower():  # "iOS ..." stays as typed
        text = text[0].upper() + text[1:]
    linked = link_names(text, pages)
    return Draft(day, time, minutes, linked.text, linked.pages, linked.unknown)


def day_path(day: date) -> str:
    return f"{WORKLOG_DIR}/{day.isoformat()}.md"


def _inside(vault: Vault, rel: str) -> Path:
    """The day page's path, refused when a link leads it out of the vault."""
    path = vault.root / rel
    root = vault.root.resolve()
    if path.is_symlink() or not path.resolve().is_relative_to(root):
        raise ValueError(f"{rel} is a link; not used")
    return path


def _template(day: date) -> str:
    return (
        f"---\ntype: worklog\ntitle: Worklog {day.isoformat()}\n"
        f"date: {day.isoformat()}\n---\n\n# Worklog {day.isoformat()}\n\n"
        "What I worked on. Written entries; Fathom's own record of the day is in "
        "the web UI's Worklog.\n\n## Entries\n"
    )


def _insert(page: str, line: str, time: str | None) -> str:
    """Add ``line`` under ``## Entries``, in time order."""
    lines = page.rstrip("\n").split("\n")
    try:
        start = lines.index("## Entries")
    except ValueError:
        lines += ["", "## Entries"]
        start = len(lines) - 1
    end = next(
        (i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")),
        len(lines),
    )
    while end > start + 1 and not lines[end - 1].strip():
        end -= 1
    at = end
    if time:
        for i in range(start + 1, end):
            m = _ENTRY_RE.match(lines[i])
            if m and m["time"] and m["time"].zfill(5) > time:
                at = i
                break
    pad = [""] if end == start + 1 else []
    if pad:
        at = end
    lines[at:at] = [*pad, line]
    return "\n".join(lines) + "\n"


class VaultBusy(RuntimeError):
    """The vault is held by a turn and the caller would rather not wait."""


@dataclass
class Logged:
    id: str
    draft: Draft
    path: str
    commit: str | None


def _ids(text: str) -> set[str]:
    return set(re.findall(r"\^w-([a-z0-9]{4})", text))


def add_entry(
    vault: Vault,
    text: str,
    now: datetime | None = None,
    source: str = "web",
    wait: bool = True,
) -> Logged:
    """Write a typed entry onto its day page and commit it (vault lock held)."""
    now = now or datetime.now()

    def busy() -> None:
        if not wait:
            raise VaultBusy("Fathom is busy with a turn; try again in a minute")

    with vault.lock(on_wait=busy):
        vault.commit_owner_edits()  # the owner's own edits keep their commit
        draft = parse_entry(text, Pages(vault), now)
        rel = day_path(draft.day)
        path = _inside(vault, rel)
        page = (
            path.read_text(encoding="utf-8") if path.is_file() else _template(draft.day)
        )
        taken = _ids(page)
        while True:
            entry_id = "".join(secrets.choice(_ID_CHARS) for _ in range(4))
            if entry_id not in taken:
                break
        page = _insert(page, draft.line(entry_id), draft.time)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(page, encoding="utf-8")
        refresh_derived(vault, {rel}, now.date())
        plain = _LINK_RE.sub(lambda x: x["a"] or x["t"], draft.text)
        short = plain if len(plain) <= 60 else plain[:57] + "..."
        sha = vault.commit(f"worklog: {short} ({source})")
    return Logged(entry_id, draft, rel, sha)


def remove_entry(vault: Vault, day: date, entry_id: str) -> str | None:
    """Take a written entry off its day page; return the commit."""
    if not re.fullmatch(r"[a-z0-9]{4}", entry_id):
        raise ValueError("not an entry id")
    rel = day_path(day)
    path = _inside(vault, rel)
    with vault.lock():
        vault.commit_owner_edits()
        if not path.is_file() or path.is_symlink():
            raise KeyError(entry_id)
        lines = path.read_text(encoding="utf-8").split("\n")
        keep = [ln for ln in lines if not ln.rstrip().endswith(f"^w-{entry_id}")]
        if len(keep) == len(lines):
            raise KeyError(entry_id)
        path.write_text("\n".join(keep), encoding="utf-8")
        refresh_derived(vault, {rel}, date.today())
        return vault.commit(f"worklog: removed an entry of {day.isoformat()}")


# -- entries for the timeline ------------------------------------------------------


@dataclass
class Entry:
    kind: str  # note | edit | chat | capture | task | meeting | file | import | undo | approval | other
    at: datetime  # local time; a written entry with no time sorts at its day's end
    text: str  # with [[links]]
    pages: list[PageRef] = field(default_factory=list)
    timed: bool = True
    minutes: int | None = None
    id: str | None = None  # a written entry's id
    sha: str | None = None
    thread: str | None = None
    path: str | None = None  # the day page of a written entry

    def about(self, kind: str) -> list[str]:
        return [p.stem for p in self.pages if p.type == kind]

    def as_json(self, pages: Pages) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "day": self.at.date().isoformat(),
            "time": f"{self.at:%H:%M}" if self.timed else None,
            "at": self.at.isoformat(),
            "minutes": self.minutes,
            "id": self.id,
            "sha": self.sha,
            "thread": self.thread,
            "path": self.path,
            "parts": text_parts(self.text, pages),
            "text": _LINK_RE.sub(lambda x: x["a"] or x["t"], self.text),
            "people": self.about("person"),
            "initiatives": self.about("initiative"),
            "platforms": self.about("platform"),
            "communities": self.about("community"),
        }


def text_parts(text: str, pages: Pages) -> list[dict[str, str]]:
    """``text`` split into plain runs and links (with their page, if any)."""
    out: list[dict[str, str]] = []
    at = 0
    for m in _LINK_RE.finditer(text):
        if m.start() > at:
            out.append({"text": text[at : m.start()]})
        ref = pages.resolve(m["t"])
        part = {"text": m["a"] or m["t"]}
        if ref is not None:
            part.update(path=ref.path, type=ref.type)
        out.append(part)
        at = m.end()
    if at < len(text):
        out.append({"text": text[at:]})
    return out


def _local(dt: datetime) -> datetime:
    return dt.astimezone().replace(tzinfo=None) if dt.tzinfo else dt


def written_entries(vault: Vault, pages: Pages, start: date, end: date) -> list[Entry]:
    out: list[Entry] = []
    d = start
    while d <= end:
        rel = day_path(d)
        d_now = d
        d += timedelta(days=1)
        try:
            path = _inside(vault, rel)
        except ValueError:
            continue
        if not path.is_file():
            continue
        _, body = split_page(path.read_text(encoding="utf-8", errors="replace"))
        for line in body.split("\n"):
            m = _ENTRY_RE.match(line.rstrip())
            if not m:
                continue
            rest = m["rest"]
            entry_id = None
            im = _ID_LINE_RE.search(rest)
            if im:
                entry_id = im["id"]
                rest = rest[: im.start()]
            minutes = None
            sm = _SPENT_LINE_RE.search(rest)
            if sm:
                minutes = _minutes_from(sm["d"])
                rest = rest[: sm.start()] + rest[sm.end() :]
            rest = rest.strip()
            if not rest:
                continue
            timed = False
            at = datetime.combine(d_now, datetime.max.time()).replace(microsecond=0)
            if m["time"]:
                try:
                    hh, mm = (int(x) for x in m["time"].split(":"))
                    at = datetime(d_now.year, d_now.month, d_now.day, hh, mm)
                    timed = True
                except ValueError:
                    pass
            refs = []
            for lm in _LINK_RE.finditer(rest):
                r = pages.resolve(lm["t"])
                if r is not None and r.type in KINDS and r not in refs:
                    refs.append(r)
            out.append(
                Entry("note", at, rest, refs, timed, minutes, id=entry_id, path=rel)
            )
    return out


# -- activity entries --------------------------------------------------------------

# Threads Fathom starts on its own (schedules, the agenda, the email triage).
_AUTO_THREADS = ("routine-", "agenda-", "inbox-")
# What a thread started by a button in the web UI did, by its id's start.
_THREAD_LABELS = {
    "capture-filing-": "Had Fathom file the inbox notes",
    "draft-send-": "Sent a drafted reply",
    "file-summary-": "Had Fathom summarise a received file",
    "meeting-review-": "Had Fathom write up a meeting",
}
_SKIPPED_PAGES = {
    ACTIONS_FILE,
    "wiki/index.md",
    "wiki/log.md",
    "wiki/overview.md",
    "wiki/attention.md",
    "wiki/inbox.md",
}


def record_turn(
    home: Path,
    thread_id: str,
    text: str,
    outcome: str,
    commit: str | None,
    now: datetime | None = None,
    resumed: bool = False,
) -> None:
    """Note a chat turn the owner started or answered (for the worklog).
    Never raises."""
    try:
        line = {
            "ts": (now or datetime.now(UTC)).astimezone(UTC).isoformat(),
            "thread": thread_id,
            "request": " ".join(text.split())[:300],
            "outcome": outcome,
            "commit": commit,
        }
        if resumed:
            line["resumed"] = True
        path = Path(home) / TURNS_FILE
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(line, ensure_ascii=False) + "\n")
    except Exception as e:  # noqa: BLE001 - the worklog is a convenience
        log.warning("could not note the turn for the worklog: %s", e)


def _jsonl(path: Path) -> Iterable[dict[str, Any]]:
    if not path.is_file():
        return
    with path.open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if isinstance(item, dict):
                yield item


def _when(value: Any) -> datetime | None:
    try:
        return _local(datetime.fromisoformat(str(value)))
    except ValueError:
        return None


@dataclass
class _Commit:
    sha: str
    at: datetime
    subject: str
    paths: list[str]


def _commits(vault: Vault, start: date, end: date) -> list[_Commit]:
    since = datetime.combine(start, datetime.min.time()).astimezone().isoformat()
    until = (
        datetime.combine(end + timedelta(days=1), datetime.min.time())
        .astimezone()
        .isoformat()
    )
    try:
        p = subprocess.run(
            [
                "git", "-c", "core.quotePath=false", "log", f"--since={since}",
                f"--until={until}", "--no-renames", "--name-only", "-z",
                "--format=%x1e%H%x1f%aI%x1f%s",
            ],
            cwd=vault.root, capture_output=True, text=True, encoding="utf-8",
            errors="replace", check=False,
        )  # fmt: skip
    except OSError:
        return []
    if p.returncode != 0:
        return []
    out: list[_Commit] = []
    for rec in p.stdout.split("\x1e")[1:]:
        head, _, rest = rec.partition("\n")
        parts = head.rstrip("\0").split("\x1f")
        if len(parts) != 3:
            continue
        at = _when(parts[1])
        if at is None:
            continue
        paths = [f for f in rest.strip("\n").split("\0") if f.strip()]
        out.append(_Commit(parts[0], at, parts[2], [f.strip("\n") for f in paths]))
    return out


def _wiki_pages(paths: list[str]) -> list[str]:
    return [
        p
        for p in paths
        if p.startswith("wiki/")
        and p.endswith(".md")
        and p not in _SKIPPED_PAGES
        and not p.startswith(f"{WORKLOG_DIR}/")
        and not p.startswith("wiki/digests/")
    ]


def _named(pages: Pages, rels: list[str]) -> tuple[str, list[PageRef]]:
    """'[[A]], [[B]] and 2 more pages' and the people/initiatives/platforms
    those pages are about."""
    refs = [r for r in (pages.page(p) for p in rels) if r is not None]
    about: list[PageRef] = []
    for rel in rels:
        for r in pages.related(rel):
            if r not in about:
                about.append(r)
    shown = [page_link(r, pages) for r in refs[:MAX_LINKS]]
    more = len(refs) - len(shown)
    text = ", ".join(shown)
    if more > 0:
        text += f" and {more} more page{'s' if more > 1 else ''}"
    return text, about


def _merge(a: list[PageRef], b: list[PageRef]) -> list[PageRef]:
    return a + [r for r in b if r not in a]


def _commit_entry(c: _Commit, pages: Pages, actions: dict[str, Any]) -> Entry | None:
    s = c.subject
    rels = _wiki_pages(c.paths)
    if s.startswith(("worklog:", "digest:", "vault: init")) or s == "fathom: graph":
        return None
    if s == "owner edits" or s.startswith("owner edit:"):
        if not rels:
            return None
        named, about = _named(pages, rels)
        return Entry("edit", c.at, f"Edited {named}", about, sha=c.sha)
    if s.startswith("undo:"):
        return Entry("undo", c.at, "Undid: " + s[5:].strip(), [], sha=c.sha)
    if s.startswith("import:"):
        return Entry("import", c.at, "Imported " + s[7:].strip(), [], sha=c.sha)
    if not s.startswith("fathom: "):
        if not rels:
            return None
        named, about = _named(pages, rels)
        return Entry("other", c.at, f"{s} · changed {named}", about, sha=c.sha)
    rest = s[len("fathom: ") :]
    m = re.match(r"captured (to-do|note) \([^)]*\): (.*)$", rest)
    if m:
        linked = link_names(m[2], pages, unknown=False)
        return Entry(
            "capture",
            c.at,
            f"Captured a {m[1]}: {linked.text}",
            linked.pages,
            sha=c.sha,
        )
    m = re.match(r"action ([a-z0-9]{4})(?::? (.*))?$", rest)
    if m:
        it = actions.get(m[1])
        what = (m[2] or "").strip()
        verb = (
            "Ticked off"
            if what in ("done", "")
            else ("Reopened" if what == "reopened" else "Changed")
        )
        if it is None:
            return Entry("task", c.at, f"{verb} a to-do ({m[1]})", [], sha=c.sha)
        linked = link_names(it.text, pages, unknown=False)
        about = list(linked.pages)
        if it.owner:
            r = pages.resolve(it.owner)
            if r is not None and r.type == "person":
                about = _merge(about, [r])
        for kind, slugs in (
            ("initiative", it.initiatives),
            ("platform", it.platforms),
            ("community", it.communities),
        ):
            for slug in slugs:
                r = pages.by_stem(kind, slug)
                if r is not None:
                    about = _merge(about, [r])
        about = _merge(about, [r for r in pages.related(it.path) if r.type != "person"])
        extra = f" ({what})" if verb == "Changed" and what else ""
        return Entry("task", c.at, f"{verb}: {linked.text}{extra}", about, sha=c.sha)
    m = re.match(r"meeting capture (.*)$", rest)
    if m:
        about: list[PageRef] = []
        for p in c.paths:
            if p.startswith("raw/meetings/") and p.endswith(".capture.md"):
                fm = pages.front(p)
                for name in _as_list(fm.get("attendees")):
                    r = pages.resolve(name)
                    if r is not None and r.type in KINDS:
                        about = _merge(about, [r])
        linked = link_names(m[1], pages, unknown=False)
        return Entry(
            "meeting",
            c.at,
            f"Meeting: {linked.text}",
            _merge(about, linked.pages),
            sha=c.sha,
        )
    m = re.match(r"attached (.*)$", rest)
    if m:
        about: list[PageRef] = []
        for rel in rels:
            about = _merge(about, pages.related(rel))
        name = m[1].rsplit(" to ", 1)[0]
        text = f"Received {name}"
        where = [page_link(r, pages) for r in about if r.type != "person"]
        who = [page_link(r, pages) for r in about if r.type == "person"]
        if where:
            text += " for " + ", ".join(where)
        if who:
            text += " from " + ", ".join(who)
        return Entry("file", c.at, text, about, sha=c.sha)
    if rest.startswith("register system "):
        return Entry("other", c.at, f"Registered system {rest[16:]}", [], sha=c.sha)
    # a chat turn (Fathom's commit message is the request's first words)
    req = re.sub(r" \((paused|stopped|incomplete)\)$", "", rest)
    return _turn_entry(c.at, req, None, c.sha, rels, pages)


def _turn_entry(
    at: datetime,
    request: str,
    thread: str | None,
    sha: str | None,
    rels: list[str],
    pages: Pages,
    outcome: str | None = None,
) -> Entry:
    label = next(
        (v for k, v in _THREAD_LABELS.items() if thread and thread.startswith(k)), None
    )
    if label is None and request.startswith("ingest /vault/raw/imports/"):
        label = "Had Fathom read an imported note"
    if label is None:
        short = request if len(request) <= 160 else request[:157] + "..."
        linked = link_names(short, pages, unknown=False)
        text, about = f"Asked Fathom: {linked.text}", list(linked.pages)
    else:
        text, about = label, []
    if rels:
        named, more = _named(pages, rels)
        text += f" · changed {named}"
        about = _merge(about, more)
    if outcome == "waiting":
        text += " · waited for your answer"
    elif outcome == "stopped":
        text += " · stopped"
    elif outcome == "failed":
        text += " · did not finish"
    return Entry("chat", at, text, about, sha=sha, thread=thread)


def _audit_entries(home: Path, start: date, end: date, pages: Pages) -> list[Entry]:
    out: list[Entry] = []
    verbs = {
        "approved": "Approved",
        "edited": "Edited and approved",
        "rejected": "Rejected",
    }
    for item in _jsonl(Path(home) / AUDIT_FILE):
        if item.get("approver") != "owner":
            continue
        at = _when(item.get("ts"))
        if at is None or not (start <= at.date() <= end):
            continue
        verb = verbs.get(
            str(item.get("decision")),
            str(item.get("decision") or "Answered").capitalize(),
        )
        tool = str(item.get("tool") or "a tool")
        args = given if isinstance(given := item.get("args"), dict) else {}
        about = ""
        for k in ("subject", "title", "issue", "to", "name", "path", "url", "query"):
            v = args.get(k)
            if isinstance(v, (str, int)) and str(v).strip():
                about = " ".join(str(v).split())[:80]
                break
        source = str(item.get("source") or "")
        where = f" ({source})" if source and source not in ("core", "files") else ""
        linked = link_names(about, pages, unknown=False) if about else Linked("")
        text = f"{verb} {tool}{where}" + (f": {linked.text}" if about else "")
        out.append(Entry("approval", at, text, linked.pages))
    return out


@dataclass
class _Turn:
    at: datetime
    request: str
    thread: str
    outcome: str
    shas: list[str] = field(default_factory=list)
    resumed: bool = False


def _turn_entries(
    home: Path,
    start: date,
    end: date,
    by_sha: dict[str, _Commit],
    used: set[str],
    pages: Pages,
) -> list[Entry]:
    """One entry per chat turn the owner started; the turn's later commits
    (after an answer, the same day) go with it. Marks the commits ``used``."""
    turns: list[_Turn] = []
    last: dict[str, _Turn] = {}
    for t in _jsonl(home / TURNS_FILE):
        at = _when(t.get("ts"))
        if at is None:
            continue
        thread = str(t.get("thread") or "")
        sha = str(t.get("commit") or "") or None
        full = next((s for s in by_sha if sha and s.startswith(sha)), sha)
        if full:
            used.add(full)
        outcome = str(t.get("outcome") or "")
        prior = last.get(thread)
        if t.get("resumed") and prior is not None and prior.at.date() == at.date():
            if full:
                prior.shas.append(full)
            prior.outcome = outcome
            continue
        turn = _Turn(
            at, str(t.get("request") or ""), thread, outcome, [], bool(t.get("resumed"))
        )
        if full:
            turn.shas.append(full)
        turns.append(turn)
        last[thread] = turn
    out: list[Entry] = []
    for turn in turns:
        if not (start <= turn.at.date() <= end) or turn.thread.startswith(
            _AUTO_THREADS
        ):
            continue
        rels: list[str] = []
        for sha in turn.shas:
            c = by_sha.get(sha)
            for rel in _wiki_pages(c.paths) if c else []:
                if rel not in rels:
                    rels.append(rel)
        e = _turn_entry(
            turn.at,
            turn.request,
            turn.thread,
            turn.shas[0] if turn.shas else None,
            rels,
            pages,
            turn.outcome,
        )
        if turn.resumed:
            e.text = e.text.replace("Asked Fathom: ", "Answered Fathom about: ", 1)
        out.append(e)
    return out


def activity_entries(
    vault: Vault, home: Path | None, start: date, end: date, pages: Pages
) -> list[Entry]:
    commits = _commits(vault, start, end)
    by_sha = {c.sha: c for c in commits}
    used: set[str] = set()
    out: list[Entry] = []
    actions = {}
    try:
        actions = {it.id: it for it in scan_actions(vault)}
    except Exception as e:  # noqa: BLE001 - entries just say less
        log.debug("worklog: no to-dos read: %s", e)
    if home is not None:
        out += _turn_entries(Path(home), start, end, by_sha, used, pages)
        out += _audit_entries(Path(home), start, end, pages)
    for c in commits:
        if c.sha in used:
            continue
        e = _commit_entry(c, pages, actions)
        if e is not None:
            out.append(e)
    return out


# -- the whole log -----------------------------------------------------------------


@dataclass
class Filter:
    person: str | None = None  # page stems
    initiative: str | None = None
    platform: str | None = None
    community: str | None = None

    def keeps(self, e: Entry) -> bool:
        return (
            (self.person is None or self.person in e.about("person"))
            and (self.initiative is None or self.initiative in e.about("initiative"))
            and (self.platform is None or self.platform in e.about("platform"))
            and (self.community is None or self.community in e.about("community"))
        )


def worklog(
    vault: Vault,
    home: Path | None,
    start: date,
    end: date,
    flt: Filter | None = None,
    written: bool = True,
    activity: bool = True,
    pages: Pages | None = None,
) -> list[Entry]:
    """Entries from ``start`` to ``end`` (days, both included), oldest first."""
    if end < start:
        raise ValueError("the end comes before the start")
    if (end - start).days + 1 > MAX_DAYS:
        raise ValueError(f"at most {MAX_DAYS} days at a time")
    pages = pages or Pages(vault)
    entries: list[Entry] = []
    if written:
        entries += written_entries(vault, pages, start, end)
    if activity:
        entries += [
            e
            for e in activity_entries(vault, home, start, end, pages)
            if start <= e.at.date() <= end
        ]
    flt = flt or Filter()
    entries = [e for e in entries if flt.keeps(e)]
    entries.sort(key=lambda e: (e.at, e.kind != "note"))
    return entries


def day_totals(entries: list[Entry], start: date, end: date) -> list[dict[str, Any]]:
    out = []
    d = start
    while d <= end:
        mine = [e for e in entries if e.at.date() == d]
        out.append(
            {
                "day": d.isoformat(),
                "entries": len(mine),
                "written": sum(1 for e in mine if e.kind == "note"),
                "minutes": sum(e.minutes or 0 for e in mine),
            }
        )
        d += timedelta(days=1)
    return out
