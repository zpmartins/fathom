"""The gardener (F-029): a nightly tidy-up of the wiki, proposed, never applied.

Each run reads the vault, without a model, and proposes one **change set**:

- **index**: a page that ``wiki/index.md`` does not list gets a line under the
  heading for its folder (``## Initiatives``, ``## Concepts`` and so on; a
  missing heading is added at the end).
- **supersede**: two current facts (F-025 claim lines) that say the same
  thing with different figures and different as-of dates: the older one is
  struck through and points to the newer one (``(superseded by c-<id>)``).
- **schema**: the vault's ``AGENTS.md`` (the conventions every agent reads)
  grows with the vault: a page ``type`` in use that its frontmatter example
  does not list, and a ``wiki/`` folder in use that its layout does not show,
  are proposed as additions.
- **archive** (F-032, forgetting): a record nobody returns to (a meeting,
  source, analysis, digest or loose page) whose last date is older than
  ``gardener.archive_after_days``, with no open to-do and no link from a page
  touched since, gets ``archived: <day>`` in its frontmatter. Nothing is
  deleted or moved: an archived page stays in git, in its folder and in
  search, but ranks lower (F-031), is never added through links, and no
  longer counts as stale or orphaned in Wiki health. Removing the line
  brings it back.

What it cannot fix by itself goes in the set's ``notes``: facts that a newer
source may change, orphan pages and broken links, for the owner or the
librarian. The set is kept in ``<home>/gardener.json`` (0600); nothing in the
vault changes until the owner accepts it (``fathom garden accept``, or Waiting
for you in the web UI). Accepting applies every change, except the ones the
owner leaves out, in one commit; each change is re-applied to the page as it
is then, so an edit made meanwhile is kept, and a change that no longer
applies is skipped. A change that was turned down is remembered and never
proposed again (``fathom garden reset`` forgets them). A new run replaces a
set that is still waiting.
"""

from __future__ import annotations

import contextlib
import difflib
import fcntl
import json
import logging
import os
import re
import secrets
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Any

from fathom.core.blocks import strip_blocks
from fathom.core.claims import _EVIDENCE as EVIDENCE
from fathom.core.claims import Claim, ClaimsReport, check_claims, parse_claims
from fathom.core.health import (
    NO_ORPHAN,
    LinkReport,
    _working_tree,
    last_date,
    link_report,
)
from fathom.core.text import fold, split_page, wikilinks
from fathom.core.vault import Vault

log = logging.getLogger(__name__)

JOB_ID = "fathom:gardener"
NOTICE_NAME = "gardener"
STATE_FILE = "gardener.json"
INDEX = "wiki/index.md"
SCHEMA = "AGENTS.md"
MAX_CHANGES = 100  # per set; the rest waits for the next night
MAX_NOTES = 30
MAX_DECLINED = 1_000
MAX_HISTORY = 20
MAX_SUMMARY = 100
KINDS = ("index", "supersede", "schema", "archive")
# Index headings by wiki folder, as the vault template and the demo use them.
HEADINGS = {
    "initiatives": "Initiatives",
    "platforms": "Platforms",
    "communities": "Communities",
    "people": "People and orgs",
    "orgs": "People and orgs",
    "concepts": "Concepts",
    "sources": "Sources and analyses",
    "analyses": "Sources and analyses",
    "meetings": "Meetings",
    "systems": "Systems",
    "code": "Code",
    "digests": "Digests",
}
OTHER_HEADING = "Other pages"
_TYPE_LINE_RE = re.compile(
    r"^type: (?P<types>[a-z0-9-]+(?: \| [a-z0-9-]+)*)\s*$", re.MULTILINE
)
_FOLDER_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_TAIL_RE = re.compile(
    r"(?:[\s,;()]*(?:\[\[[^\]]*\]\]|📅 \d{4}-\d{2}-\d{2}))+[\s,;()]*$"
)
_ID_RE = re.compile(r"^g-[a-z0-9]{8}$")
# Folders of records that may be archived; subjects (people, initiatives,
# platforms, communities, concepts, systems, code, themes) never are.
ARCHIVE_FOLDERS = ("meetings", "sources", "analyses", "digests", "")
MAX_ARCHIVE = 20  # per set, oldest first
_OPEN_TODO_RE = re.compile(r"^\s*[-*] \[ \]", re.MULTILINE)
_FM_END_RE = re.compile(r"^---[ \t]*$", re.MULTILINE)


class GardenerError(ValueError):
    """A change set that cannot be answered (none waiting, a stale id)."""


@dataclass
class Change:
    key: str  # stable: what is proposed, so a declined one is never proposed again
    kind: str  # index | supersede | schema
    path: str  # vault-relative file it changes
    reason: str  # one line, for the owner
    op: dict[str, Any]  # what to do, re-applied to the page as it is on accept
    diff: str = ""  # unified diff against the page as it was when proposed


@dataclass
class ChangeSet:
    id: str
    created: str
    status: str = "pending"  # pending | accepted | rejected | replaced
    changes: list[Change] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    decided: str | None = None
    applied: list[str] = field(default_factory=list)  # keys
    skipped: list[str] = field(default_factory=list)  # keys left out or not applying
    commit: str | None = None
    more: int = 0  # changes held back by MAX_CHANGES

    def as_json(self) -> dict[str, Any]:
        return asdict(self)


# -- the proposals ------------------------------------------------------------


def _summary(fm: dict[str, Any], body: str) -> str:
    """One line for an index entry: a summary field, else the first prose line."""
    for key in ("summary", "description", "purpose", "goal"):
        value = fm.get(key)
        if isinstance(value, str) and value.strip():
            return _clip(value)
    for line in strip_blocks(body).splitlines():
        s = line.strip()
        if not s or s.startswith(("#", "-", "*", ">", "|", "<!--", "```", "![")):
            continue
        return _clip(s)
    title = fm.get("title")
    return _clip(str(title)) if title else ""


def _clip(text: str) -> str:
    text = " ".join(text.replace("[[", "").replace("]]", "").split())
    if len(text) <= MAX_SUMMARY:
        return text
    return text[: MAX_SUMMARY - 1].rstrip() + "…"


def _heading(path: str) -> str:
    parts = PurePosixPath(path).parts
    folder = parts[1] if len(parts) > 2 else ""
    return HEADINGS.get(folder, OTHER_HEADING)


def add_index_line(text: str, heading: str, line: str, stem: str) -> str | None:
    """``text`` with ``line`` under ``## heading`` (added if missing); ``None``
    when ``[[stem]]`` is already listed outside a generated block."""
    if re.search(
        r"\[\[" + re.escape(stem) + r"(?:[|#][^\]]*)?\]\]",
        strip_blocks(text),
        re.IGNORECASE,
    ):
        return None
    lines = text.split("\n")
    start = next(
        (
            i
            for i, s in enumerate(lines)
            if s.strip().casefold() == f"## {heading}".casefold()
        ),
        None,
    )
    if start is None:
        body = text.rstrip("\n")
        return f"{body}\n\n## {heading}\n\n{line}\n"
    end = next(
        (i for i in range(start + 1, len(lines)) if lines[i].startswith("#")),
        len(lines),
    )
    # after the section's last list line outside a generated block, else after
    # its heading
    at = start + 1
    in_block = False
    for i in range(start + 1, end):
        s = lines[i]
        if re.search(r"<!-- [A-Za-z0-9_-]+:start -->", s):
            in_block = True
        if not in_block and s.lstrip().startswith("- "):
            at = i + 1
        if re.search(r"<!-- [A-Za-z0-9_-]+:end -->", s):
            in_block = False
            at = i + 1
    if at == start + 1:  # no list yet: after the heading and a blank line
        j = start + 1
        while j < end and not lines[j].strip():
            j += 1
        lines[start + 1 : j] = ["", line] + ([""] if j < len(lines) else [])
    else:
        lines.insert(at, line)
    return "\n".join(lines)


def _index_changes(texts: dict[str, str], report: LinkReport) -> list[Change]:
    if INDEX not in texts:
        return []
    by_stem = {fold(PurePosixPath(p).stem): p for p in texts if p.startswith("wiki/")}
    out = []
    for stem in report.not_in_index:
        path = by_stem.get(fold(stem))
        if path is None:
            continue
        fm, body = split_page(texts[path])
        summary = _summary(fm, body)
        line = f"- [[{stem}]]" + (f": {summary}" if summary else "")
        heading = _heading(path)
        out.append(
            Change(
                key=f"index:{fold(stem)}",
                kind="index",
                path=INDEX,
                reason=f"[[{stem}]] is not in the index: list it under {heading}",
                op={"heading": heading, "line": line, "stem": stem},
            )
        )
    return out


def strike(line: str, newer: str) -> str | None:
    """The claim ``line`` struck through and pointing to ``c-<newer>``."""
    claim = parse_claim_line(line)
    if claim is None or not claim.current:
        return None
    m = re.match(
        r"^(?P<indent>[ \t]*)- (?P<body>.*?)\s+(?P<id>\^c-[a-z0-9]{4,12})\s*$", line
    )
    if not m:
        return None
    body = m["body"]
    tail = _TAIL_RE.search(body)
    fact, rest = (body[: tail.start()], body[tail.start() :]) if tail else (body, "")
    fact = fact.strip()
    if not fact:
        return None
    rest = rest.rstrip()
    return f"{m['indent']}- ~~{fact}~~{rest} (superseded by c-{newer}) {m['id']}"


def parse_claim_line(line: str) -> Claim | None:
    found = parse_claims(line)
    return found[0] if found else None


def _supersede_changes(report: ClaimsReport) -> list[Change]:
    out: list[Change] = []
    seen: set[str] = set()
    for f in report.findings:
        if f.kind != "conflict" or f.other is None:
            continue
        a, b = f.claim, f.other
        if a.as_of is None or b.as_of is None or a.as_of == b.as_of:
            continue
        old, new = (a, b) if a.as_of < b.as_of else (b, a)
        if old.id in seen or old.page.startswith(EVIDENCE):
            continue
        struck = strike(old.raw, new.id)
        if struck is None:
            continue
        seen.add(old.id)
        out.append(
            Change(
                key=f"supersede:{old.id}:{new.id}",
                kind="supersede",
                path=old.page,
                reason=(
                    f"c-{old.id} ({old.as_of.isoformat()}) on [[{old.stem}]] looks "  # pyright: ignore[reportOptionalMemberAccess] (both dated, checked above)
                    f"replaced by c-{new.id} ({new.as_of.isoformat()}) on "  # pyright: ignore[reportOptionalMemberAccess] (both dated, checked above)
                    f"[[{new.stem}]]: strike it through"
                ),
                op={"old": old.raw, "new": struck},
            )
        )
    return out


def _folder(path: str) -> str | None:
    parts = PurePosixPath(path).parts
    if len(parts) < 2 or parts[0] != "wiki":
        return None
    return parts[1] if len(parts) > 2 else ""


def is_archived(fm: dict[str, Any]) -> bool:
    return bool(fm.get("archived"))


def _archive_changes(
    texts: dict[str, str], today: date, after_days: int
) -> list[Change]:
    """Old records that no page touched since links to (oldest first)."""
    if after_days <= 0:
        return []
    cutoff = today - timedelta(days=after_days)
    pages = {p: split_page(t) for p, t in texts.items() if p.startswith("wiki/")}
    names: dict[str, str] = {}
    for p, (fm, _) in pages.items():
        stem = fold(PurePosixPath(p).stem)
        names[stem] = p
        if fm.get("title"):
            names.setdefault(fold(str(fm["title"]).strip()), p)
    old: dict[str, date] = {}
    for p, (fm, body) in pages.items():
        folder = _folder(p)
        if folder not in ARCHIVE_FOLDERS or is_archived(fm):
            continue
        if fold(PurePosixPath(p).stem) in NO_ORPHAN:
            continue
        last = last_date(fm)
        if last is None or last >= cutoff or _OPEN_TODO_RE.search(body):
            continue
        if fold(str(fm.get("status") or fm.get("phase") or "")) in ("active", "open"):
            continue
        old[p] = last
    if not old:
        return []
    # a link from a page that is still in use keeps a record alive
    alive: set[str] = set()
    for p, (fm, body) in pages.items():
        if p in old or p.startswith("wiki/themes/") or is_archived(fm):
            continue
        if fold(PurePosixPath(p).stem) in NO_ORPHAN:
            continue
        last = last_date(fm)
        if last is not None and last < cutoff:
            continue  # an old page of its own (undated pages count as in use)
        for target in wikilinks(strip_blocks(body)):
            hit = names.get(fold(target))
            if hit in old and hit != p:
                alive.add(hit)
    out = []
    for p, last in sorted(old.items(), key=lambda kv: (kv[1], kv[0])):
        if p in alive:
            continue
        stem = PurePosixPath(p).stem
        out.append(
            Change(
                key=f"archive:{p}",
                kind="archive",
                path=p,
                reason=(
                    f"[[{stem}]] was last dated {last.isoformat()} and nothing in "
                    "use links to it: archive it"
                ),
                op={"day": today.isoformat()},
            )
        )
        if len(out) >= MAX_ARCHIVE:
            break
    return out


def mark_archived(text: str, day: str) -> str | None:
    """``text`` with ``archived: <day>`` added to its frontmatter, or ``None``
    when it has none or is archived already."""
    if not text.startswith("---"):
        return None
    first = text.find("\n")
    if first < 0:
        return None
    end = _FM_END_RE.search(text, first + 1)
    if end is None:
        return None
    fm = text[first + 1 : end.start()]
    if re.search(r"^archived:", fm, re.MULTILINE):
        return None
    if fm and not fm.endswith("\n"):
        fm += "\n"
    return text[: first + 1] + fm + f"archived: {day}\n" + text[end.start() :]


def _schema_changes(root: Path, texts: dict[str, str]) -> list[Change]:
    try:
        schema = (root / SCHEMA).read_text(encoding="utf-8")
    except OSError:
        return []
    out: list[Change] = []
    m = _TYPE_LINE_RE.search(schema)
    if m:
        listed = set(m["types"].split(" | "))
        used: dict[str, int] = {}
        for path, text in texts.items():
            t = split_page(text)[0].get("type")
            if isinstance(t, str) and re.fullmatch(r"[a-z0-9-]{1,40}", t):
                used[t] = used.get(t, 0) + 1
        for t, n in sorted(used.items()):
            if t not in listed:
                out.append(
                    Change(
                        key=f"schema:type:{t}",
                        kind="schema",
                        path=SCHEMA,
                        reason=(
                            f"type: {t} is on {n} page{'s' if n != 1 else ''} but "
                            "AGENTS.md does not list it"
                        ),
                        op={"type": t},
                    )
                )
    if _layout_anchor(schema) is not None:
        folders: dict[str, int] = {}
        for path in texts:
            parts = PurePosixPath(path).parts
            if len(parts) > 2 and parts[0] == "wiki" and _FOLDER_RE.match(parts[1]):
                folders[parts[1]] = folders.get(parts[1], 0) + 1
        for name, n in sorted(folders.items()):
            if re.search(r"\b" + re.escape(name) + r"/", schema):
                continue  # shown (``people/ orgs/`` counts both)
            out.append(
                Change(
                    key=f"schema:folder:{name}",
                    kind="schema",
                    path=SCHEMA,
                    reason=(
                        f"wiki/{name}/ holds {n} page{'s' if n != 1 else ''} but "
                        "the layout in AGENTS.md does not show it"
                    ),
                    op={"folder": name, "pages": n},
                )
            )
    return out


def _layout_anchor(schema: str) -> int | None:
    """Index of the layout line that follows the ``wiki/`` folders (``graph/``)."""
    lines = schema.split("\n")
    for i, s in enumerate(lines):
        if s.startswith("graph/"):
            return i
    return None


def add_type(text: str, name: str) -> str | None:
    m = _TYPE_LINE_RE.search(text)
    if m is None or name in m["types"].split(" | "):
        return None
    return text[: m.end("types")] + f" | {name}" + text[m.end("types") :]


def add_folder(text: str, name: str, pages: int) -> str | None:
    if re.search(r"\b" + re.escape(name) + r"/", text):
        return None
    lines = text.split("\n")
    at = _layout_anchor(text)
    if at is None:
        return None
    # line the description up with the layout line above
    above = re.match(r"^(\s+\S+\s+)\S", lines[at - 1]) if at else None
    width = max(len(above[1]) if above else 23, len(name) + 4) - 2
    what = (
        f"{pages} page{'s' if pages != 1 else ''} (added by the gardener; describe it)"
    )
    entry = f"  {name + '/':<{width}}{what}"
    lines.insert(at, entry)
    return "\n".join(lines)


def apply_change(text: str, c: Change) -> str | None:
    """``text`` with ``c`` applied, or ``None`` when it no longer applies."""
    op = c.op
    if c.kind == "index":
        return add_index_line(text, op["heading"], op["line"], op["stem"])
    if c.kind == "supersede":
        lines = text.split("\n")
        hits = [i for i, s in enumerate(lines) if s.rstrip("\r") == op["old"]]
        if len(hits) != 1:
            return None
        lines[hits[0]] = op["new"]
        return "\n".join(lines)
    if c.kind == "schema":
        if "type" in op:
            return add_type(text, op["type"])
        if "folder" in op:
            return add_folder(text, op["folder"], int(op.get("pages") or 0))
    if c.kind == "archive":
        return mark_archived(text, str(op["day"]))
    return None


def _notes(report: ClaimsReport, links: LinkReport) -> list[str]:
    notes = [
        f"Revise c-{f.claim.id} on [[{f.claim.stem}]]: {f.note}"
        for f in report.findings
        if f.kind == "newer-source"
    ]
    notes += [f"[[{s}]] has no page linking to it" for s in links.orphans]
    notes += [f"[[{t}]] on [[{s}]] links to no page" for t, s in links.broken]
    return notes


def propose(
    vault: Vault,
    today: date | None = None,
    declined: set[str] | None = None,
    archive_after_days: int = 0,
) -> ChangeSet:
    """The change set for the vault as it is now (nothing is written).
    ``archive_after_days`` 0 proposes no archiving."""
    today = today or date.today()
    declined = declined or set()
    texts, raw = _working_tree(vault)
    root = vault.root
    with contextlib.suppress(OSError):
        texts[SCHEMA] = (root / SCHEMA).read_text(encoding="utf-8")
    wiki = {p: t for p, t in texts.items() if p != SCHEMA}
    links = link_report(wiki, {fold(PurePosixPath(p).stem) for p in raw})
    claims = check_claims(wiki, {PurePosixPath(p).name for p in raw}, today)
    # the few, weightier changes first; index lines fill the rest of the set
    found = (
        _supersede_changes(claims)
        + _schema_changes(root, wiki)
        + _archive_changes(wiki, today, archive_after_days)
        + _index_changes(wiki, links)
    )
    # a page about to be archived needs no index line
    archiving = {fold(PurePosixPath(c.path).stem) for c in found if c.kind == "archive"}
    found = [
        c
        for c in found
        if c.key not in declined
        and not (c.kind == "index" and fold(str(c.op.get("stem", ""))) in archiving)
    ]
    kept, more = found[:MAX_CHANGES], max(0, len(found) - MAX_CHANGES)
    # Diffs, with the changes to one file applied in order, as accept will.
    current = {p: texts.get(p, "") for p in {c.path for c in kept}}
    applies: list[Change] = []
    for c in kept:
        before = current[c.path]
        after = apply_change(before, c)
        if after is None or after == before:
            continue
        c.diff = _diff(c.path, before, after)
        current[c.path] = after
        applies.append(c)
    notes = _notes(claims, links)
    return ChangeSet(
        id="g-" + secrets.token_hex(4),
        created=datetime.now(UTC).isoformat(timespec="seconds"),
        changes=applies,
        notes=notes[:MAX_NOTES],
        more=more,
    )


def _diff(path: str, before: str, after: str) -> str:
    lines = difflib.unified_diff(
        before.splitlines(), after.splitlines(), path, path, n=1, lineterm=""
    )
    return "\n".join(list(lines)[2:])  # without the file header lines


# -- the stored set -----------------------------------------------------------


@contextlib.contextmanager
def _locked(home: Path) -> Iterator[Path]:
    home = Path(home)
    home.mkdir(parents=True, exist_ok=True)
    fd = os.open(home / (STATE_FILE + ".lock"), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield home / STATE_FILE
    finally:
        os.close(fd)


def _set(d: dict[str, Any]) -> ChangeSet:
    changes = [Change(**c) for c in d.pop("changes", [])]
    return ChangeSet(changes=changes, **d)


def _load(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    state: dict[str, Any] = {"current": None, "declined": [], "history": []}
    with contextlib.suppress(TypeError, KeyError, AttributeError):
        if isinstance(data.get("current"), dict):
            state["current"] = _set(dict(data["current"]))
    declined = data.get("declined")
    if isinstance(declined, list):
        state["declined"] = [k for k in declined if isinstance(k, str)]
    history = data.get("history")
    if isinstance(history, list):
        state["history"] = [h for h in history if isinstance(h, dict)]
    return state


def _save(path: Path, state: dict[str, Any]) -> None:
    out = dict(state)
    cur = out.get("current")
    out["current"] = cur.as_json() if isinstance(cur, ChangeSet) else None
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def _history_entry(s: ChangeSet) -> dict[str, Any]:
    return {
        "id": s.id,
        "created": s.created,
        "status": s.status,
        "decided": s.decided,
        "changes": len(s.changes),
        "applied": len(s.applied),
        "commit": s.commit,
    }


def current(home: Path) -> ChangeSet | None:
    """The set waiting for the owner, if any."""
    with _locked(home) as path:
        s = _load(path)["current"]
    return s if s is not None and s.status == "pending" else None


def state(home: Path) -> dict[str, Any]:
    with _locked(home) as path:
        st = _load(path)
    cur = st["current"]
    return {
        "current": cur.as_json()
        if cur is not None and cur.status == "pending"
        else None,
        "declined": len(st["declined"]),
        "history": st["history"],
    }


def run(
    home: Path,
    vault: Vault,
    today: date | None = None,
    archive_after_days: int = 0,
) -> ChangeSet:
    """Propose a fresh set; it replaces one still waiting. Returns the new set
    (which may hold no changes: then nothing waits for the owner)."""
    with _locked(home) as path:
        st = _load(path)
        s = propose(vault, today, set(st["declined"]), archive_after_days)
        old = st["current"]
        if old is not None and old.status == "pending":
            old.status = "replaced"
            old.decided = datetime.now(UTC).isoformat(timespec="seconds")
            st["history"] = ([_history_entry(old)] + st["history"])[:MAX_HISTORY]
        st["current"] = s if s.changes else None
        _save(path, st)
    return s


def reset(home: Path) -> int:
    """Forget the declined changes; returns how many there were."""
    with _locked(home) as path:
        st = _load(path)
        n = len(st["declined"])
        st["declined"] = []
        _save(path, st)
    return n


def _safe_path(rel: str) -> bool:
    """Only ``AGENTS.md`` and pages under ``wiki/`` are ever written."""
    parts = PurePosixPath(rel).parts
    if rel == SCHEMA:
        return True
    return (
        len(parts) > 1
        and parts[0] == "wiki"
        and ".." not in parts
        and rel.endswith(".md")
        and not rel.startswith("/")
    )


def _busy() -> None:
    from fathom.core.worklog import VaultBusy

    raise VaultBusy("Fathom is busy with a turn; try again in a minute")


def answer(
    home: Path,
    vault: Vault,
    set_id: str,
    accept: bool,
    skip: list[str] | None = None,
    today: date | None = None,
) -> ChangeSet:
    """Accept (``skip`` leaves changes out) or reject the waiting set.

    Accepting writes every change that still applies and commits once. Left
    out and rejected changes are remembered and not proposed again.
    ``GardenerError`` when ``set_id`` is not the waiting set; ``VaultBusy``
    when a turn holds the vault (the set keeps waiting).
    """
    from fathom.core.derived import refresh_derived

    if not _ID_RE.match(set_id or ""):
        raise GardenerError(f"no change set '{set_id}'")
    skip_keys = set(skip or [])
    with _locked(home) as path:
        st = _load(path)
        s = st["current"]
        if s is None or s.id != set_id:
            raise GardenerError(f"no change set '{set_id}' is waiting")
        if s.status != "pending":
            raise GardenerError(f"change set '{set_id}' was already {s.status}")
        now = datetime.now(UTC).isoformat(timespec="seconds")
        declined = list(st["declined"])
        if not accept:
            s.status = "rejected"
            s.skipped = [c.key for c in s.changes]
            declined += s.skipped
        else:
            with vault.lock(on_wait=_busy):
                vault.commit_owner_edits()
                texts: dict[str, str] = {}
                for c in s.changes:
                    if not _safe_path(c.path):
                        s.skipped.append(c.key)
                        continue
                    if c.key in skip_keys:
                        s.skipped.append(c.key)
                        declined.append(c.key)
                        continue
                    if c.path not in texts:
                        p = vault.root / c.path
                        if p.is_symlink():
                            s.skipped.append(c.key)
                            continue
                        try:
                            texts[c.path] = p.read_text(encoding="utf-8")
                        except OSError:
                            s.skipped.append(c.key)
                            continue
                    after = apply_change(texts[c.path], c)
                    if after is None:
                        s.skipped.append(c.key)
                        continue
                    texts[c.path] = after
                    s.applied.append(c.key)
                changed = set()
                for rel, text in texts.items():
                    p = vault.root / rel
                    if p.read_text(encoding="utf-8") != text:
                        p.write_text(text, encoding="utf-8")
                        changed.add(rel)
                if changed:
                    day = today or date.today()
                    refresh_derived(vault, changed, day)
                    kinds = sorted({c.kind for c in s.changes if c.key in s.applied})
                    vault.append_log(
                        "garden",
                        f"{len(s.applied)} change{'s' if len(s.applied) != 1 else ''}",
                        "\n".join(
                            f"- {c.reason}" for c in s.changes if c.key in s.applied
                        ),
                        today=day,
                    )
                    s.commit = vault.commit(
                        f"fathom: gardener, {len(s.applied)} changes ({', '.join(kinds)})"
                    )
            s.status = "accepted"
        s.decided = now
        st["declined"] = list(dict.fromkeys(declined))[-MAX_DECLINED:]
        st["history"] = ([_history_entry(s)] + st["history"])[:MAX_HISTORY]
        st["current"] = None
        _save(path, st)
    return s


# -- the schedule ---------------------------------------------------------------


def wanted_schedule(cfg: Any) -> str | None:
    gc = getattr(cfg, "gardener", None)
    if gc is None or not gc.enabled or not gc.schedule:
        return None
    return gc.schedule


def archive_days(cfg: Any) -> int:
    """Days after which an unused record is proposed for the archive (0: off)."""
    gc = getattr(cfg, "gardener", None)
    return int(getattr(gc, "archive_after_days", 0) or 0)


def summary_line(s: ChangeSet) -> str:
    counts = {k: sum(1 for c in s.changes if c.kind == k) for k in KINDS}
    words = {
        "index": "index lines",
        "supersede": "older facts",
        "schema": "AGENTS.md",
        "archive": "pages to archive",
    }
    parts = [f"{n} {words[k]}" for k, n in counts.items() if n]
    return ", ".join(parts) or "nothing to change"


def scheduled_run(home: Path) -> None:
    """What the scheduler runs: propose a set and say so. Never raises."""
    from fathom.core import notify
    from fathom.core.config import load_config

    home = Path(home)
    try:
        cfg = load_config(home)
        s = run(home, Vault(cfg.vault), archive_after_days=archive_days(cfg))
    except Exception as e:  # noqa: BLE001 - a schedule must not crash serve
        log.warning("gardener failed: %s", e)
        return
    if s.changes and cfg.gardener.notify:
        notify.send(
            home,
            NOTICE_NAME,
            "gardener",
            force=True,
            text=f"the gardener proposes {len(s.changes)} changes ({summary_line(s)}).",
        )
