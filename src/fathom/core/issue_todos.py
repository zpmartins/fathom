"""Two-way issue to-dos (F-048).

A to-do that names an issue of your issue tracker, ``- [ ] Ship the export 🎫
ABC-123 ^a-xxxx`` (``issue ABC-123`` or ``ticket ABC-123`` in quick capture
becomes ``🎫 ABC-123``), is linked to it:

- **Tracker → Fathom.** Each check (``issue_todos.schedule``, every 30 minutes
  by default, or Check now) reads the status of every open linked to-do's
  issue; an issue in a *done* status ticks the to-do, committed as
  ``fathom: action <id> done (issue ABC-123: Done)``.
- **Fathom → tracker.** A linked to-do you ticked whose issue is not done is
  offered in Waiting for you: "ABC-123 is In Review". **Move to done** makes
  the issue's move into a done status; **Not now** drops the offer for that
  to-do for good. Nothing is written to the tracker without that press.

No model is involved and Fathom knows no tracker by name (ADR-0018): which MCP
server and tools to call, and where the status is in their replies, come from
``issue_todos.source`` (Settings → Integrations → Connections). Only the
status is read; the issue's text never enters the vault or a model. A tool set
to Block in Settings → MCP servers is not called. In dummy mode a dummy
tracker, ``<home>/dummy-issues.json``, answers.

State: ``<home>/issue-todos.json`` (0600) keeps the last check, its results,
the offers that wait and the to-dos already answered.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import logging
import os
import re
import secrets
import tempfile
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fathom.core.actions import ActionItem, scan_actions
from fathom.core.config import FathomConfig, load_config
from fathom.core.connections import fill
from fathom.core.vault import Vault

JOB_ID = "fathom:issue-todos"
STATE_FILE = "issue-todos.json"
DUMMY_FILE = "dummy-issues.json"
DUMMY_SERVER = "dummy tracker"
MAX_ISSUES = 50  # read per check; the rest wait for the next one
RESULTS_KEPT = 20
ANSWERED_KEPT = 2000
# ABC-123, #123, team/repo#123 or INC0012345: how trackers write an issue.
_KEY = (
    r"(?:[A-Z][A-Z0-9_]{1,9}-\d{1,7}|[A-Z]{2,10}\d{3,10}"
    r"|(?:[\w.-]{1,60}/[\w.-]{1,60})?#\d{1,9})"
)
KEY_RE = re.compile(rf"🎫 ({_KEY})(?![\w-])")
CAPTURE_RE = re.compile(rf"(?<![\w🎫])(?i:issue|ticket)[:\s]+({_KEY})(?![\w-])")
NO_SOURCE = (
    "no issue tracker to read: pick an MCP server and its tools under Settings → "
    "Integrations → Connections → Issue tracker (issue_todos.source in config.yaml)"
)
DUMMY_SPEC: dict[str, Any] = {
    "server": DUMMY_SERVER,
    "get": {"tool": "get", "status": "status", "category": "category"},
    "transitions": {"tool": "transitions", "items": "transitions", "id": "id", "name": "name", "category": "category"},
    "transition": {"tool": "transition"},
    "done": ["done"],
}
log = logging.getLogger("fathom.issue_todos")


class IssueError(Exception):
    """The issue tracker could not be read or changed."""


@dataclass
class Offer:
    id: str
    action: str  # the to-do's id
    key: str
    text: str  # the to-do's text
    status: str  # the issue's status when offered
    created: str


@dataclass
class Result:
    ticked: int = 0
    offered: int = 0
    failed: int = 0
    lines: list[str] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return asdict(self)


def key_of(text: str) -> str | None:
    m = KEY_RE.search(text)
    return m[1] if m else None


def mark_keys(text: str) -> str:
    """``issue ABC-123`` in a capture becomes ``🎫 ABC-123``."""
    return CAPTURE_RE.sub(lambda m: f"🎫 {m[1]}", text)


def linked(vault: Vault) -> list[tuple[ActionItem, str]]:
    return [(it, k) for it in scan_actions(vault) if (k := key_of(it.text))]


# -- where the tracker is ----------------------------------------------------------------


def source(home: Path, cfg: FathomConfig | None = None) -> dict[str, Any] | None:
    from fathom.core import dummy

    if dummy.enabled():
        return dict(DUMMY_SPEC)
    cfg = cfg or load_config(Path(home))
    src = cfg.issue_todos.source
    return src.model_dump(exclude_none=True) if src is not None else None


def _pick(item: Any, path: str | None) -> Any:
    if not path:
        return None
    for part in path.split("."):
        if not isinstance(item, dict):
            return None
        item = item.get(part)
    return item


def _values(key: str, **more: str) -> dict[str, Any]:
    """What the argument templates may use for one issue."""
    m = re.search(r"\d+$", key)
    return {"key": key, "number": int(m[0]) if m else key, **more}


class _Tracker:
    """The tracker's calls, through one MCP hub (or the dummy tracker)."""

    def __init__(self, home: Path, cfg: FathomConfig, spec: dict[str, Any], stack: contextlib.ExitStack):
        self.home, self.cfg, self.spec, self.stack = home, cfg, spec, stack
        self.hub: Any = None

    def _call(self, which: str, values: dict[str, Any]) -> Any:
        part = self.spec[which]
        if self.spec["server"] == DUMMY_SERVER:
            return _dummy_call(self.home, which, values)
        from fathom.core.connections import blocked

        if blocked(self.home, self.spec["server"], part["tool"]):
            raise IssueError(f"{self.spec['server']}/{part['tool']} is set to Block in Settings → MCP servers")
        if self.hub is None:
            from fathom.core.doctor import open_hub

            self.hub = self.stack.enter_context(open_hub(self.home, self.cfg))
        text = self.hub.call_full(
            self.spec["server"], part["tool"], fill(dict(part.get("args") or {}), values), max_chars=200_000
        )
        if text.startswith("Error:"):
            raise IssueError(text.removeprefix("Error:").strip()[:200] or "the tracker refused it")
        try:
            return json.loads(text) if text.strip() else {}
        except ValueError:
            if which == "transition":
                return {}  # a write that answers in words went through
            raise IssueError(f"{part['tool']} did not answer in JSON") from None

    def _is_done(self, value: Any) -> bool:
        return str(value or "").strip().lower() in {str(d).strip().lower() for d in self.spec["done"]}

    def status(self, key: str) -> tuple[str, bool]:
        """``(status name, done)``: done by the status's group when the
        tracker has one, else by its name."""
        data = self._call("get", _values(key))
        g = self.spec["get"]
        name = _pick(data, g.get("status"))
        category = _pick(data, g.get("category"))
        if not isinstance(name, str) and not isinstance(category, str):
            raise IssueError(f"no status for {key} in the reply")
        return _clean(name or category), self._is_done(category if isinstance(category, str) else name)

    def move_to_done(self, key: str) -> str:
        t = self.spec.get("transitions")
        if not t:  # the write itself sets a done status
            self._call("transition", _values(key))
            return "done"
        data = self._call("transitions", _values(key))
        items = data if t.get("items", ".") == "." else _pick(data, t.get("items"))
        for item in items if isinstance(items, list) else []:
            if self._is_done(_pick(item, t.get("category"))):
                tid = _pick(item, t.get("id", "id"))
                if tid is None:
                    continue
                self._call("transition", _values(key, transition=str(tid)))
                return _clean(_pick(item, t.get("name", "name")) or "done")
        raise IssueError(f"{key} has no move into a done status that you can make")


def _plain(text: str) -> str:
    return KEY_RE.sub("", text).strip()[:80]


def _clean(value: Any) -> str:
    """A status name as plain words (it lands in a commit message)."""
    return " ".join(re.sub(r"[^\w .&/-]", " ", str(value)).split())[:40] or "?"


# -- state ----------------------------------------------------------------------


@contextlib.contextmanager
def _locked(home: Path) -> Iterator[dict[str, Any]]:
    path = Path(home) / STATE_FILE
    with (Path(home) / ".issue-todos.lock").open("a") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            try:
                state = json.loads(path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                state = {}
            except (OSError, ValueError):
                state = {}
            if not isinstance(state, dict):
                state = {}
            state.setdefault("last_check", None)
            state.setdefault("results", [])
            state.setdefault("pending", [])
            state.setdefault("answered", [])
            yield state
            fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".issue-todos.", suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as out:
                    json.dump(state, out, ensure_ascii=False, indent=1)
                os.chmod(tmp, 0o600)
                os.replace(tmp, path)
            except BaseException:
                with contextlib.suppress(OSError):
                    os.unlink(tmp)
                raise
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def load_state(home: Path) -> dict[str, Any]:
    with _locked(home) as state:
        return json.loads(json.dumps(state))


def offers(home: Path) -> list[Offer]:
    fields = set(Offer.__dataclass_fields__)
    out = []
    for d in load_state(home)["pending"]:
        with contextlib.suppress(TypeError):
            out.append(Offer(**{k: v for k, v in d.items() if k in fields}))
    return out


def count(home: Path) -> int:
    try:
        return len(offers(home))
    except OSError:
        return 0


# -- the check ------------------------------------------------------------------


def run_check(home: Path, now: datetime | None = None, dry_run: bool = False) -> Result:
    """Tick to-dos whose issue is done; offer to move issues of ticked
    to-dos. Raises ``IssueError`` when the tracker cannot be used at all."""
    from fathom.core.actions import set_action_done
    from fathom.core.derived import refresh_derived

    home = Path(home)
    now = now or datetime.now(UTC)
    cfg = load_config(home)
    spec = source(home, cfg)
    if spec is None:
        raise IssueError(NO_SOURCE)
    vault = Vault(cfg.vault)
    result = Result()
    state = load_state(home)
    answered = set(state["answered"])
    offered = {o["action"] for o in state["pending"]}
    todo = [
        (it, k)
        for it, k in linked(vault)
        if not it.done or (it.id not in answered and it.id not in offered)
    ][:MAX_ISSUES]
    new_offers: list[Offer] = []
    with contextlib.ExitStack() as stack:
        tracker = _Tracker(home, cfg, spec, stack)
        for it, key in todo:
            try:
                status, done = tracker.status(key)
            except IssueError as e:
                result.failed += 1
                result.lines.append(f"{key}: not read: {e}")
                continue
            if not it.done and done:
                if dry_run:
                    result.lines.append(f"{key} is {status}: would tick '{_plain(it.text)}'")
                    result.ticked += 1
                    continue
                with vault.lock():
                    vault.commit_owner_edits()
                    try:
                        path = set_action_done(vault, it.id, True)
                    except (KeyError, ValueError) as e:
                        result.failed += 1
                        result.lines.append(f"{key}: to-do {it.id} not ticked: {e}")
                        continue
                    refresh_derived(vault, {path.relative_to(vault.root).as_posix()})
                    vault.commit(f"fathom: action {it.id} done (issue {key}: {status})")
                result.ticked += 1
                result.lines.append(f"{key} is {status}: ticked '{_plain(it.text)}'")
            elif it.done and not done:
                result.offered += 1
                result.lines.append(f"{key} is {status}: offered to move it to done")
                new_offers.append(
                    Offer(
                        id="j-" + secrets.token_hex(4),
                        action=it.id,
                        key=key,
                        text=KEY_RE.sub("", it.text).strip()[:200],
                        status=status,
                        created=now.isoformat(timespec="seconds"),
                    )
                )
            elif it.done and done:
                answered.add(it.id)  # both done: nothing to offer, ever
    if dry_run:
        return result
    with _locked(home) as st:
        have = {o["action"] for o in st["pending"]}
        st["pending"] += [asdict(o) for o in new_offers if o.action not in have]
        st["answered"] = sorted(set(st["answered"]) | answered)[-ANSWERED_KEPT:]
        st["last_check"] = now.isoformat(timespec="seconds")
        st["results"] = ([*result.lines] + st["results"])[:RESULTS_KEPT]
    return result


def answer(home: Path, offer_id: str, accept: bool) -> str:
    """Move the issue to done (accept) or drop the offer. Raises ``KeyError``
    for an unknown offer and ``IssueError`` when the tracker refuses (it still waits)."""
    home = Path(home)
    found = next((o for o in offers(home) if o.id == offer_id), None)
    if found is None:
        raise KeyError(offer_id)
    if accept:
        cfg = load_config(home)
        spec = source(home, cfg)
        if spec is None:
            raise IssueError(NO_SOURCE)
        with contextlib.ExitStack() as stack:
            name = _Tracker(home, cfg, spec, stack).move_to_done(found.key)
        done = f"{found.key} moved to {name}"
    else:
        done = f"{found.key} left as it is"
    with _locked(home) as st:
        st["pending"] = [o for o in st["pending"] if o.get("id") != offer_id]
        st["answered"] = sorted({*st["answered"], found.action})[-ANSWERED_KEPT:]
        st["results"] = [done, *st["results"]][:RESULTS_KEPT]
    return done


# -- the schedule ---------------------------------------------------------------


def wanted_schedule(cfg: Any) -> str | None:
    jt = getattr(cfg, "issue_todos", None)
    return jt.schedule if jt is not None and jt.enabled else None


def scheduled_check(home: Path) -> None:
    try:
        run_check(home)
    except IssueError as e:
        log.warning("Issue to-dos: %s", e)
        with _locked(home) as st:
            st["results"] = [f"the check could not run: {e}", *st["results"]][:RESULTS_KEPT]
    except Exception:
        log.exception("Issue to-dos check failed")


# -- the dummy tracker ---------------------------------------------------------------


def _dummy_load(home: Path) -> dict[str, Any]:
    try:
        data = json.loads((Path(home) / DUMMY_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def set_dummy(home: Path, key: str, status: str, done: bool) -> None:
    """Put an issue in the dummy tracker (``fathom issue-todos dummy``)."""
    if not re.fullmatch(_KEY, key):
        raise IssueError(f"{key!r} is not an issue key such as ABC-123")
    data = _dummy_load(home)
    data[key] = {"status": status, "category": "done" if done else "indeterminate"}
    path = Path(home) / DUMMY_FILE
    path.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.chmod(path, 0o600)


def _dummy_call(home: Path, which: str, values: dict[str, str]) -> Any:
    data = _dummy_load(home)
    issue = data.get(values["key"])
    if issue is None:
        raise IssueError(f"issue {values['key']} does not exist (dummy tracker)")
    if which == "get":
        return issue
    if which == "transitions":
        return {"transitions": [{"id": "31", "name": "Done", "category": "done"}]}
    set_dummy(home, values["key"], "Done", True)
    return {}
