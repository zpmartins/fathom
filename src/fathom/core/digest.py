"""The weekly "what changed" digest: tasks, statuses, pages and meetings.

No model is called and nothing new is stored to build it: like the progress
dashboards, it is read back from the vault's git history. The period is the
``days`` days ending on ``end`` (default: the last 7 days, today included).
"Before" is the last commit before the period; "after" is the working tree
when the period ends today, otherwise the last commit of its last day.

``save_digest`` writes the digest as a wiki page, ``wiki/digests/<end>.md``,
in its own commit (``digest: <start> to <end>``). A schedule (``digest:`` in
``config.yaml``) can save one every week and send a notice.
"""

from __future__ import annotations

import logging
import subprocess
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Any

from fathom.core.actions import ACTIONS_FILE, ActionItem, scan_actions
from fathom.core.progress import items_at, working_statuses
from fathom.core.text import split_page
from fathom.core.vault import Vault

log = logging.getLogger(__name__)

DIGEST_DIR = "wiki/digests"
JOB_ID = "fathom:digest"
NOTICE_NAME = "fathom:digest"
MAX_DAYS = 31
MAX_LISTED = 25  # per list in the rendered page
# Pages that change on every session and say nothing on their own.
_GENERATED = {
    ACTIONS_FILE,
    "wiki/index.md",
    "wiki/log.md",
    "wiki/overview.md",
    "wiki/attention.md",
}


def _git(root: Path, *args: str) -> tuple[int, str]:
    try:
        p = subprocess.run(
            ["git", "-c", "core.quotePath=false", *args],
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


def _midnight(d: date) -> str:
    return datetime(d.year, d.month, d.day).astimezone().isoformat()


def _commit_before(root: Path, when: date) -> str | None:
    """The last commit made before ``when`` (local midnight), if any."""
    code, out = _git(root, "rev-list", "-1", f"--before={_midnight(when)}", "HEAD")
    sha = out.strip()
    return sha if code == 0 and sha else None


@dataclass
class _Commit:
    sha: str
    day: str
    subject: str
    files: list[tuple[str, str]]  # (status letter, path)


def _commits(root: Path, start: date, end: date) -> list[_Commit]:
    """The commits made in the period (by commit date), newest first."""
    code, out = _git(
        root,
        "log",
        f"--since={_midnight(start)}",
        f"--until={_midnight(end + timedelta(days=1))}",
        "--no-renames",
        "--name-status",
        "-z",
        "--format=%x1e%H%x1f%cs%x1f%s",
    )
    if code != 0:
        return []
    out_list: list[_Commit] = []
    for rec in out.split("\x1e")[1:]:
        # -z: "<header>\0\n<status>\0<path>\0..." per commit
        head, _, rest = rec.partition("\n")
        parts = head.rstrip("\0").split("\x1f")
        if len(parts) != 3:
            continue
        fields = [f for f in rest.strip("\n").split("\0") if f != ""]
        files = []
        for i in range(0, len(fields) - 1, 2):
            files.append((fields[i].strip()[:1], fields[i + 1]))
        out_list.append(_Commit(parts[0], parts[1], parts[2], files))
    return out_list


def _kind(subject: str) -> str:
    if subject == "owner edits" or subject.startswith("owner edit:"):
        return "owner"
    for prefix in ("undo", "import", "digest"):
        if subject.startswith(f"{prefix}:"):
            return prefix
    return "fathom"


def _title(root: Path, path: str, sha: str | None) -> str:
    """The page's title in the working tree, or at commit ``sha``."""
    if sha is None:
        try:
            text = (root / path).read_bytes().decode("utf-8", errors="replace")
        except OSError:
            text = ""
    else:
        code, text = _git(root, "show", f"{sha}:{path}")
        text = text if code == 0 else ""
    fm, _ = split_page(text)
    return str(fm.get("title") or PurePosixPath(path).stem)


def _files_at(root: Path, sha: str | None) -> set[str]:
    if sha is None:
        return set()
    code, out = _git(root, "ls-tree", "-r", "-z", "--name-only", sha, "--", "wiki")
    return set(out.split("\0")) - {""} if code == 0 else set()


def _section(path: str) -> str:
    parts = PurePosixPath(path).parts
    return parts[1] if len(parts) > 2 else "pages"


def _task(it: ActionItem) -> dict[str, Any]:
    return {
        "id": it.id,
        "text": it.text,
        "owner": it.owner,
        "due": it.due.isoformat() if it.due else None,
        "path": it.path,
    }


def build_digest(
    vault: Vault, end: date | None = None, days: int = 7
) -> dict[str, Any]:
    """What changed in the ``days`` days ending on ``end`` (inclusive)."""
    today = date.today()
    end = min(end or today, today)
    days = max(1, min(int(days), MAX_DAYS))
    start = end - timedelta(days=days - 1)
    root = vault.root

    # -- commits and pages ---------------------------------------------------------
    commits = _commits(root, start, end)
    kinds: dict[str, int] = {}
    added: dict[str, str] = {}  # path -> day first added
    touched: dict[str, int] = {}  # path -> commits that changed it
    removed: set[str] = set()
    for c in reversed(commits):  # oldest first
        kind = _kind(c.subject)
        kinds[kind] = kinds.get(kind, 0) + 1
        if kind == "digest":
            continue
        for status, path in c.files:
            if (
                not path.startswith("wiki/")
                or not path.endswith(".md")
                or path in _GENERATED
                or path.startswith(f"{DIGEST_DIR}/")
            ):
                continue
            if status == "A":
                added.setdefault(path, c.day)
                removed.discard(path)
            elif status == "D":
                removed.add(path)
                added.pop(path, None)
            touched[path] = touched.get(path, 0) + 1

    # The pages as they were when the period ended: the working tree for a
    # period that ends today, otherwise the last commit of its last day.
    end_sha = None if end == today else _commit_before(root, end + timedelta(days=1))

    def title(path: str) -> str:
        return _title(root, path, end_sha)

    def page(path: str) -> dict[str, Any]:
        return {
            "path": path,
            "title": title(path),
            "section": _section(path),
            "changes": touched.get(path, 0),
        }

    if end == today:
        exists = {p for p in touched if (root / p).is_file()}
    else:
        exists = set(touched) & _files_at(root, end_sha)
    new_pages = [page(p) for p in sorted(added) if p in exists]
    updated = sorted(
        (page(p) for p in exists - set(added)),
        key=lambda x: (-x["changes"], x["path"]),
    )
    meetings = [p for p in new_pages if p["section"] == "meetings"]

    # -- tasks and statuses: before the period and at its end ---------------------
    before_sha = _commit_before(root, start)
    before_items, before_status = items_at(root, before_sha) if before_sha else ([], {})
    if end == today:
        after_items = [i for i in scan_actions(vault) if i.path != ACTIONS_FILE]
        after_status = working_statuses(vault)
    else:
        after_items, after_status = items_at(root, end_sha) if end_sha else ([], {})
    was = {i.id: i for i in before_items}
    done = [i for i in after_items if i.done and not (i.id in was and was[i.id].done)]
    opened = [i for i in after_items if not i.done and i.id not in was]
    open_items = [i for i in after_items if not i.done]
    overdue = sorted(
        (i for i in open_items if i.due and i.due < end), key=lambda i: i.due or end
    )
    soon = sorted(
        (i for i in open_items if i.due and end <= i.due <= end + timedelta(days=7)),
        key=lambda i: i.due or end,
    )
    statuses = [
        {
            "path": path,
            "title": title(path),
            "kind": PurePosixPath(path).parts[1].rstrip("s"),
            "before": before_status.get(path),
            "after": value,
        }
        for path, value in sorted(after_status.items())
        if before_status.get(path) != value
    ]

    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "days": days,
        "commits": sum(n for kind, n in kinds.items() if kind != "digest"),
        "by_kind": kinds,
        "tasks": {
            "done": [_task(i) for i in done],
            "new": [_task(i) for i in opened],
            "overdue": [_task(i) for i in overdue],
            "due_soon": [_task(i) for i in soon],
            "open": len(open_items),
        },
        "statuses": statuses,
        "pages": {
            "new": new_pages,
            "updated": updated,
            "removed": sorted(removed - exists),
        },
        "meetings": meetings,
    }


# -- rendering ------------------------------------------------------------------------


def _fmt_day(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.day} {d.strftime('%b')} {d.year}"


def _link(path: str) -> str:
    return f"[[{PurePosixPath(path).stem}]]"


def _task_line(t: dict[str, Any]) -> str:
    extra = [x for x in (t["owner"], f"due {t['due']}" if t["due"] else None) if x]
    tail = f" ({', '.join(extra)})" if extra else ""
    return f"- {t['text']}{tail}, in {_link(t['path'])}"


def _listed(lines: list[str], total: int) -> list[str]:
    if total > len(lines):
        lines.append(f"- … and {total - len(lines)} more")
    return lines


def summary_line(d: dict[str, Any]) -> str:
    """One line for a notice: counts only, never page content."""
    t = d["tasks"]
    return (
        f"{d['commits']} changes, {len(t['done'])} tasks done, "
        f"{len(t['new'])} new, {len(t['overdue'])} overdue, "
        f"{len(d['pages']['new'])} new pages, {len(d['statuses'])} status changes"
    )


def render_markdown(d: dict[str, Any]) -> str:
    """The digest as a wiki page body (with front matter)."""
    span = f"{_fmt_day(d['start'])} to {_fmt_day(d['end'])}"
    out = [
        "---",
        "type: analysis",
        f"title: What changed, {span}",
        "tags: [digest]",
        f"created: {d['end']}",
        "---",
        "",
        f"# What changed, {span}",
        "",
    ]
    k = d["by_kind"]
    by = [
        f"{n} {one if n == 1 else many}"
        for one, many, n in (
            ("by Fathom", "by Fathom", k.get("fathom", 0)),
            ("owner edit", "owner edits", k.get("owner", 0)),
            ("import", "imports", k.get("import", 0)),
            ("undo", "undos", k.get("undo", 0)),
        )
        if n
    ]
    out.append(
        f"{d['commits']} change{'' if d['commits'] == 1 else 's'}"
        + (f" ({', '.join(by)})" if by else "")
        + f". {d['tasks']['open']} task{'' if d['tasks']['open'] == 1 else 's'} open."
    )
    t = d["tasks"]
    sections = [
        ("Tasks done", t["done"]),
        ("New tasks", t["new"]),
        ("Overdue", t["overdue"]),
        ("Due in the next 7 days", t["due_soon"]),
    ]
    for heading, items in sections:
        if items:
            out += ["", f"## {heading} ({len(items)})", ""]
            out += _listed([_task_line(x) for x in items[:MAX_LISTED]], len(items))
    if d["statuses"]:
        out += ["", "## Status changes", ""]
        for s in d["statuses"]:
            before = s["before"] or "none"
            out.append(f"- {_link(s['path'])}: {before} → {s['after']}")
    if d["meetings"]:
        out += ["", "## Meetings", ""]
        out += _listed(
            [f"- {_link(m['path'])}" for m in d["meetings"][:MAX_LISTED]],
            len(d["meetings"]),
        )
    new = [p for p in d["pages"]["new"] if p["section"] != "meetings"]
    if new:
        out += ["", f"## New pages ({len(new)})", ""]
        out += _listed(
            [f"- {_link(p['path'])} ({p['section']})" for p in new[:MAX_LISTED]],
            len(new),
        )
    upd = d["pages"]["updated"]
    if upd:
        out += ["", f"## Most updated ({len(upd)})", ""]
        out += _listed(
            [
                f"- {_link(p['path'])}: {p['changes']} change"
                + ("s" if p["changes"] != 1 else "")
                for p in upd[:MAX_LISTED]
            ],
            len(upd),
        )
    if d["pages"]["removed"]:
        out += ["", "## Removed", ""]
        gone = d["pages"]["removed"]
        out += _listed([f"- {p}" for p in gone[:MAX_LISTED]], len(gone))
    if d["commits"] == 0:
        out += ["", "Nothing changed in the vault in this period."]
    return "\n".join(out) + "\n"


def save_digest(vault: Vault, d: dict[str, Any]) -> tuple[str, str | None]:
    """Write ``wiki/digests/<end>.md`` and commit it; returns (path, sha)."""
    rel = f"{DIGEST_DIR}/{d['end']}.md"
    with vault.lock():
        vault.commit_owner_edits()
        path = vault.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(render_markdown(d), encoding="utf-8")
        sha = vault.commit(f"digest: {d['start']} to {d['end']}")
    return rel, sha


# -- schedule ---------------------------------------------------------------------------


def wanted_schedule(cfg: Any) -> str | None:
    dc = getattr(cfg, "digest", None)
    if dc is None or not dc.enabled or not dc.schedule:
        return None
    return dc.schedule


def scheduled_digest(home: Path) -> None:
    """What the scheduler runs: save the digest of the days up to yesterday
    (whole days, so consecutive digests leave no gap) and send a notice.
    The search index picks the page up on the next turn."""
    from fathom.core import notify
    from fathom.core.config import load_config

    cfg = None
    try:
        cfg = load_config(home)
        end = date.today() - timedelta(days=1)
        d = build_digest(Vault(cfg.vault), end, cfg.digest.days)
        rel, _ = save_digest(Vault(cfg.vault), d)
    except Exception as e:  # noqa: BLE001 - a schedule must not crash serve
        log.warning("weekly digest failed: %s", e)
        if cfg is None or cfg.digest.notify:
            notify.send(
                home,
                NOTICE_NAME,
                "error",
                text="the weekly digest failed. See the fathom serve log.",
            )
        return
    if cfg.digest.notify:
        notify.send(
            home,
            NOTICE_NAME,
            "digest",
            force=True,
            text=f"weekly digest saved: {summary_line(d)} ({rel}).",
        )
