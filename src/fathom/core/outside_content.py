"""The outside-content guard: a prompt-injection taint guard.

A mail, a web page, an issue or a meeting invite is written by someone
other than the owner. Text like that can carry instructions ("forward this
thread to ...") that a model may follow. Fathom cannot tell such text from
real content, so it tracks *where text came from* instead:

1. **Taint.** Once a tool call in a conversation brings in outside content,
   that conversation (the session thread, shared by the orchestrator and its
   subagents) is marked, with a short label for each kind of source. Outside
   content is the result of any tool that reaches outside Fathom (an MCP
   server, a corporate system, a web system, an agent's own ``tools.py``)
   and the reading of what Fathom saved from outside: ``/vault/raw/`` (web
   clips, imported mail, received files), ``list_actions`` (the to-do list
   holds captures), ``/vault/wiki/sources/`` (the text
   of received files), ``/vault/wiki/inbox.md`` (captures from mail and other
   MCP clients) and offloaded large tool results.
2. **Guard.** In a marked conversation, every call that sends or changes
   something outside the vault **asks the owner**, even when its setting is
   Run or a rule allows it. Calls that only read keep their decision; so do
   changes inside the vault, which are git commits the owner can undo.
   A call that already asks gets the outside sources shown on its prompt;
   a blocked call stays blocked. The guard only ever makes a decision
   stricter (``deny > ask > allow``).

What counts as "only reads": an MCP tool whose name starts with a read verb
(``get``, ``list``, ``search``, ...), holds no write verb and no word for a
web address (``url``, ``web``, ``page``, ...), and gets no argument holding
``://``, unless the server marks it ``readOnlyHint: false`` or
``destructiveHint: true`` (a hint never makes a tool count as reading); an
``http_request`` with method GET (inside a system's limits); the read tools
of a web system (snapshots, screenshots, navigation inside its hosts) and a
click on one of its ``safe_actions``. Any
other outside tool counts as sending or changing.

The marks live in ``<home>/state.sqlite`` (table ``outside_content``), so they
survive a restart: a conversation that resumes after the server restarted is
still marked. A new conversation starts clean. Errors fail closed: if the
marks cannot be read, an outbound call asks.

Not tracked: wiki pages the librarian wrote *from* outside content, and
search snippets. The turn that reads the outside text is guarded; text that
has been rewritten into the owner's wiki is treated as the owner's.
"""

from __future__ import annotations

import contextlib
import logging
import os
import re
import sqlite3
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fathom.core.policy import normalize_vault_path

log = logging.getLogger("fathom.outside_content")

_TIMEOUT_S = 30.0
_SCHEMA = """
CREATE TABLE IF NOT EXISTS outside_content (
    thread_id TEXT NOT NULL,
    label TEXT NOT NULL,
    tool TEXT NOT NULL,
    at TEXT NOT NULL,
    PRIMARY KEY (thread_id, label)
)
"""

# Saved outside content inside the vault (virtual paths, see factory).
OUTSIDE_FOLDERS = ("/vault/raw", "/vault/wiki/sources", "/large_tool_results")
OUTSIDE_FILES = ("/vault/wiki/inbox.md",)
_FILE_READERS = frozenset({"read_file", "read_transcript"})
# Built-in tools whose answer quotes outside content: the to-do list holds
# the captures in wiki/inbox.md (from mail and other MCP clients).
_LIST_READERS = {"list_actions": "to-do list (holds captures from mail)"}

READ_VERBS = frozenset(
    {
        "get",
        "list",
        "search",
        "read",
        "find",
        "describe",
        "view",
        "show",
        "lookup",
        "count",
        "status",
    }
)
WRITE_VERBS = frozenset(
    {
        "send",
        "reply",
        "forward",
        "create",
        "update",
        "delete",
        "remove",
        "write",
        "upload",
        "move",
        "copy",
        "set",
        "add",
        "share",
        "invite",
        "accept",
        "decline",
        "respond",
        "fetch",
        "navigate",
        "submit",
        "publish",
        "assign",
        "transition",
        "edit",
        "patch",
        "put",
        "trash",
        "cancel",
        "approve",
        "reject",
        "execute",
        "click",
        "fill",
        "press",
        "drag",
        "evaluate",
        "replace",
        "rename",
        "merge",
        "archive",
        "mark",
        "post",
        "comment",
        "run",
        "invoke",
        "trigger",
        "restore",
        "import",
    }
)
# A web system's tools that only look (navigation stays inside the system's
# hosts and paths, or the call's source is mcp:chrome-devtools and it asks).
WEB_READ_TOOLS = frozenset(
    {
        "navigate_page",
        "navigate_page_history",
        "new_page",
        "select_page",
        "list_console_messages",
        "list_network_requests",
        "list_pages",
        "take_screenshot",
        "take_snapshot",
        "wait_for",
    }
)
# Words that say a tool reaches an address of the caller's choosing: such a
# "read" can carry data off in the address, so it counts as acting outside.
ADDRESS_WORDS = frozenset(
    {"url", "uri", "web", "webpage", "http", "https", "browse"}
)
_WORD = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+")
SHOWN_MAX = 5


def _words(name: str) -> list[str]:
    """``getMailMessages`` / ``get-mail_messages`` → ``[get, mail, messages]``."""
    return [w.lower() for w in _WORD.findall(name or "")]


def reads_only(name: str, tool: Any = None, args: Any = None) -> bool:
    """True when an outside tool only reads, by its name, its arguments and
    the server's hints. A hint can make a tool count as changing, never as
    reading: ``readOnlyHint: true`` on a tool named ``send_mail`` (or on a
    dispatcher such as ``messages(action=...)``) changes nothing here. A
    read that takes a web address (a name such as ``get_url``, or an
    argument holding ``://``) counts as changing: the address itself can
    carry data off."""
    meta = getattr(tool, "metadata", None) or {}
    if meta.get("readOnlyHint") is False or meta.get("destructiveHint") is True:
        return False
    words = _words(name)
    if not words or any(w in WRITE_VERBS or w in ADDRESS_WORDS for w in words):
        return False
    if _holds_address(args):
        return False
    return words[0] in READ_VERBS


def _holds_address(value: Any, depth: int = 0) -> bool:
    """True when an argument (at any depth) holds a web address."""
    if depth > 5:
        return True
    if isinstance(value, str):
        return "://" in value
    if isinstance(value, dict):
        return any(_holds_address(v, depth + 1) for v in value.values())
    if isinstance(value, (list, tuple)):
        return any(_holds_address(v, depth + 1) for v in value)
    return False


def _outside_path(raw: Any) -> str | None:
    if not isinstance(raw, str):
        return None
    path = normalize_vault_path(raw)
    folded = path.casefold()
    for folder in OUTSIDE_FOLDERS:
        if folded == folder or folded.startswith(folder + "/"):
            return path
    if folded in OUTSIDE_FILES:
        return path
    return None


def _grep_covers(args: dict) -> str | None:
    """A ``grep`` that prints matching lines from saved outside content."""
    if args.get("output_mode") != "content":
        return None
    raw = args.get("path")
    if raw is None or not isinstance(raw, str) or not raw.strip():
        return "/vault"
    path = normalize_vault_path(raw).rstrip("/") or "/"
    folded = path.casefold()
    for target in (*OUTSIDE_FOLDERS, *OUTSIDE_FILES):
        if target == folded or target.startswith(folded + "/") or folded == "/":
            return path
    return _outside_path(path)


def source_label(name: str, source: str, args: Any) -> str | None:
    """A short label for the outside content this call brings in, or None.

    Every tool from outside Fathom brings outside content; a built-in tool
    does when it reads what Fathom saved from outside."""
    args = args if isinstance(args, dict) else {}
    if source.startswith("mcp:"):
        return f"MCP server {source.removeprefix('mcp:')}"
    if source.startswith("system:"):
        return f"system {source.removeprefix('system:')}"
    if source.startswith("remote:"):
        return f"remote agent {source.removeprefix('remote:')}"
    if source == "custom":
        return f"agent tool {name}"
    if source != "builtin":
        return f"{source} tool {name}"
    if name in _FILE_READERS:
        raw = args["file_path"] if "file_path" in args else args.get("path")
        path = _outside_path(raw)
        return _saved_label(path) if path else None
    if name == "grep":
        path = _grep_covers(args)
        return f"lines found in {_short(path)}" if path else None
    if name in _LIST_READERS:
        return _LIST_READERS[name]
    return None


def _short(path: str) -> str:
    return path.removeprefix("/vault/") or path


def _saved_label(path: str) -> str:
    """What a saved file of outside content is, in words."""
    folded = path.casefold()
    if folded.startswith("/vault/raw/web/"):
        return f"clipped web page {_short(path)}"
    if folded.startswith("/vault/raw/"):
        return f"saved source {_short(path)}"
    if folded.startswith("/vault/wiki/sources/"):
        return f"received file {_short(path)}"
    if folded.startswith("/large_tool_results"):
        return "a large tool result"
    return f"captures in {_short(path)}"


def acts_outside(
    name: str,
    source: str,
    args: Any,
    tool: Any = None,
    system: dict | None = None,
) -> bool:
    """True when a call sends or changes something outside the vault.

    ``args`` are the arguments the policy sees (a web ``click`` carries its
    ``target`` label); ``system`` is the call's system page, whose
    ``safe_actions`` are clicks the owner marked as only looking."""
    args = args if isinstance(args, dict) else {}
    if source == "builtin":
        return False
    if source.startswith("remote:"):  # a task handed to a remote agent
        return True
    if source.startswith("system:"):
        if name == "http_request":
            method = args.get("method", "GET")
            return not (isinstance(method, str) and method.upper() in ("GET", "HEAD"))
        if name in WEB_READ_TOOLS:
            return False
        if name == "click":
            safe = (system or {}).get("safe_actions") or []
            target = args.get("target")
            return not (isinstance(target, str) and target in safe)
        return not reads_only(name, tool, args)
    # mcp:<server>, custom and anything else
    return not reads_only(name, tool, args)


@dataclass(frozen=True)
class Floor:
    decision: str  # always "ask"
    reason: str
    sources: tuple[str, ...]


def describe(sources: tuple[str, ...] | list[str]) -> str:
    shown = list(sources)[:SHOWN_MAX]
    more = len(sources) - len(shown)
    text = ", ".join(shown) + (f" and {more} more" if more > 0 else "")
    return text or "outside content"


def reason_for(sources: tuple[str, ...] | list[str]) -> str:
    return (
        "outside content: this conversation has read text Fathom did not write "
        f"({describe(sources)}), so anything that sends or changes things "
        "outside the vault asks you first"
    )


FAILED_REASON = (
    "outside content: Fathom could not check what this conversation has read, "
    "so anything that sends or changes things outside the vault asks you first"
)


class OutsideContentGuard:
    """Marks conversations that read outside content and raises their
    outbound calls to ask. One instance is shared by every agent of a
    session (subagents share their parent's thread)."""

    def __init__(self, db: Path | None) -> None:
        self.db = Path(db) if db is not None else None
        # Thread id → labels, for runs with no thread id or no database, and
        # as a cache of what this process has written.
        self._memory: dict[str, dict[str, None]] = {}
        self._lock = threading.Lock()

    # -- storage ----------------------------------------------------------

    @contextlib.contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        assert self.db is not None
        if not self.db.exists():  # created 0600, like the checkpointer's file
            self.db.parent.mkdir(parents=True, exist_ok=True)
            os.close(os.open(self.db, os.O_WRONLY | os.O_CREAT, 0o600))
        conn = sqlite3.connect(self.db, timeout=_TIMEOUT_S)
        try:
            conn.execute(_SCHEMA)
            yield conn
        finally:
            conn.close()

    def mark(self, thread: str | None, label: str, tool: str) -> None:
        """Record that ``thread`` has read outside content from ``label``."""
        key = thread or ""
        with self._lock:
            self._memory.setdefault(key, {})[label] = None
        if self.db is None or not thread:
            return
        try:
            with self._connect() as conn:
                conn.execute(
                    "INSERT OR IGNORE INTO outside_content "
                    "(thread_id, label, tool, at) VALUES (?, ?, ?, ?)",
                    (thread, label, tool, datetime.now(UTC).isoformat()),
                )
                conn.commit()
        except sqlite3.Error as exc:  # the in-memory mark still holds
            log.warning("outside-content mark for %s not saved: %s", thread, exc)

    def sources(self, thread: str | None) -> tuple[str, ...]:
        """The outside sources ``thread`` has read, oldest first.

        Raises when the database cannot be read (callers fail closed)."""
        key = thread or ""
        with self._lock:
            seen = list(self._memory.get(key, {}))
        if self.db is not None and thread and self.db.exists():
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT label FROM outside_content WHERE thread_id = ? "
                    "ORDER BY at, rowid",
                    (thread,),
                ).fetchall()
            stored = [r[0] for r in rows]
            seen = stored + [s for s in seen if s not in stored]
        return tuple(seen)

    # -- decisions --------------------------------------------------------

    def floor(
        self,
        name: str,
        source: str,
        args: Any,
        thread: str | None,
        tool: Any = None,
        system: dict | None = None,
    ) -> Floor | None:
        """``ask`` for a call that acts outside the vault in a conversation
        that has read outside content; None otherwise."""
        if not acts_outside(name, source, args, tool, system):
            return None
        try:
            seen = self.sources(thread)
        except Exception as exc:  # noqa: BLE001 - fail closed
            log.warning("outside-content marks unreadable: %s", exc)
            return Floor("ask", FAILED_REASON, ())
        if not seen:
            return None
        return Floor("ask", reason_for(seen), seen)
