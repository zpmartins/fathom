"""What other tools can write into Fathom over MCP, and the calls that wait (F-028).

The ``write`` group of Fathom's MCP server (F-012) lets a coding agent such
as Claude Code file back what it learned while working in a repository:

- ``add_decision(page, decision, why)``: a dated line under
  ``## Recent decisions`` on a platform, initiative or community page;
- ``add_source(title, content, kind)``: a new immutable file under
  ``raw/<kind>/``, for the next ingest to read;
- ``update_action(action_id, done)``: tick or reopen a task.

Each call goes through the approval policy like any other. When the policy
says *ask*, the call is not refused: it is put in a queue
(``<home>/mcp_pending.json``) and the client gets
``{"status": "pending_approval", "approval_id": ...}`` at once. The owner
approves or rejects it in **Waiting for you** or with ``fathom mcp approve``;
an approved call runs then, as the owner, and the client reads the outcome
with ``approval_status(approval_id)``. A call nobody answers expires after
seven days. Nothing waits on an open connection.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import secrets
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from fathom.core.vault import Vault

QUEUE_FILE = "mcp_pending.json"
EXPIRE_DAYS = 7
KEEP_DONE_DAYS = 30  # answered calls stay this long for approval_status
WRITE_TOOLS = ("add_decision", "add_source", "update_action")
SUBJECT_DIRS = ("wiki/platforms/", "wiki/initiatives/", "wiki/communities/")
DECISIONS = "## Recent decisions"
MAX_TEXT = 2_000
MAX_SOURCE = 200_000


class WriteError(ValueError):
    """A write that cannot be made (a bad page, an empty text)."""


def _busy() -> None:
    """Never hold an MCP client (or the owner's click) for a whole agent turn."""
    from fathom.core.worklog import VaultBusy

    raise VaultBusy("Fathom is busy with a turn; try again in a minute")


# -- the writes ------------------------------------------------------------------


def _one_line(text: str, what: str, limit: int = MAX_TEXT) -> str:
    text = " ".join(str(text or "").split())
    if not text:
        raise WriteError(f"{what} is empty")
    if len(text) > limit:
        raise WriteError(f"{what} is longer than {limit} characters")
    return text


def _subject_page(vault: Vault, page: str) -> Path:
    from fathom.core.mcp_server import _ref
    from fathom.core.notes import resolve_page

    path = resolve_page(vault, _ref(page), prefer_subject=True)
    if path is None:
        raise WriteError(f"no page {page!r}")
    rel = path.relative_to(vault.root).as_posix()
    if not rel.startswith(SUBJECT_DIRS):
        raise WriteError(
            f"{rel} is not a platform, initiative or community page; "
            "decisions are filed on those"
        )
    if path.is_symlink() or not path.resolve().is_relative_to(vault.root.resolve()):
        raise WriteError(f"{rel} is outside the vault")
    return path


def add_decision(
    vault: Vault,
    page: str,
    decision: str,
    why: str | None = None,
    *,
    client: str = "mcp",
    today: date | None = None,
) -> str:
    """File a decision on a subject page, under ``## Recent decisions``."""
    from fathom.core.derived import refresh_derived
    from fathom.core.quick_capture import _insert

    today = today or date.today()
    text = _one_line(decision, "the decision")
    reason = _one_line(why, "why") if why and str(why).strip() else None
    who = _one_line(client, "the client", 80)
    for bad in ("[[", "]]", "<!--", "-->"):  # a client never writes links or blocks
        text = text.replace(bad, "")
        reason = reason.replace(bad, "") if reason else reason
    text = " ".join(text.split())
    reason = " ".join(reason.split()) if reason else reason
    if not text:
        raise WriteError("the decision is empty")
    line = f"- {today.isoformat()}: {text}" + (f" Why: {reason}" if reason else "")
    line += f" (filed by {who})"
    with vault.lock(on_wait=_busy):
        vault.commit_owner_edits()
        path = _subject_page(vault, page)
        rel = path.relative_to(vault.root).as_posix()
        path.write_text(
            _insert(path.read_text(encoding="utf-8"), DECISIONS, line), encoding="utf-8"
        )
        refresh_derived(vault, {rel}, today)
        vault.append_log("decision", f"[[{path.stem}]] ({who})", line, today=today)
        vault.commit(f"fathom: decision on {path.stem} (mcp:{who})")
    return f"Filed on [[{path.stem}]] under Recent decisions: {line[2:]}"


def add_source(
    vault: Vault,
    title: str,
    content: str,
    kind: str = "docs",
    *,
    client: str = "mcp",
    today: date | None = None,
) -> str:
    """Save a new raw source; the next ingest reads it into the wiki."""
    title = _one_line(title, "the title", 200)
    if not str(content or "").strip():
        raise WriteError("the content is empty")
    if len(content) > MAX_SOURCE:
        raise WriteError(f"the content is longer than {MAX_SOURCE} characters")
    who = _one_line(client, "the client", 80)
    with vault.lock(on_wait=_busy):
        vault.commit_owner_edits()
        try:
            path = vault.save_source(kind, title, content, today=today)
        except ValueError as e:
            raise WriteError(str(e)) from None
        rel = path.relative_to(vault.root).as_posix()
        vault.commit(f"fathom: source {path.stem} (mcp:{who})")
    return f"Saved {rel}; the next ingest reads it into the wiki."


def update_action(
    vault: Vault, action_id: str, done: bool, *, client: str = "mcp"
) -> str:
    """Tick or reopen a task by its id."""
    from fathom.core.actions import regenerate_actions, set_action_done

    action_id = str(action_id).strip().removeprefix("^").removeprefix("a-")
    who = _one_line(client, "the client", 80)
    with vault.lock(on_wait=_busy):
        vault.commit_owner_edits()
        try:
            path = set_action_done(vault, action_id, bool(done))
        except KeyError:
            raise WriteError(f"no task with id {action_id}") from None
        except ValueError as e:
            raise WriteError(str(e)) from None
        regenerate_actions(vault)
        vault.commit(
            f"fathom: task ^a-{action_id} {'done' if done else 'reopened'} (mcp:{who})"
        )
    rel = path.relative_to(vault.root).as_posix()
    return f"Marked ^a-{action_id} {'done' if done else 'open'} in {rel}"


def run_write(vault: Vault, tool: str, args: dict[str, Any], client: str) -> str:
    """Make one write call. Raises ``WriteError`` for a call that cannot be made."""
    a = {k: v for k, v in args.items() if v is not None}
    try:
        if tool == "add_decision":
            return add_decision(
                vault, a["page"], a["decision"], a.get("why"), client=client
            )
        if tool == "add_source":
            return add_source(
                vault, a["title"], a["content"], a.get("kind") or "docs", client=client
            )
        if tool == "update_action":
            return update_action(vault, a["action_id"], a["done"], client=client)
    except KeyError as e:
        raise WriteError(f"missing argument {e}") from None
    raise WriteError(f"unknown write tool {tool!r}")


# -- the queue of calls waiting for the owner ------------------------------------


@dataclass
class Pending:
    id: str
    tool: str
    args: dict[str, Any]
    client: str
    created: str
    status: str = "pending"  # pending, approved, rejected, failed, expired
    decided: str | None = None
    result: str | None = None
    reason: str | None = None  # why the policy asked
    extra: dict[str, Any] = field(default_factory=dict)


def _now() -> datetime:
    return datetime.now(UTC)


@contextlib.contextmanager
def _locked(home: Path) -> Iterator[Path]:
    home = Path(home)
    home.mkdir(parents=True, exist_ok=True)
    lock = home / (QUEUE_FILE + ".lock")
    fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield home / QUEUE_FILE
    finally:
        os.close(fd)


def _load(path: Path) -> list[Pending]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, json.JSONDecodeError):
        return []  # a broken queue file holds nothing that can be trusted
    out = []
    for d in data if isinstance(data, list) else []:
        with contextlib.suppress(TypeError):
            out.append(Pending(**d))
    return out


def _save(path: Path, items: list[Pending]) -> None:
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump([asdict(i) for i in items], f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _tidy(items: list[Pending], now: datetime) -> list[Pending]:
    """Expire old waiting calls; forget answered ones after a while."""
    keep = []
    for i in items:
        created = datetime.fromisoformat(i.created)
        if i.status == "pending" and now - created > timedelta(days=EXPIRE_DAYS):
            i.status, i.decided = "expired", now.isoformat()
        done = i.status != "pending" and i.decided
        if done and now - datetime.fromisoformat(i.decided) > timedelta(  # pyright: ignore[reportArgumentType] (decided is set once not pending)
            days=KEEP_DONE_DAYS
        ):
            continue
        keep.append(i)
    return keep


def enqueue(
    home: Path, tool: str, args: dict[str, Any], client: str, reason: str | None = None
) -> Pending:
    """Hold a write call for the owner. Returns the waiting item."""
    with _locked(home) as path:
        items = _tidy(_load(path), _now())
        known = {i.id for i in items}
        new_id = "m-" + secrets.token_hex(4)
        while new_id in known:
            new_id = "m-" + secrets.token_hex(4)
        item = Pending(
            id=new_id,
            tool=tool,
            args=args,
            client=client,
            created=_now().isoformat(),
            reason=reason,
        )
        items.append(item)
        _save(path, items)
    return item


def items(home: Path, status: str | None = "pending") -> list[Pending]:
    """The queued calls (default: those still waiting), oldest first."""
    with _locked(home) as path:
        all_items = _load(path)
        before = [asdict(i) for i in all_items]  # _tidy changes items in place
        tidy = _tidy(all_items, _now())
        if [asdict(i) for i in tidy] != before and path.exists():
            _save(path, tidy)
    return [i for i in tidy if status is None or i.status == status]


def get(home: Path, approval_id: str) -> Pending | None:
    return next((i for i in items(home, None) if i.id == approval_id), None)


def decide(
    home: Path,
    approval_id: str,
    approve: bool,
    run: Callable[[Pending], str],
) -> Pending:
    """Answer a waiting call. An approved call runs now (``run``); its
    outcome is kept for ``approval_status``. Raises ``KeyError`` for an
    unknown id and ``ValueError`` for one already answered."""
    with _locked(home) as path:
        queue = _tidy(_load(path), _now())
        item = next((i for i in queue if i.id == approval_id), None)
        if item is None:
            raise KeyError(approval_id)
        if item.status != "pending":
            raise ValueError(f"{approval_id} is already {item.status}")
        item.decided = _now().isoformat()
        if not approve:
            item.status, item.result = "rejected", "The owner rejected this call."
        else:
            from fathom.core.worklog import VaultBusy

            try:
                item.result = run(item)
                item.status = "approved"
            except VaultBusy:
                raise  # still waiting: nothing was written, nothing is saved
            except Exception as e:  # noqa: BLE001 - the outcome is the record
                item.status, item.result = "failed", f"Error: {e}"
        _save(path, queue)
    return item


def status_text(item: Pending | None, approval_id: str) -> str:
    """What ``approval_status`` answers a client."""
    if item is None:
        return json.dumps({"approval_id": approval_id, "status": "unknown"})
    out: dict[str, Any] = {
        "approval_id": item.id,
        "status": item.status,
        "tool": item.tool,
    }
    if item.result is not None:
        out["result"] = item.result
    if item.status == "pending":
        out["message"] = "Still waiting for the owner. Ask again later."
    return json.dumps(out, ensure_ascii=False)


# -- the owner's answer ----------------------------------------------------------


def answer(home: Path, approval_id: str, approve: bool) -> Pending:
    """The owner approves (the call runs now, as the owner) or rejects a
    waiting call; both are audited with ``approver: owner``."""
    from fathom.core.config import load_config
    from fathom.core.mcp_server import SOURCE, _audit
    from fathom.core.redaction import redactor_for, secret_values

    home = Path(home)
    vault = Vault(load_config(home).vault)

    def run(item: Pending) -> str:
        try:
            return run_write(vault, item.tool, item.args, item.client)
        except WriteError as e:
            raise WriteError(f"not done: {e}") from None

    item = decide(home, approval_id, approve, run)
    redact = redactor_for(secret_values(home))
    _audit(
        home,
        {
            "ts": _now().isoformat(),
            "agent": f"mcp-client:{item.client}",
            "source": SOURCE,
            "tool": item.tool,
            "args": redact(item.args),
            "decision": "allow" if approve else "deny",
            "approver": "owner",
            "approval_id": item.id,
            "outcome": item.status,
        },
    )
    return item


def describe(
    item: Pending, redact: Callable[[Any], Any] | None = None
) -> dict[str, Any]:
    """A waiting call as the web UI and ``fathom mcp pending`` show it (masked)."""
    redact = redact or (lambda x: x)
    a = item.args
    if item.tool == "add_decision":
        what = f"File a decision on {a.get('page')}: {a.get('decision')}" + (
            f" Why: {a['why']}" if a.get("why") else ""
        )
    elif item.tool == "add_source":
        size = len(str(a.get("content") or ""))
        what = f"Save a source ({a.get('kind') or 'docs'}): {a.get('title')} ({size} characters)"
    elif item.tool == "update_action":
        what = (
            f"Mark task ^a-{a.get('action_id')} {'done' if a.get('done') else 'open'}"
        )
    else:
        what = item.tool
    out = asdict(item)
    out["what"] = redact(what)
    out["args"] = redact(item.args)
    if item.tool == "add_source":
        content = str(item.args.get("content") or "")
        out["preview"] = redact(content[:1200]) + ("…" if len(content) > 1200 else "")
    return out
