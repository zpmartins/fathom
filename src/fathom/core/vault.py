"""Vault: the user's knowledge base folder, kept in its own git repository."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import date
from importlib import resources
from importlib.resources.abc import Traversable
from pathlib import Path

from slugify import slugify

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows: in-process locking only
    fcntl = None  # type: ignore[assignment]

_KIND_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
_REQUIRED_IGNORES = [".index/", ".env", ".DS_Store"]
_IDENTITY = ["-c", "user.name=fathom", "-c", "user.email=fathom@localhost"]


class VaultError(Exception):
    pass


LOCK_FILE = "fathom.lock"


class _LockState:
    """One vault's lock in this process: threads queue on ``rlock``; the
    first holder takes the cross-process ``flock`` and the last one drops it."""

    def __init__(self) -> None:
        self.rlock = threading.RLock()
        self.depth = 0
        self.fd: int | None = None


_LOCKS: dict[Path, _LockState] = {}
_LOCKS_GUARD = threading.Lock()


def _lock_state(root: Path) -> _LockState:
    key = Path(root).resolve()
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(key, _LockState())


def slugify_title(title: str) -> str:
    return slugify(title, max_length=80, word_boundary=True)


def _copy_tree(src: Traversable, dst: Path) -> None:
    """Copy a resource tree without overwriting existing files."""
    dst.mkdir(parents=True, exist_ok=True)
    for entry in src.iterdir():
        target = dst / entry.name
        if entry.is_dir():
            _copy_tree(entry, target)
        elif not target.exists():
            target.write_bytes(entry.read_bytes())


def _unique(directory: Path, stem: str, suffix: str) -> Path:
    n = 1
    while True:
        name = f"{stem}{suffix}" if n == 1 else f"{stem}-{n}{suffix}"
        path = directory / name
        try:
            path.touch(exist_ok=False)  # atomic reservation: never overwrite
        except FileExistsError:
            n += 1
            continue
        return path


_OPEN_CAPTURE_RE = re.compile(r"^status:[ \t]*open[ \t]*$", re.MULTILINE)


def is_open_capture(path: Path) -> bool:
    """True for a capture file whose frontmatter still says ``status: open``."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            if f.readline() != "---\n":
                return False
            for line in f:  # the whole frontmatter, however long
                if line == "---\n":
                    return False
                if _OPEN_CAPTURE_RE.match(line.rstrip("\n")):
                    return True
    except OSError:
        return False
    return False


class Vault:
    def __init__(self, root: Path):
        self.root = Path(root)

    # -- git plumbing -------------------------------------------------
    def _run(self, *args: str, identity: bool = False) -> str:
        cmd = ["git", *(_IDENTITY if identity else []), *args]
        try:
            res = subprocess.run(
                cmd, cwd=self.root, check=True, capture_output=True, text=True
            )
        except subprocess.CalledProcessError as e:
            raise VaultError(f"git {' '.join(args)} failed: {e.stderr.strip()}") from e
        return res.stdout.strip()

    def _require_repo(self) -> None:
        if not (self.root / ".git").exists():
            raise VaultError(f"{self.root} is not a git repository; run `fathom init`")

    def _needs_identity(self) -> bool:
        res = subprocess.run(
            ["git", "config", "user.email"],
            cwd=self.root,
            capture_output=True,
            text=True,
            check=False,
        )
        return not res.stdout.strip()

    # -- locking ------------------------------------------------------
    @contextmanager
    def lock(self, on_wait: Callable[[], None] | None = None) -> Iterator[None]:
        """Hold the vault for one unit of work (a turn and its commits).

        ``fathom serve`` and ``fathom chat`` share the vault repository; a
        ``git add -A`` in one would sweep the other's half-done edits into its
        own commit. Each unit takes an exclusive ``flock`` on
        ``.git/fathom.lock`` (other processes) and a re-entrant lock (other
        threads); nested ``lock()`` calls in the same thread are free.
        ``on_wait`` is called once if the vault is busy, before blocking.
        """
        state = _lock_state(self.root)
        waited = False

        def wait() -> None:
            nonlocal waited
            if not waited and on_wait is not None:
                waited = True
                on_wait()

        if not state.rlock.acquire(blocking=False):
            wait()
            state.rlock.acquire()
        try:
            if state.depth == 0:
                state.fd = self._flock(wait)
            state.depth += 1
            try:
                yield
            finally:
                state.depth -= 1
                if state.depth == 0 and state.fd is not None:
                    os.close(state.fd)  # releases the flock
                    state.fd = None
        finally:
            state.rlock.release()

    def _flock(self, wait: Callable[[], None]) -> int | None:
        git_dir = self.root / ".git"
        if fcntl is None or not git_dir.is_dir():
            return None  # no repository yet (init) or no flock: threads only
        fd = os.open(git_dir / LOCK_FILE, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                wait()
                fcntl.flock(fd, fcntl.LOCK_EX)
        except BaseException:
            os.close(fd)
            raise
        return fd

    # -- public API ---------------------------------------------------
    def init(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        _copy_tree(
            resources.files("fathom.resources").joinpath("vault_template"), self.root
        )
        if not (self.root / ".git").exists():
            self._run("init", "-b", "main")
        self._ensure_gitignore()
        if not self._has_commits():
            self.commit("vault: init")

    def _ensure_gitignore(self) -> None:
        path = self.root / ".gitignore"
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        have = {line.strip() for line in text.splitlines()}
        missing = [e for e in _REQUIRED_IGNORES if e not in have]
        if missing:
            if text and not text.endswith("\n"):
                text += "\n"
            path.write_text(text + "\n".join(missing) + "\n", encoding="utf-8")

    def _has_commits(self) -> bool:
        return (
            subprocess.run(
                ["git", "rev-parse", "--verify", "-q", "HEAD"],
                cwd=self.root,
                capture_output=True,
                check=False,
            ).returncode
            == 0
        )

    def is_dirty(self) -> bool:
        self._require_repo()
        return bool(self._run("status", "--porcelain"))

    def changed_paths(self) -> set[str]:
        """Vault-relative POSIX paths git sees as changed (untracked files too)."""
        self._require_repo()
        res = subprocess.run(
            ["git", "status", "--porcelain", "-z", "--untracked-files=all"],
            cwd=self.root,
            check=True,
            capture_output=True,
        )
        entries = res.stdout.decode("utf-8", errors="replace").split("\0")
        paths: set[str] = set()
        i = 0
        while i < len(entries):
            entry = entries[i]
            i += 1
            if len(entry) < 4:
                continue
            paths.add(entry[3:])
            if entry[0] in "RC" or entry[1] in "RC":
                if i < len(entries) and entries[i]:
                    paths.add(entries[i])  # the original path follows
                i += 1
        return paths

    def commit(self, message: str) -> str | None:
        """Commit every change except open meeting captures.

        A capture is typed into line by line while other work commits, without
        the vault lock (typing must never wait for an agent's turn). So an
        open capture stays out of every commit; it is committed once, whole,
        by the commit that seals it.
        """
        self._require_repo()
        with self.lock():
            if not self.is_dirty():
                return None
            self._run("add", "-A")
            self._unstage_open_captures()
            if self._nothing_staged():
                return None
            self._run("commit", "-m", message, identity=self._needs_identity())
            return self._run("rev-parse", "HEAD")

    def _unstage_open_captures(self) -> None:
        staged = self._run(
            "diff", "--cached", "--name-only", "--no-renames", "--", "raw/meetings"
        )
        has_commits: bool | None = None
        for rel in staged.splitlines():
            if not rel.endswith(".capture.md") or not is_open_capture(self.root / rel):
                continue
            if has_commits is None:
                has_commits = self._has_commits()
            if has_commits:
                self._run("reset", "-q", "HEAD", "--", rel)
            else:
                self._run("rm", "-q", "--cached", "--", rel)

    def _nothing_staged(self) -> bool:
        return (
            subprocess.run(
                ["git", "diff", "--cached", "--quiet"],
                cwd=self.root,
                capture_output=True,
                check=False,
            ).returncode
            == 0
        )

    def head(self) -> str | None:
        """The sha of the latest commit, or None before the first one."""
        self._require_repo()
        return self._run("rev-parse", "HEAD") if self._has_commits() else None

    def commit_owner_edits(self) -> str | None:
        return self.commit("owner edits")

    def append_log(
        self, op: str, title: str, body: str = "", today: date | None = None
    ) -> None:
        today = today or date.today()
        log = self.root / "wiki" / "log.md"
        log.parent.mkdir(parents=True, exist_ok=True)
        existing = log.read_text(encoding="utf-8") if log.exists() else ""
        if existing and not existing.endswith("\n"):
            existing += "\n"
        entry = f"## [{today.isoformat()}] {op} | {title}\n"
        if body:
            entry += f"\n{body.rstrip()}\n"
        log.write_text(existing + entry, encoding="utf-8")

    def save_source(
        self, kind: str, title: str, content: str, today: date | None = None
    ) -> Path:
        if not _KIND_RE.fullmatch(kind):
            raise ValueError(f"invalid source kind: {kind!r}")
        today = today or date.today()
        directory = self.root / "raw" / kind
        directory.mkdir(parents=True, exist_ok=True)
        slug = slugify_title(title) or "untitled"
        path = _unique(directory, f"{today.isoformat()}-{slug}", ".md")
        # raw/ is immutable, so frontmatter strings are always JSON-quoted (a
        # valid YAML double-quoted scalar): titles like No, ~, 123 or a date
        # must never be stored as bool/null/number/date.
        title_q = json.dumps(" ".join(title.split()), ensure_ascii=False)
        kind_q = json.dumps(kind, ensure_ascii=False)
        front = (
            f"---\ntitle: {title_q}\nkind: {kind_q}\n"
            f"saved: {today.isoformat()}\n---\n\n"
        )
        try:
            path.write_text(front + content, encoding="utf-8")
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        return path

    def virtual_path(self, path: Path) -> str:
        """The ``/vault/...`` path agents use for a file inside this vault."""
        return "/vault/" + Path(path).relative_to(self.root).as_posix()

    def ingest_file(self, src: Path, kind: str = "docs") -> Path:
        if not _KIND_RE.fullmatch(kind):
            raise ValueError(f"invalid source kind: {kind!r}")
        src = Path(src)
        directory = self.root / "raw" / kind
        directory.mkdir(parents=True, exist_ok=True)
        dest = _unique(directory, src.stem, src.suffix)
        try:
            shutil.copyfile(src, dest)
        except BaseException:
            dest.unlink(missing_ok=True)
            raise
        return dest
