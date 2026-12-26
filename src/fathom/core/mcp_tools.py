"""The tools each MCP server offers, and the owner's setting for each one.

``<home>/mcp_tools.json`` records every tool an MCP server has offered (its
name, description, a fingerprint of its description and input schema, when
it was first and last seen) and, per tool, the owner's **permission**:

- ``allow``: the tool runs without asking;
- ``ask``: each call waits for the owner (Waiting for you, or the terminal);
- ``deny``: the tool is blocked.

A tool with no permission set always asks. So does a tool whose description
or input schema changed since the owner set its permission (its fingerprint
no longer matches): a server that quietly changes what a tool says it does
must be looked at again. ``approvals.yaml`` can still block an MCP tool (a
``deny`` rule wins) or make it ask for some arguments (an ``ask`` rule with a
``when`` condition), but it can no longer let one run: only the per-tool
setting can (see :func:`combine`).

The inventory is written by Fathom itself whenever it starts a server (the
session's hub, ``fathom mcp-servers test``, Settings → MCP servers → Test).
Permissions are written only from the owner's own actions: Settings, the
CLI, and an "Always allow" / "Always deny" answer to an approval prompt.
Agents cannot reach this file (see ``settings_guard``).
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import logging
import os
import tempfile
import threading
from collections.abc import Callable, Iterable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, get_args

from fathom.core.config import ConfigError

FILE = "mcp_tools.json"
Permission = Literal["allow", "ask", "deny"]
PERMISSIONS: tuple[str, ...] = get_args(Permission)
State = Literal["unset", "set", "changed"]
log = logging.getLogger("fathom.mcp_tools")

_LOCK = threading.RLock()


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def schema_of(tool: Any) -> Any:
    """A tool's input schema as JSON data (a dict, or None when unknown)."""
    schema = getattr(tool, "args_schema", None)
    if schema is None or isinstance(schema, dict):
        return schema
    fn = getattr(schema, "model_json_schema", None)
    if callable(fn):
        try:
            return fn()
        except Exception:  # noqa: BLE001 - the fingerprint then covers the name only
            return None
    return None


def fingerprint(description: str, schema: Any) -> str:
    """A short hash of what a tool says it does and what it takes."""
    text = json.dumps(
        {"description": description or "", "schema": schema},
        sort_keys=True,
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


# -- the file ------------------------------------------------------------------------


def _path(home: Path) -> Path:
    return Path(home) / FILE


@contextlib.contextmanager
def _file_lock(home: Path) -> Iterator[None]:
    """A thread lock here and a ``flock`` across processes (the server's hub,
    ``fathom mcp-servers`` in a terminal)."""
    path = _path(home)
    with _LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path.with_name(path.name + ".lock"), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)


def load(home: Path) -> dict[str, Any]:
    """The whole file: ``{"servers": {name: {"tools": {tool: entry}}}}``.

    A missing file is empty; an unreadable one raises ``ConfigError``."""
    path = _path(home)
    if not path.exists():
        return {"servers": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(path, None, f"cannot read: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ConfigError(path, exc.lineno, f"invalid JSON: {exc.msg}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("servers", {}), dict):
        raise ConfigError(path, 1, "must hold an object with servers")
    data.setdefault("servers", {})
    for name, server in list(data["servers"].items()):
        if not isinstance(server, dict) or not isinstance(
            server.get("tools", {}), dict
        ):
            raise ConfigError(path, None, f"server {name!r} must hold tools")
        server.setdefault("tools", {})
        for tool, entry in server["tools"].items():
            if not isinstance(entry, dict):
                raise ConfigError(path, None, f"{name}/{tool} must be an object")
            perm = entry.get("permission")
            if perm is not None and perm not in PERMISSIONS:
                raise ConfigError(
                    path,
                    None,
                    f"{name}/{tool}: permission must be allow, ask or deny, got {perm!r}",
                )
    return data


def _save(home: Path, data: dict[str, Any]) -> None:
    path = _path(home)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False, sort_keys=True)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


# -- the inventory -------------------------------------------------------------------


def record_tools(
    home: Path,
    server: str,
    tools: Iterable[tuple[str, str, Any]],
    now: str | None = None,
    hints: dict[str, dict[str, bool]] | None = None,
) -> dict[str, Any]:
    """Record what ``server`` offers now: ``(name, description, schema)`` each.

    New tools are added (no permission: they ask), known ones get their
    description, fingerprint and ``last_seen`` updated, and tools the server
    no longer offers are marked ``gone`` (their permission is kept, in case
    they come back unchanged). ``hints`` keeps each tool's ``readOnlyHint``
    and ``destructiveHint``, for Settings → Tool decisions (F-044's test of
    what changes things reads them). Returns the server's entry."""
    now = now or _now()
    with _file_lock(home):
        data = load(home)
        entry = data["servers"].setdefault(server, {"tools": {}})
        known: dict[str, Any] = entry["tools"]
        seen: set[str] = set()
        for name, description, schema in tools:
            seen.add(name)
            t = known.setdefault(name, {"first_seen": now})
            never_listed = "fingerprint" not in t
            t["description"] = (description or "").strip()
            t["fingerprint"] = fingerprint(description, schema)
            t["last_seen"] = now
            t.pop("gone", None)
            if hints is not None and hints.get(name):
                t["hints"] = dict(hints[name])
            else:
                t.pop("hints", None)
            if never_listed and t.get("permission") in PERMISSIONS:
                # Set by name before the server was ever listed: the first
                # listing is what the setting covers.
                t["approved_fingerprint"] = t["fingerprint"]
        for name, t in known.items():
            if name not in seen:
                t["gone"] = True
        entry["listed_at"] = now
        _save(home, data)
        return entry


_HINTS = ("readOnlyHint", "destructiveHint")


def tool_hints(tool: Any) -> dict[str, bool]:
    """The server's read-only and destructive hints on ``tool``, when given."""
    meta = getattr(tool, "metadata", None) or {}
    return {k: meta[k] for k in _HINTS if isinstance(meta.get(k), bool)}


def recorder(home: Path) -> Callable[[str, list[Any]], None]:
    """An ``McpHub(on_tools=...)`` callback recording each started server's tools."""

    def record(server: str, tools: list[Any]) -> None:
        record_tools(
            home,
            server,
            [(t.name, t.description or "", schema_of(t)) for t in tools],
            hints={t.name: tool_hints(t) for t in tools},
        )

    return record


def forget_server(home: Path, server: str) -> None:
    """Drop a removed server's tools and settings."""
    with _file_lock(home):
        data = load(home)
        if data["servers"].pop(server, None) is not None:
            _save(home, data)


# -- permissions ---------------------------------------------------------------------


def state_of(entry: dict[str, Any]) -> State:
    """``set`` (the permission applies), ``unset`` or ``changed`` (the tool's
    description or schema changed since the permission was set)."""
    if entry.get("permission") not in PERMISSIONS:
        return "unset"
    if entry.get("approved_fingerprint") != entry.get("fingerprint"):
        return "changed"
    return "set"


def set_permissions(
    home: Path,
    server: str,
    permissions: dict[str, str | None],
    by: str = "owner",
) -> dict[str, Any]:
    """Set (or, with ``None``, clear) the permission of each named tool.

    A permission is tied to the tool as it is now (its fingerprint). A tool
    not listed yet is recorded by name; its first listing is what the
    setting then covers, and any later change makes it ask again. ``by`` says where the
    change came from (``web``, ``cli``, ``prompt``), for the record."""
    for tool, perm in permissions.items():
        if not isinstance(tool, str) or not tool:
            raise ValueError("a tool name is required")
        if perm is not None and perm not in PERMISSIONS:
            raise ValueError(
                f"{tool}: permission must be allow, ask, deny or none, got {perm!r}"
            )
    now = _now()
    with _file_lock(home):
        data = load(home)
        entry = data["servers"].setdefault(server, {"tools": {}})
        for tool, perm in permissions.items():
            t = entry["tools"].setdefault(tool, {"first_seen": now})
            if perm is None:
                for k in ("permission", "approved_fingerprint", "set_at", "set_by"):
                    t.pop(k, None)
                continue
            t["permission"] = perm
            t["approved_fingerprint"] = t.get("fingerprint")
            t["set_at"] = now
            t["set_by"] = by
        _save(home, data)
        return entry


def rows(home: Path, server: str) -> list[dict[str, Any]]:
    """The server's recorded tools, for Settings and the CLI, by name."""
    entry = load(home)["servers"].get(server) or {"tools": {}}
    out = []
    for name, t in sorted(entry["tools"].items()):
        state = state_of(t)
        out.append(
            {
                "name": name,
                "description": t.get("description", ""),
                # The setting that applies (None when unset or changed) and,
                # for a changed tool, the one the owner had set.
                "permission": t.get("permission") if state == "set" else None,
                "was": t.get("permission") if state == "changed" else None,
                "state": state,
                "gone": bool(t.get("gone")),
                "first_seen": t.get("first_seen"),
                "last_seen": t.get("last_seen"),
                "set_at": t.get("set_at"),
                "set_by": t.get("set_by"),
            }
        )
    return out


def listed_at(home: Path, server: str) -> str | None:
    entry = load(home)["servers"].get(server) or {}
    return entry.get("listed_at")


class ToolPermissions:
    """Hot-reloading reader of ``mcp_tools.json`` for the approval middleware.

    An unreadable file counts as no permissions at all (every MCP tool asks)."""

    def __init__(self, home: Path) -> None:
        self.home = Path(home)
        self._sig: tuple[int, ...] | None = None
        self._data: dict[str, Any] = {"servers": {}}
        self.last_error: str | None = None
        self._lock = threading.Lock()

    def _signature(self) -> tuple[int, ...] | None:
        try:
            st = _path(self.home).stat()
        except OSError:
            return None
        return (st.st_mtime_ns, st.st_size, st.st_ino, st.st_ctime_ns)

    def _current(self) -> dict[str, Any]:
        with self._lock:
            sig = self._signature()
            if sig != self._sig:
                try:
                    self._data = load(self.home)
                    self.last_error = None
                except ConfigError as exc:
                    self._data = {"servers": {}}
                    self.last_error = str(exc)
                self._sig = sig
            return self._data

    def state(self, server: str, tool: str) -> State:
        """``unset``, ``set`` or ``changed`` for one tool."""
        entry = (self._current()["servers"].get(server) or {}).get("tools", {})
        t = entry.get(tool)
        return "unset" if t is None else state_of(t)

    def decision(self, server: str, tool: str) -> tuple[str | None, str]:
        """``(permission, reason)``; ``None`` when unset or changed (it asks),
        except that a blocked tool stays blocked when it changes."""
        entry = (self._current()["servers"].get(server) or {}).get("tools", {})
        t = entry.get(tool)
        where = f"mcp:{server} {tool}"
        if t is None:
            return None, f"{where} has no setting yet: it asks (Settings → MCP servers)"
        state = state_of(t)
        if state == "unset":
            return None, f"{where} has no setting yet: it asks (Settings → MCP servers)"
        if state == "changed" and t["permission"] == "deny":
            # Blocked stays blocked, whatever the server changed.
            return "deny", f"tool setting: {where} → deny (it changed since)"
        if state == "changed":
            return None, (
                f"{where} changed since you set it to {t['permission']}: "
                "it asks until you review it (Settings → MCP servers)"
            )
        return t["permission"], f"tool setting: {where} → {t['permission']}"


def combine(
    decision: str,
    rule: str | None,
    reason: str,
    source: str,
    tool: str,
    perms: ToolPermissions | None,
    conditional: bool = False,
) -> tuple[str, str | None, str]:
    """The decision for a call once the per-tool setting is applied.

    Only for ``mcp:<server>`` sources; anything else is returned unchanged.
    The policy's ``deny`` always stands (approvals.yaml can still block a
    tool), and so does an ``ask`` from a rule with a ``when`` condition
    (``conditional``: it asks for some arguments, such as mail to outside
    addresses). Otherwise the tool's own setting decides, and a tool with no
    setting asks, whatever approvals.yaml would allow."""
    if not source.startswith("mcp:") or decision == "deny":
        return decision, rule, reason
    server = source.removeprefix("mcp:")
    if perms is None:
        perm, why = None, f"mcp:{server} {tool} has no setting yet: it asks"
    else:
        perm, why = perms.decision(server, tool)
    if perm is None:
        return "ask", "tool setting: not set", why
    if perm == "allow" and decision == "ask" and conditional:
        return decision, rule, reason
    return perm, f"tool setting: {perm}", why
