"""Wiki health (F-024): how well the compiled wiki is kept, measured without a model.

Six measures, each a share from 0 to 1 where higher is better:

- **citations**: subject pages that cite a source. A page cites one when its
  ``sources`` field is set, or when its own text (outside generated blocks)
  links to a source page, a meeting page or a file in ``raw/``. Source and
  meeting pages are records themselves and are not counted.
- **linked**: pages that some other page links to (not orphans).
- **indexed**: pages listed in ``wiki/index.md``.
- **links**: links that resolve to a page (or to a raw source).
- **fresh**: status pages (initiatives, platforms and communities that are not
  closed), concepts and analyses whose last date (``updated``,
  ``status_date``, ``created`` or ``date``) is within ``STALE_DAYS``.
- **facts**: current claim lines (F-025, ``core/claims.py``) that link a
  source and carry an as-of date. A wiki with no claim lines leaves it out.

The score is the mean of the measures that have something to count, as a
percentage. Orphans, pages missing from the
index and broken links follow the same rules as ``lint_scan``, which reads them
from here. The history is read back from the vault's git history, as the
progress dashboards are: one point per week, from the last commit of that
week's last day. Nothing is written.
"""

from __future__ import annotations

import subprocess
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Any

from fathom.core.blocks import strip_blocks
from fathom.core.text import fold, split_page, wikilinks
from fathom.core.vault import Vault
from fathom.core.worklog import WORKLOG_DIR

STALE_DAYS = 90
MAX_WEEKS = 52
MAX_LISTED = 50  # per list in a report
# Wiki-root pages that are catalogues or generated views, never orphans.
NO_ORPHAN = {"index", "log", "overview", "actions", "inbox", "attention"}
# Folders whose pages are records (evidence themselves), digests or settings,
# not compiled subjects that need a source.
_NOT_SUBJECTS = (
    "sources",
    "meetings",
    "digests",
    "systems",
    "code",
    "themes",
    WORKLOG_DIR.split("/", 1)[1],
)
# Pages that are records of what arrived: sources, meetings and the pages read
# from a repository (F-026).
_EVIDENCE = ("wiki/sources/", "wiki/meetings/", "wiki/code/")
_STALE_FOLDERS = ("initiatives", "platforms", "communities", "concepts", "analyses")
_DATE_FIELDS = ("updated", "status_date", "created", "date")

MEASURES: tuple[tuple[str, str], ...] = (
    ("citations", "Pages that cite a source"),
    ("linked", "Pages linked from another page"),
    ("indexed", "Pages listed in the index"),
    ("links", "Links that resolve"),
    ("fresh", f"Status pages and concepts updated in the last {STALE_DAYS} days"),
    ("facts", "Facts with a source and a date"),
)


@dataclass
class LinkReport:
    """The structural findings ``lint_scan`` reports (stems, as written)."""

    orphans: list[str]
    not_in_index: list[str]
    broken: list[tuple[str, str]]  # (target, page stem it is on)
    checked: int  # pages that can be an orphan or missing from the index
    links: int  # links seen, broken ones included
    broken_links: int  # links seen that resolve to nothing


def link_report(texts: Mapping[str, str], raw_stems: Iterable[str]) -> LinkReport:
    """Orphans, pages not in the index and broken links of ``wiki/`` pages.

    ``texts`` maps vault-relative paths (``wiki/...md``) to page text. A link
    may name a raw source by its stem. Worklog day pages are found by date,
    so they are never orphans and need no index line. Module pages of a
    repository (``wiki/code/<repo>/``, F-026) are listed on their repository
    page, so they need no index line either.
    """
    paths = sorted(p for p in texts if p.startswith("wiki/") and p.endswith(".md"))
    stems = {fold(PurePosixPath(p).stem): PurePosixPath(p).stem for p in paths}
    # A link names a page by its file name or by its title, as the graph reads it.
    names = {k: k for k in stems}
    for p in paths:
        title = split_page(texts[p])[0].get("title")
        if title:
            names.setdefault(fold(str(title).strip()), fold(PurePosixPath(p).stem))
    raw = {fold(s) for s in raw_stems}
    inbound: set[str] = set()
    index_links: set[str] = set()
    broken: set[tuple[str, str]] = set()
    seen = missing = 0
    for p in paths:
        stem = PurePosixPath(p).stem
        is_index = p == "wiki/index.md"
        for target in wikilinks(texts[p]):
            seen += 1
            key = names.get(fold(target))
            if key is not None:
                # a theme page (F-030) lists pages; it does not make them linked
                if key != fold(stem) and not p.startswith("wiki/themes/"):
                    inbound.add(key)
                if is_index:
                    index_links.add(key)
            elif fold(target) not in raw:
                missing += 1
                broken.add((target, stem))
    dated = {
        fold(PurePosixPath(p).stem) for p in paths if p.startswith(WORKLOG_DIR + "/")
    }
    modules = {
        fold(PurePosixPath(p).stem)
        for p in paths
        if p.startswith("wiki/code/")
        and split_page(texts[p])[0].get("type") in ("module", "code-analysis")
    }
    checked = [
        s
        for s in sorted(stems.values(), key=str.casefold)
        if fold(s) not in NO_ORPHAN and fold(s) not in dated
    ]
    # an archived page (F-032) is expected to have nothing linking to it
    archived = {
        fold(PurePosixPath(p).stem)
        for p in paths
        if split_page(texts[p])[0].get("archived")
    }
    return LinkReport(
        orphans=[
            s for s in checked if fold(s) not in inbound and fold(s) not in archived
        ],
        not_in_index=[
            s for s in checked if fold(s) not in index_links and fold(s) not in modules
        ],
        broken=sorted(broken, key=lambda b: (b[1].casefold(), b[0].casefold())),
        checked=len(checked),
        links=seen,
        broken_links=missing,
    )


def _folder(path: str) -> str:
    parts = PurePosixPath(path).parts
    return parts[1] if len(parts) > 2 else ""


def _is_subject(path: str) -> bool:
    folder = _folder(path)
    return bool(folder) and folder not in _NOT_SUBJECTS


def _values(value: Any) -> list[Any]:
    if value is None or value == "" or value == []:
        return []
    return value if isinstance(value, list) else [value]


def _cites(fm: dict[str, Any], body: str, evidence: set[str], raw: set[str]) -> bool:
    if _values(fm.get("sources")):
        return True
    for target in wikilinks(strip_blocks(body)):
        key = fold(target)
        if key in evidence or key in raw:
            return True
    return False


def as_day(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value.strip()[:10])
        except ValueError:
            return None
    return None


def last_date(fm: dict[str, Any]) -> date | None:
    """The newest of a page's ``updated``, ``status_date``, ``created`` and ``date``."""
    days = [d for d in (as_day(fm.get(k)) for k in _DATE_FIELDS) if d is not None]
    return max(days) if days else None


@dataclass
class Health:
    day: date
    shares: dict[str, tuple[int, int]]  # measure -> (good, total)
    by_folder: dict[str, tuple[int, int]]  # folder -> (citing, subject pages)
    uncited: list[str]
    stale: list[tuple[str, str]]  # (page stem, last date)
    links: LinkReport
    pages: int
    history: list[dict[str, Any]] = field(default_factory=list)
    facts: list[Any] = field(default_factory=list)  # claims.Finding, worst first

    def percent(self, key: str) -> int | None:
        good, total = self.shares[key]
        return round(100 * good / total) if total else None

    @property
    def score(self) -> int | None:
        parts = [self.shares[k] for k, _ in MEASURES if self.shares[k][1]]
        if not parts:
            return None
        return round(100 * sum(g / t for g, t in parts) / len(parts))

    def as_json(self) -> dict[str, Any]:
        return {
            "date": self.day.isoformat(),
            "score": self.score,
            "pages": self.pages,
            "stale_days": STALE_DAYS,
            "measures": [
                {
                    "key": k,
                    "label": label,
                    "good": self.shares[k][0],
                    "total": self.shares[k][1],
                    "percent": self.percent(k),
                }
                for k, label in MEASURES
            ],
            "by_folder": [
                {"folder": f, "citing": c, "total": t}
                for f, (c, t) in sorted(self.by_folder.items())
            ],
            "uncited": self.uncited[:MAX_LISTED],
            "stale": [{"page": p, "last": d} for p, d in self.stale[:MAX_LISTED]],
            "orphans": self.links.orphans[:MAX_LISTED],
            "not_in_index": self.links.not_in_index[:MAX_LISTED],
            "broken": [
                {"target": t, "page": p} for t, p in self.links.broken[:MAX_LISTED]
            ],
            "more": {
                "uncited": max(0, len(self.uncited) - MAX_LISTED),
                "stale": max(0, len(self.stale) - MAX_LISTED),
                "orphans": max(0, len(self.links.orphans) - MAX_LISTED),
                "not_in_index": max(0, len(self.links.not_in_index) - MAX_LISTED),
                "broken": max(0, len(self.links.broken) - MAX_LISTED),
                "facts": max(0, len(self.facts) - MAX_LISTED),
            },
            "facts": [f.as_json() for f in self.facts[:MAX_LISTED]],
            "history": self.history,
        }


def measure(texts: Mapping[str, str], raw_paths: Iterable[str], today: date) -> Health:
    """Health of the wiki in ``texts`` (vault-relative path -> text) on ``today``."""
    from fathom.core.claims import check_claims  # claims imports this module

    raw_paths = list(raw_paths)
    raw = {fold(PurePosixPath(p).stem) for p in raw_paths if p.endswith(".md")}
    links = link_report(texts, raw)
    pages = sorted(p for p in texts if p.startswith("wiki/") and p.endswith(".md"))
    evidence: set[str] = set()
    for p in pages:
        if p.startswith(_EVIDENCE):
            evidence.add(fold(PurePosixPath(p).stem))
            title = split_page(texts[p])[0].get("title")
            if title:
                evidence.add(fold(str(title).strip()))
    by_folder: dict[str, list[int]] = {}
    uncited: list[str] = []
    stale: list[tuple[str, str]] = []
    fresh_total = 0
    cutoff = today - timedelta(days=STALE_DAYS)
    for p in pages:
        if not _is_subject(p):
            continue
        fm, body = split_page(texts[p])
        stem = PurePosixPath(p).stem
        folder = _folder(p)
        counts = by_folder.setdefault(folder, [0, 0])
        counts[1] += 1
        if _cites(fm, body, evidence, raw):
            counts[0] += 1
        else:
            uncited.append(stem)
        if (
            folder in _STALE_FOLDERS
            and fold(str(fm.get("phase") or "")) != "closed"
            and not fm.get("archived")  # F-032: put away on purpose
        ):
            last = last_date(fm)
            if last is not None:
                fresh_total += 1
                if last < cutoff:
                    stale.append((stem, last.isoformat()))
    subjects = sum(t for _, t in by_folder.values())
    citing = sum(c for c, _ in by_folder.values())
    checked = check_claims(
        {p: texts[p] for p in pages},
        {PurePosixPath(p).name for p in raw_paths},
        today,
    )
    facts = checked.findings
    current = sum(1 for c in checked.claims if c.current)
    unsure = {
        (f.claim.page, f.claim.id) for f in facts if f.kind in ("no-source", "no-date")
    }
    shares = {
        "citations": (citing, subjects),
        "linked": (links.checked - len(links.orphans), links.checked),
        "indexed": (links.checked - len(links.not_in_index), links.checked),
        "links": (links.links - links.broken_links, links.links),
        "fresh": (fresh_total - len(stale), fresh_total),
        "facts": (current - len(unsure), current),
    }
    stale.sort(key=lambda s: (s[1], s[0].casefold()))
    return Health(
        day=today,
        shares=shares,
        by_folder={f: (c, t) for f, (c, t) in by_folder.items()},
        uncited=sorted(uncited, key=str.casefold),
        stale=stale,
        links=links,
        pages=len(pages),
        facts=facts,
    )


def _working_tree(vault: Vault) -> tuple[dict[str, str], list[str]]:
    root = vault.root
    texts: dict[str, str] = {}
    wiki = root / "wiki"
    if wiki.is_dir():
        for f in sorted(wiki.rglob("*.md")):
            try:
                texts[f.relative_to(root).as_posix()] = f.read_text(
                    encoding="utf-8", errors="replace"
                )
            except OSError:
                continue
    raw_dir = root / "raw"
    raw = (
        [f.relative_to(root).as_posix() for f in raw_dir.rglob("*") if f.is_file()]
        if raw_dir.is_dir()
        else []
    )
    return texts, raw


def _git(root: Path, *args: str, stdin: bytes | None = None) -> tuple[int, bytes]:
    try:
        p = subprocess.run(
            ["git", "-c", "core.quotePath=false", *args],
            cwd=root,
            input=stdin,
            capture_output=True,
            check=False,
        )
    except OSError:
        return 1, b""
    return p.returncode, p.stdout


def _commit_by(root: Path, day: date) -> str | None:
    """The last commit made on or before ``day`` (local time)."""
    end = datetime(day.year, day.month, day.day) + timedelta(days=1)
    code, out = _git(
        root, "rev-list", "-1", f"--before={end.astimezone().isoformat()}", "HEAD"
    )
    sha = out.decode().strip()
    return sha if code == 0 and sha else None


def _tree_at(root: Path, sha: str) -> tuple[dict[str, str], list[str]]:
    code, out = _git(root, "ls-tree", "-r", "-z", sha, "--", "wiki", "raw")
    if code != 0:
        return {}, []
    blobs: list[tuple[str, str]] = []
    raw: list[str] = []
    for entry in out.decode("utf-8", errors="replace").split("\0"):
        if not entry or "\t" not in entry:
            continue
        meta, path = entry.split("\t", 1)
        kind, obj = meta.split()[1:3]
        if kind != "blob":
            continue
        if path.startswith("raw/"):
            raw.append(path)
        elif path.endswith(".md"):
            blobs.append((path, obj))
    if not blobs:
        return {}, raw
    code, out = _git(
        root,
        "cat-file",
        "--batch",
        stdin="".join(f"{obj}\n" for _, obj in blobs).encode(),
    )
    texts: dict[str, str] = {}
    if code != 0:
        return texts, raw
    pos = 0
    for path, _obj in blobs:
        nl = out.index(b"\n", pos)
        header = out[pos:nl].split()
        pos = nl + 1
        if len(header) < 3 or header[1] != b"blob":
            continue
        size = int(header[2])
        texts[path] = out[pos : pos + size].decode("utf-8", errors="replace")
        pos += size + 1  # the newline after each object
    return texts, raw


def _point(h: Health) -> dict[str, Any]:
    point: dict[str, Any] = {"date": h.day.isoformat(), "score": h.score}
    for k, _ in MEASURES:
        point[k] = h.percent(k)
    return point


def wiki_health(vault: Vault, weeks: int = 8, today: date | None = None) -> Health:
    """The wiki's health now, with one history point per week for ``weeks`` weeks.

    The current point reads the working tree, so an edit not yet committed
    counts at once. Earlier points read the last commit of each week's last
    day; weeks before the first commit are left out.
    """
    today = today or date.today()
    weeks = max(0, min(int(weeks), MAX_WEEKS))
    texts, raw = _working_tree(vault)
    now = measure(texts, raw, today)
    history: list[dict[str, Any]] = []
    trees: dict[str, tuple[dict[str, str], list[str]]] = {}
    for back in range(weeks, 0, -1):
        day = today - timedelta(days=7 * back)
        sha = _commit_by(vault.root, day)
        if sha is None:
            continue
        if sha not in trees:  # a week with no commit reads the same tree again
            trees[sha] = _tree_at(vault.root, sha)
        past_texts, past_raw = trees[sha]
        # measured on that week's day: freshness depends on the date
        history.append(_point(measure(past_texts, past_raw, day)))
    history.append(_point(now))
    now.history = history
    return now


def render(h: Health) -> str:
    """The health report as plain text, for the CLI."""
    lines = [
        f"Wiki health on {h.day.isoformat()}: {h.score if h.score is not None else '-'}/100"
    ]
    for k, label in MEASURES:
        good, total = h.shares[k]
        pct = h.percent(k)
        shown = f"{pct}%" if pct is not None else "-"
        lines.append(f"  {label}: {shown} ({good} of {total})")
    if h.by_folder:
        lines.append("Citations by folder:")
        for f, (c, t) in sorted(h.by_folder.items()):
            lines.append(f"  {f}: {c} of {t}")

    def listing(title: str, items: list[str]) -> None:
        if not items:
            return
        lines.append(f"{title} ({len(items)}):")
        lines.extend(f"  - {i}" for i in items[:MAX_LISTED])
        if len(items) > MAX_LISTED:
            lines.append(f"  ... and {len(items) - MAX_LISTED} more")

    listing("Pages with no source", h.uncited)
    listing(
        f"Not updated in {STALE_DAYS} days", [f"{p} (last {d})" for p, d in h.stale]
    )
    listing("Orphans", h.links.orphans)
    listing("Not in the index", h.links.not_in_index)
    listing("Broken links", [f"[[{t}]] in {p}" for t, p in h.links.broken])
    listing(
        "Facts to check",
        [f"{f.claim.stem} c-{f.claim.id}: {f.kind} ({f.note})" for f in h.facts],
    )
    if len(h.history) > 1:
        lines.append("Score by week:")
        lines.extend(
            f"  {p['date']}: {p['score'] if p['score'] is not None else '-'}"
            for p in h.history
        )
    return "\n".join(lines)
