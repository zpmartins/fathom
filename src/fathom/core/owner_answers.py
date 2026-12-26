"""Owner answers: the owner's own words, recorded by code (never by the model).

Every answer to an ``ask_user`` question (``kind="question"``) and every
approval comment (``kind="comment"``) gets a row in ``owner_answers`` inside
``<home>/state.sqlite``, the file the LangGraph checkpointer also uses. Each
call opens its own short-lived connection with a busy timeout, so writes never
share the checkpointer's connection or transaction; the table name does not
clash with the checkpointer's ``checkpoints``/``writes`` tables, and the
checkpointer's WAL mode lets readers and this writer coexist.

``add_note`` accepts an answer id only if it is in this table for the
current thread: the code-level guard that only the owner's words create notes.
Each saved note is recorded in ``owner_notes`` (note id → answer id and the
thread it was saved in), so a 📌 line shows as verified only when it is that
record: a line copied by hand or written by a tool, citing some other answer,
does not.
"""

from __future__ import annotations

import contextlib
import os
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from langgraph.config import get_config

from fathom.core.actions import new_action_id

KINDS = ("question", "comment")
_TIMEOUT_S = 30.0
_SCHEMA = """
CREATE TABLE IF NOT EXISTS owner_answers (
    answer_id TEXT PRIMARY KEY,
    thread_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    question TEXT,
    text TEXT NOT NULL,
    at TEXT NOT NULL
)
"""
_NOTES_SCHEMA = """
CREATE TABLE IF NOT EXISTS owner_notes (
    note_id TEXT PRIMARY KEY,
    answer_id TEXT NOT NULL,
    thread_id TEXT NOT NULL,
    at TEXT NOT NULL
)
"""
_COLUMNS = "answer_id, thread_id, kind, question, text, at"


@dataclass(frozen=True)
class OwnerAnswer:
    answer_id: str
    thread_id: str
    kind: str
    question: str | None
    text: str
    at: str


@contextlib.contextmanager
def _connect(db: Path):
    db = Path(db)
    if not db.exists():  # created 0600, like the checkpointer's file
        db.parent.mkdir(parents=True, exist_ok=True)
        os.close(os.open(db, os.O_WRONLY | os.O_CREAT, 0o600))
    conn = sqlite3.connect(db, timeout=_TIMEOUT_S)
    try:
        conn.execute(_SCHEMA)
        conn.execute(_NOTES_SCHEMA)
        yield conn
    finally:
        conn.close()


def record_answer(
    db: Path, thread_id: str, kind: str, question: str | None, text: str
) -> str:
    """Store one owner answer; return its new id ``A-<4 chars>``.

    An approval comment the same thread already holds for the same call (a
    resumed turn runs the approval step again) keeps its first id: it is
    stored once."""
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {KINDS}, got {kind!r}")
    at = datetime.now(UTC).isoformat()
    with _connect(db) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")  # id check and insert in one write lock
        if kind == "comment":
            same = conn.execute(
                "SELECT answer_id FROM owner_answers WHERE thread_id = ? AND kind = ?"
                " AND question IS ? AND text = ?",
                (thread_id, kind, question, text),
            ).fetchone()
            if same:
                return same[0]
        existing = {
            r[0].removeprefix("A-")
            for r in conn.execute("SELECT answer_id FROM owner_answers")
        }
        answer_id = "A-" + new_action_id(existing)
        while answer_id.removeprefix("A-") in existing:  # a generator that repeats
            answer_id = "A-" + new_action_id(existing)
        conn.execute(
            f"INSERT INTO owner_answers ({_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?)",  # noqa: S608 (column list is a constant; values are bound)
            (answer_id, thread_id, kind, question, text, at),
        )
    return answer_id


def get_answer(db: Path, answer_id: str) -> OwnerAnswer | None:
    if not Path(db).exists():
        return None
    with _connect(db) as conn:
        row = conn.execute(
            f"SELECT {_COLUMNS} FROM owner_answers WHERE answer_id = ?", (answer_id,)  # noqa: S608 (column list is a constant; values are bound)
        ).fetchone()
    return OwnerAnswer(*row) if row else None


def record_note(db: Path, note_id: str, answer_id: str, thread_id: str) -> None:
    """Record that note ``note_id`` was saved from ``answer_id`` in ``thread_id``."""
    at = datetime.now(UTC).isoformat()
    with _connect(db) as conn, conn:
        conn.execute(
            "INSERT OR REPLACE INTO owner_notes (note_id, answer_id, thread_id, at) "
            "VALUES (?, ?, ?, ?)",
            (note_id, answer_id, thread_id, at),
        )


def forget_note(db: Path, note_id: str) -> None:
    """Drop the record of a removed note (a copy of its line no longer verifies)."""
    if not Path(db).exists():
        return
    with _connect(db) as conn, conn:
        conn.execute("DELETE FROM owner_notes WHERE note_id = ?", (note_id,))


def note_verified(db: Path, note_id: str, answer_id: str) -> bool:
    """Was note ``note_id`` saved by ``add_note`` from ``answer_id``, an answer
    given in the same thread the note was saved in?"""
    if not Path(db).exists():
        return False
    with _connect(db) as conn:
        row = conn.execute(
            "SELECT n.answer_id, n.thread_id, a.thread_id FROM owner_notes n "
            "JOIN owner_answers a ON a.answer_id = n.answer_id "
            "WHERE n.note_id = ?",
            (note_id,),
        ).fetchone()
    return row is not None and row[0] == answer_id and row[1] == row[2]


def thread_answers(db: Path, thread_id: str) -> list[OwnerAnswer]:
    """Every answer recorded in ``thread_id``, oldest first."""
    if not Path(db).exists():
        return []
    with _connect(db) as conn:
        rows = conn.execute(
            f"SELECT {_COLUMNS} FROM owner_answers WHERE thread_id = ? "  # noqa: S608 (column list is a constant; values are bound)
            "ORDER BY at, rowid",
            (thread_id,),
        ).fetchall()
    return [OwnerAnswer(*r) for r in rows]


def current_thread_id() -> str | None:
    """The session thread of the running graph (subagents share their parent's)."""
    try:
        thread = get_config().get("configurable", {}).get("thread_id")
    except RuntimeError:  # called outside a graph run
        return None
    return str(thread) if thread else None
