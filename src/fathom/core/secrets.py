"""Secret storage in ``<home>/.env`` (mode 0600); values are never logged."""

from __future__ import annotations

import contextlib
import fcntl
import io
import json
import os
import re
import tempfile
import threading
from collections.abc import Iterable, Iterator
from pathlib import Path

from dotenv import dotenv_values
from dotenv.parser import parse_stream

from fathom.core.config import ensure_home


class Secrets:
    """Read-only view over ``<home>/.env`` with process env as fallback."""

    def __init__(self, home: Path) -> None:
        self._path = Path(home) / ".env"

    def get(self, name: str) -> str | None:
        if self._path.exists():
            value = dotenv_values(self._path).get(name)
            if value:
                return value
        return os.environ.get(name) or None

    def is_set(self, name: str) -> bool:
        return self.get(name) is not None

    def env_items(self) -> dict[str, str]:
        """Non-empty ``.env`` entries, name -> value. Never log or print it."""
        if not self._path.exists():
            return {}
        return {k: v for k, v in dotenv_values(self._path).items() if v}

    def known_values(self, extra_names: Iterable[str] = ()) -> set[str]:
        """Every ``.env`` value, every value removed or replaced since (they may
        still sit in old pages, chats and commits), and the resolved values of
        ``extra_names``."""
        values: set[str] = set(retired_values(self._path.parent))
        if self._path.exists():
            values.update(v for v in dotenv_values(self._path).values() if v)
        for name in extra_names:
            found = self.get(name)
            if found:
                values.add(found)
        return values

    def __repr__(self) -> str:
        return f"Secrets(path={str(self._path)!r})"


RETIRED_FILE = ".env.retired"
LOCK_FILE = ".env.lock"
_THREAD_LOCK = threading.Lock()  # not reentrant, as the flock is not


@contextlib.contextmanager
def env_lock(home: Path) -> Iterator[None]:
    """Held by every writer of ``.env`` and ``.env.retired``: the CLI, the
    web UI and a routine may change secrets at once, and a lost update
    would drop a value from the masking."""
    path = Path(home) / LOCK_FILE
    with _THREAD_LOCK:
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)  # releases the flock


def _atomic_write(path: Path, text: str) -> None:
    """Write ``text`` to ``path`` (mode 0600) by rename: a reader never sees
    half a file. A symlink is kept: its target is replaced."""
    if path.is_symlink():
        path = path.resolve()
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f"{path.name}.", suffix=".tmp")
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def retired_values(home: Path) -> list[str]:
    """Secret values removed or replaced in ``.env``: still masked everywhere."""
    path = Path(home) / RETIRED_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return (
        [v for v in data if isinstance(v, str) and v] if isinstance(data, list) else []
    )


def _retire(home: Path, values: Iterable[str]) -> None:
    """Remember ``values`` so the redaction keeps masking them (file 0600)."""
    new = [v for v in values if v]
    if not new:
        return
    path = Path(home) / RETIRED_FILE
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = None
        if not isinstance(data, list):
            # Rewriting it would drop every value it holds from the masking.
            raise ValueError(
                f"{path} is not a JSON list of strings; fix it before changing secrets"
            )
    kept = retired_values(home)
    merged = kept + [v for v in new if v not in kept]
    if merged == kept:
        return
    _atomic_write(path, json.dumps(merged) + "\n")


def _bindings(text: str) -> list:
    """The ``.env`` text as python-dotenv parses it: one binding per entry,
    with the original text (multi-line values, comments) kept as written."""
    return list(parse_stream(io.StringIO(text)))


def _quote(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("'", "\\'")
    return f"'{escaped}'"


def _write_env(path: Path, text: str) -> None:
    _atomic_write(path, text)


def _entries_without(text: str, name: str) -> tuple[str, list[str]]:
    """``text`` without the entries for ``name`` (each whole, multi-line ones
    too), and the values those entries held."""
    kept: list[str] = []
    removed: list[str] = []
    for b in _bindings(text):
        if b.key == name:
            if b.value:
                removed.append(b.value)
            continue
        kept.append(b.original.string)
    out = "".join(kept)
    return out, removed


def set_secret(home: Path, name: str, value: str) -> None:
    """Upsert ``name`` in ``home/.env`` and force mode 0600.

    A value it replaces is remembered (``.env.retired``), so it stays masked
    wherever an old copy of it remains."""
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        raise ValueError(f"invalid secret name: {name!r}")
    home = ensure_home(Path(home))
    with env_lock(home):
        _set(home, name, value)


def _set(home: Path, name: str, value: str) -> None:
    path = home / ".env"
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    new_line = f"{name}={_quote(value)}\n"
    out: list[str] = []
    old: list[str] = []
    placed = False
    for b in _bindings(text):
        if b.key != name:
            out.append(b.original.string)
            continue
        if b.value:
            old.append(b.value)
        if not placed:  # the first entry is replaced where it stands
            out.append(new_line)
            placed = True
    rest = "".join(out)
    if not placed:
        if rest and not rest.endswith("\n"):
            rest += "\n"
        rest += new_line
    elif not rest.endswith("\n"):
        rest += "\n"
    _retire(home, [v for v in old if v != value])
    _write_env(path, rest)


def secret_status(home: Path, referenced: list[str]) -> dict[str, bool]:
    """Secret name -> is it set. Names only: the referenced env vars plus any in ``.env``."""
    home = Path(home)
    names = set(referenced)
    env = home / ".env"
    if env.exists():
        names.update(dotenv_values(env))
    secrets = Secrets(home)
    return {n: secrets.is_set(n) for n in sorted(names)}


def unset_secret(home: Path, name: str) -> bool:
    """Remove ``name`` from ``home/.env``; False when it was not there.

    The removed value is remembered (``.env.retired``), so it stays masked
    wherever an old copy of it remains (pages, chats, commits, logs)."""
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        raise ValueError(f"invalid secret name: {name!r}")
    path = Path(home) / ".env"
    if not path.exists():
        return False
    with env_lock(home):
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        rest, old = _entries_without(text, name)
        if rest == text:
            return False
        _retire(Path(home), old)
        _write_env(path, rest)
        return True


def in_env_file(home: Path, name: str) -> bool:
    """Is ``name`` stored in ``home/.env`` (not only in the process env)?"""
    path = Path(home) / ".env"
    return path.exists() and bool(dotenv_values(path).get(name))
