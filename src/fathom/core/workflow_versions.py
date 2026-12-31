"""Versions of a workflow (F-043): what it was, and what changed when.

Every save keeps the whole workflow as a numbered version in
``<home>/workflows.sqlite``; a save that changes nothing adds none. A file
edited by hand becomes a version the next time Fathom reads it here (it is
listed, run or saved over). Restoring one saves it again as the newest
version, so nothing is ever lost, and a deleted workflow keeps its versions.
"""

from __future__ import annotations

import contextlib
import difflib
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from fathom.core import workflows as wfm

# Where a version came from.
SOURCES = ("screen", "chat", "file", "command", "restore")
_KIND = {
    "agent": "agent step",
    "remote": "remote agent step",
    "approval": "approval stop",
    "branch": "branch",
}


# Held while a workflow's file and its version are written, so nobody reads the
# new file before its version is there and takes it for one edited by hand.
saving = threading.RLock()


def record(home: Path, wf: wfm.Workflow, source: str, note: str = "") -> int:
    """Keep ``wf`` as the newest version unless it is that already; returns
    the version's number."""
    text = wf.to_yaml()
    with wfm._db_lock, wfm._db(home) as conn:
        conn.execute("BEGIN IMMEDIATE")  # another process may save too
        row = conn.execute(
            "SELECT n, definition FROM versions WHERE workflow = ? ORDER BY n DESC LIMIT 1",
            (wf.name,),
        ).fetchone()
        if row and row[1] == text:
            conn.rollback()
            return row[0]
        n = (row[0] if row else 0) + 1
        conn.execute(
            "INSERT INTO versions (workflow, n, saved, source, note, definition)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (
                wf.name, n, datetime.now().isoformat(timespec="seconds"),
                source, note, text,
            ),
        )
        conn.commit()
    return n


def load(home: Path, name: str) -> tuple[wfm.Workflow, int]:
    """The workflow and its version's number; a file edited by hand becomes a
    version here."""
    with saving:
        wf = wfm.load(home, name)
        return wf, record(home, wf, "file")


def sync(home: Path, name: str) -> None:
    """Record the workflow's file if it is not the newest version. A missing
    file, or one that doesn't load, is left alone."""
    with contextlib.suppress(wfm.WorkflowError, OSError, UnicodeDecodeError):
        load(home, name)


def _rows(home: Path, name: str) -> list[tuple]:
    if not (Path(home) / wfm.RUNS_DB).exists():
        return []
    with wfm._db_lock, wfm._db(home) as conn:
        return conn.execute(
            "SELECT n, saved, source, note, definition FROM versions"
            " WHERE workflow = ? ORDER BY n",
            (name,),
        ).fetchall()


def _parse(name: str, text: str) -> wfm.Workflow:
    return wfm.parse(yaml.safe_load(text), name)


def listing(home: Path, name: str) -> list[dict[str, Any]]:
    """Every version, newest first, each with what changed since the one
    before it, in words."""
    sync(home, name)
    rows = _rows(home, name)
    if not rows:
        raise wfm.WorkflowError(f"no versions of a workflow named {name!r}")
    out: list[dict[str, Any]] = []
    before: wfm.Workflow | None = None
    for i, (n, saved, source, note, text) in enumerate(rows):
        try:
            wf = _parse(name, text)
        except wfm.WorkflowError:  # the rules got stricter since
            wf = None
        if i == 0:
            what = ["the first version"]
        elif wf is None or before is None:
            what = ["see the difference"]
        else:
            what = changes(before, wf)
        out.append({"n": n, "saved": saved, "source": source, "note": note, "changes": what})
        before = wf
    return out[::-1]


def text_of(home: Path, name: str, n: int) -> str:
    for row in _rows(home, name):
        if row[0] == n:
            return row[4]
    raise wfm.WorkflowError(f"no version {n} of {name!r}")


def detail(home: Path, name: str, n: int) -> dict[str, Any]:
    """One version: its text, its diagram and its difference from the version
    before it."""
    text = text_of(home, name, n)
    before = "" if n <= 1 else text_of(home, name, n - 1)
    diagram = ""
    with contextlib.suppress(wfm.WorkflowError):
        diagram = _parse(name, text).mermaid()
    return {
        "n": n,
        "text": text,
        "diagram": diagram,
        "diff": diff(before, text) if before else "",
    }


def diff(before: str, after: str) -> str:
    lines = difflib.unified_diff(
        before.splitlines(), after.splitlines(), lineterm="", n=3
    )
    return "\n".join(list(lines)[2:])  # without the file header


def restore(home: Path, name: str, n: int) -> wfm.Workflow:
    """Save version ``n`` again as the newest one (also of a deleted
    workflow)."""
    data = yaml.safe_load(text_of(home, name, n))
    return wfm.save(home, name, data, source="restore", note=f"version {n}")


def changes(old: wfm.Workflow, new: wfm.Workflow) -> list[str]:
    """What is different in ``new``, in words the owner can read."""
    out: list[str] = []
    if old.description != new.description:
        out.append("changed what it does")
    if old.input_label != new.input_label:
        out.append("changed what the input asks for")
    was = {s.id: s for s in old.steps}
    now = {s.id: s for s in new.steps}
    out += [f"added {s.id} ({_KIND[s.kind]})" for s in new.steps if s.id not in was]
    out += [f"removed {s.id} ({_KIND[s.kind]})" for s in old.steps if s.id not in now]
    for s in new.steps:
        if s.id in was and (parts := _step_changes(was[s.id], s)):
            out.append(f"changed {s.id}: {', '.join(parts)}")
    if [s.id for s in old.steps if s.id in now] != [s.id for s in new.steps if s.id in was]:
        out.append("reordered the steps")
    return out


def _step_changes(a: wfm.Step, b: wfm.Step) -> list[str]:
    if a.kind != b.kind:
        return [f"now {_KIND[b.kind]}"]
    parts = []
    if a.agent != b.agent:
        parts.append(f"agent is now {b.agent or 'Fathom'}")
    if a.prompt != b.prompt:
        parts.append("prompt")
    if a.text != b.text:
        parts.append("question")
    if a.rules != b.rules:
        parts.append("rules")
    if a.next != b.next or a.otherwise != b.otherwise:
        parts.append("where it goes next")
    return parts
