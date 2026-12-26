"""Routines: prompts kept as markdown files and run on their own thread.

A routine is ``<name>.md``: optional frontmatter with ``description``, and a
body that is the prompt. Built-ins live in ``fathom/resources/routines/``; a
file in ``<home>/routines/`` with the same name replaces the built-in, and a
new file there is a new routine (no code change).

Each run uses the thread ``routine-<name>-<YYYY-MM-DD>``. A run that stops at
an interrupt stays on that thread; running the routine again the same day
returns the waiting interrupt instead of starting over, so it resumes from the
same point (from ``fathom chat`` or an interactive ``fathom run``).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from fathom.core.session import FathomSession, SessionResult
from fathom.core.text import split_page

log = logging.getLogger("fathom.routines")

ROUTINE_NAME_RE = re.compile(r"^[a-z][a-z0-9-]{0,63}$")


@dataclass(frozen=True)
class Routine:
    name: str
    description: str
    prompt: str
    path: Path


def builtin_routines_dir() -> Path:
    return Path(__file__).resolve().parent.parent / "resources" / "routines"


def load_routine(path: Path) -> Routine:
    fm, body = split_page(path.read_text(encoding="utf-8"))
    desc = fm.get("description")
    return Routine(
        name=path.stem,
        description=" ".join(str(desc).split()) if desc else "",
        prompt=body.strip(),
        path=path,
    )


def discover_routines(home: Path) -> dict[str, Routine]:
    """Built-in routines, then ``<home>/routines/*.md`` (a later file wins)."""
    found: dict[str, Routine] = {}
    for folder in (builtin_routines_dir(), Path(home) / "routines"):
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("*.md")):
            if not path.is_file():
                continue
            if not ROUTINE_NAME_RE.fullmatch(path.stem):
                log.warning(
                    "routine file %s skipped: a name is lowercase letters, digits"
                    " and hyphens, starting with a letter",
                    path,
                )
                continue
            found[path.stem] = load_routine(path)
    return dict(sorted(found.items()))


def routine_thread(name: str, today: date | None = None) -> str:
    return f"routine-{name}-{(today or date.today()).isoformat()}"


def run_routine(
    session: FathomSession, routine: Routine, today: date | None = None
) -> SessionResult:
    """Send the routine's prompt on its thread for ``today``.

    If that thread is already waiting for the owner, the waiting interrupt is
    returned and nothing is sent: a paused routine resumes, it never restarts.
    """
    day = today or date.today()
    thread_id = routine_thread(routine.name, day)
    waiting = session.pending(thread_id)
    if waiting is not None:
        return SessionResult(reply=None, interrupt=waiting, commit=None)
    text = f"Routine '{routine.name}' ({day.isoformat()}):\n\n{routine.prompt}"
    return session.send(thread_id, text)
