"""Progress over time for the dashboards: task counts and statuses, day by day.

Nothing new is stored. The vault is a git repository, so the history is read
back from it: for the last commit of each day, ``git grep`` finds every task
line (``^a-<id>``) and every ``status:`` line of an initiative or platform page,
and each day's done and total counts are tallied per initiative and per
platform, using the same tags as the scope tables (``#initiative/<slug>``,
``#platform/<slug>``). Today's point is read from the working tree, so an edit
not yet committed shows at once. A day with no commit repeats the day before.

Only pages that exist now are reported; a renamed tag drops out of the history
under its old name.
"""

from __future__ import annotations

import subprocess
import threading
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from fathom.core.actions import ACTIONS_FILE, parse_line, scan_actions
from fathom.core.status_pages import STATUSES, load_portfolio
from fathom.core.text import fold, split_page
from fathom.core.vault import Vault

MAX_DAYS = 366
_STATUS_DIRS = ("wiki/initiatives/", "wiki/platforms/")
_FRONTMATTER_LINES = 200


@dataclass
class _Snapshot:
    """Per day: ``{key: (done, total)}`` for the initiative and platform tags."""

    initiatives: dict[str, tuple[int, int]]
    platforms: dict[str, tuple[int, int]]
    overall: tuple[int, int]
    statuses: dict[str, str]  # vault-relative page path -> status


def _git(root: Path, *args: str) -> tuple[int, str]:
    try:
        p = subprocess.run(
            ["git", *args],
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError:
        return 1, ""
    return p.returncode, p.stdout


def _tally(items) -> tuple[dict, dict, tuple[int, int]]:
    inits: dict[str, list[int]] = {}
    plats: dict[str, list[int]] = {}
    done = total = 0
    for it in items:
        for bucket, tags in ((inits, it.initiatives), (plats, it.platforms)):
            for key in {fold(t) for t in tags}:
                c = bucket.setdefault(key, [0, 0])
                c[0] += it.done
                c[1] += 1
        if it.initiatives:  # overall: the initiatives' tasks
            done += it.done
            total += 1
    return (
        {k: (v[0], v[1]) for k, v in inits.items()},
        {k: (v[0], v[1]) for k, v in plats.items()},
        (done, total),
    )


def _status_value(line: str) -> str | None:
    value = line.split(":", 1)[1].split(" #", 1)[0].strip().strip("'\"").lower()
    return value if value in STATUSES else None


def _snapshot_at(root: Path, sha: str) -> _Snapshot:
    items, statuses = items_at(root, sha)
    inits, plats, overall = _tally(items)
    return _Snapshot(inits, plats, overall, statuses)


def items_at(root: Path, sha: str) -> tuple[list, dict[str, str]]:
    """The task items and initiative/platform statuses at commit ``sha``."""
    code, out = _git(
        root,
        "-c",
        "core.quotePath=false",
        "grep",
        "-I",
        "-z",
        "-n",
        "-e",
        r"\^a-",
        "-e",
        "^status:",
        sha,
        "--",
        "wiki",
    )
    items = []
    statuses: dict[str, str] = {}
    if code == 0:
        prefix = f"{sha}:"
        for raw in out.split("\n"):
            if not raw.startswith(prefix):
                continue
            # -z: "<sha>:<path>\0<line no>\0<text>", so any path is safe
            parts = raw[len(prefix) :].split("\0", 2)
            if len(parts) != 3:
                continue
            path, n, line = parts
            if path == ACTIONS_FILE or not path.endswith(".md"):
                continue
            try:
                line_no = int(n)
            except ValueError:
                continue
            if line.startswith("status:"):
                if line_no <= _FRONTMATTER_LINES and path.startswith(_STATUS_DIRS):
                    value = _status_value(line)
                    if value:
                        statuses.setdefault(path, value)
                continue
            if it := parse_line(line, path, line_no):
                items.append(it)
    return items, statuses


def working_statuses(vault: Vault) -> dict[str, str]:
    """The initiative and platform statuses in the working tree."""
    statuses: dict[str, str] = {}
    for folder in _STATUS_DIRS:
        d = vault.root / folder
        for p in sorted(d.glob("*.md")) if d.is_dir() else []:
            fm, _ = split_page(p.read_bytes().decode("utf-8", errors="replace"))
            value = str(fm.get("status") or "").strip().lower()
            if value in STATUSES:
                statuses[p.relative_to(vault.root).as_posix()] = value
    return statuses


def _working_snapshot(vault: Vault) -> _Snapshot:
    inits, plats, overall = _tally(scan_actions(vault))
    return _Snapshot(inits, plats, overall, working_statuses(vault))


def _daily_commits(root: Path, since: date) -> list[tuple[date, str]]:
    """The last commit of each day since ``since`` (and the one before it), oldest first."""
    code, out = _git(root, "log", "--format=%H %cs")
    if code != 0:
        return []
    by_day: dict[date, str] = {}
    before: tuple[date, str] | None = None
    for line in out.splitlines():  # newest first
        sha, _, day = line.partition(" ")
        try:
            d = date.fromisoformat(day.strip())
        except ValueError:
            continue
        if d >= since:
            by_day.setdefault(d, sha)
        elif before is None or d > before[0]:
            before = (d, sha)
    out_list = sorted(by_day.items())
    if before and (not out_list or out_list[0][0] > since):
        out_list.insert(0, (since, before[1]))
    return out_list


_cache_lock = threading.Lock()
_cache: dict[tuple[str, str], _Snapshot] = {}
_CACHE_MAX = 2000


def _cached_snapshot(root: Path, sha: str) -> _Snapshot:
    key = (str(root), sha)
    with _cache_lock:
        hit = _cache.get(key)
    if hit is not None:
        return hit
    snap = _snapshot_at(root, sha)
    with _cache_lock:
        if len(_cache) > _CACHE_MAX:
            _cache.clear()
        _cache[key] = snap
    return snap


def progress_history(vault: Vault, today: date | None = None, days: int = 90) -> dict:
    """Day-by-day done and total task counts, and statuses, for the dashboards.

    ``overall`` counts the tasks tagged with any initiative. Returns
    ``{"dates": [...], "overall": [[done, total], ...],
    "initiatives": {stem: {"counts": [[done, total], ...], "status": [...]}},
    "platforms": {...}}``, one entry per date. A date before the first commit
    has ``null`` counts. Keys are the stems of the pages that exist now.
    """
    today = today or date.today()
    days = max(1, min(int(days), MAX_DAYS))
    start = today - timedelta(days=days - 1)
    root = vault.root
    pf = load_portfolio(vault, today)

    commits = _daily_commits(root, start)
    snaps: dict[date, _Snapshot] = {
        d: _cached_snapshot(root, sha) for d, sha in commits
    }
    snaps[today] = _working_snapshot(vault)

    dates = [start + timedelta(days=i) for i in range(days)]
    series: list[_Snapshot | None] = []
    last: _Snapshot | None = None
    for d in dates:
        last = snaps.get(d, last)
        series.append(last)

    def counts(bucket: str, key: str) -> list[list[int] | None]:
        out: list[list[int] | None] = []
        for s in series:
            if s is None:
                out.append(None)
            else:
                done, total = getattr(s, bucket).get(key, (0, 0))
                out.append([done, total])
        return out

    def statuses(path: str) -> list[str | None]:
        return [s.statuses.get(path) if s else None for s in series]

    return {
        "dates": [d.isoformat() for d in dates],
        "overall": [list(s.overall) if s else None for s in series],
        "initiatives": {
            p.stem: {
                "counts": counts("initiatives", fold(p.stem)),
                "status": statuses(p.path),
            }
            for p in pf.initiatives
        },
        "platforms": {
            p.stem: {
                "counts": counts("platforms", fold(p.stem)),
                "status": statuses(p.path),
            }
            for p in pf.platforms
        },
    }
