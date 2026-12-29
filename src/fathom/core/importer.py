"""Import an existing notes archive (F-017): Obsidian, Notion, or plain Markdown.

``plan_import`` reads a folder or a ``.zip`` without changing anything and
says what would be copied and what is skipped (and why). ``run_import``
copies the notes and their attachments into ``raw/imports/<batch>/``
(sources are kept as they came; the librarian builds wiki pages from them)
and commits them in one commit. The librarian is then asked to ingest the
notes one at a time (``fathom import continue``, or from the web UI's chat):
which notes are done is kept in ``<home>/imports.json``, so an import can be
stopped and picked up again.

An archive that was imported before (the same name, or mostly the same notes)
is never copied again without asking: ``find_repeats`` says which imports it
repeats and what each choice would do, and ``run_import`` needs one of
``MODES``: ``merge`` it into that import, ``duplicate`` it into a folder of its
own, or ``replace`` that import with it.

Nothing is followed outside the archive: symlinks are skipped, zip entries
with absolute paths or ``..`` are refused, and sizes are capped. A file that
holds a known secret value is skipped (by name only), since the vault is a
git repository that may be backed up elsewhere.
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import unicodedata
import uuid
import zipfile
import zlib
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any, NamedTuple

from fathom.core.vault import Vault

NOTE_SUFFIXES = {".md", ".markdown", ".txt"}
ATTACHMENT_SUFFIXES = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".pdf", ".csv",
    ".docx", ".xlsx", ".pptx", ".vtt",
}  # fmt: skip
SKIP_DIRS = {".obsidian", ".trash", ".git", ".logseq", "node_modules", "__MACOSX"}
MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_TOTAL_BYTES = 500 * 1024 * 1024
MAX_FILES = 20_000
STATE_FILE = "imports.json"
TEXT_ATTACHMENTS = {".csv", ".vtt", ".svg"}  # checked for secrets like notes
CLAIM_TTL_S = 6 * 3600  # a note being ingested is not handed out again for this long
_NOTION_ID = re.compile(r"\s+[0-9a-f]{32}$")
_BATCH_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,80}$")


MODES = ("merge", "duplicate", "replace")
_SAMPLE = 20  # file names shown per list in a preview


class ImportError_(ValueError):
    """An archive that cannot be imported; the message names no file contents."""


class RepeatImport(ImportError_):
    """The archive was imported before, and nobody said what to do about it."""

    def __init__(self, batch: str):
        super().__init__(
            f"this was imported before, into raw/imports/{batch}: "
            "choose merge, duplicate or replace"
        )
        self.batch = batch


@dataclass
class Item:
    source: str  # path inside the archive (posix)
    target: str  # path under raw/imports/<batch>/ (posix)
    size: int
    kind: str  # "note" | "attachment"


@dataclass
class Plan:
    name: str
    style: str  # obsidian | notion | markdown
    items: list[Item] = field(default_factory=list)
    skipped: list[dict[str, str]] = field(default_factory=list)
    entries: dict[str, Any] = field(default_factory=dict, repr=False)
    archive: Any = field(default=None, repr=False)  # an open zip, if any

    def close(self) -> None:
        if self.archive is not None:
            self.archive.close()
            self.archive = None

    @property
    def notes(self) -> list[Item]:
        return [i for i in self.items if i.kind == "note"]

    def summary(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "style": self.style,
            "notes": len(self.notes),
            "attachments": len(self.items) - len(self.notes),
            "bytes": sum(i.size for i in self.items),
            "skipped": self.skipped,
            "sample": [i.target for i in self.notes[:20]],
        }


def _clean_part(part: str, style: str, *, is_file: bool) -> str:
    part = unicodedata.normalize("NFC", part)
    if style == "notion":
        # Only a file has a suffix: "v1.2 Plan <id>" is a folder name, whole.
        suffix = PurePosixPath(part).suffix if is_file else ""
        stem = part[: len(part) - len(suffix)] if suffix else part
        part = _NOTION_ID.sub("", stem) + suffix
    part = re.sub(r"[\x00-\x1f\x7f/\\:*?\"<>|]", "-", part).strip(" .")
    return part or "untitled"


def _detect(names: list[str], obsidian: bool) -> str:
    """Obsidian if it has ``.obsidian/``; Notion if most pages (or the folders
    they sit in) end in a 32-character id; otherwise plain Markdown."""
    if obsidian:
        return "obsidian"
    pages = [
        PurePosixPath(n)
        for n in names
        if PurePosixPath(n).suffix.lower() in NOTE_SUFFIXES | {".csv"}
    ]
    hexed = sum(
        1
        for p in pages
        if _NOTION_ID.search(p.stem) or any(_NOTION_ID.search(d) for d in p.parts[:-1])
    )
    if pages and hexed * 2 >= len(pages):
        return "notion"
    return "markdown"


def _batch_name(name: str) -> str:
    slug = re.sub(
        r"[^a-z0-9]+",
        "-",
        unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower(),
    ).strip("-")
    return (slug or "notes")[:60]


@dataclass
class _Entry:
    rel: str
    size: int
    read: Any  # () -> bytes


def _skip_dir(part: str) -> bool:
    return part in SKIP_DIRS or part.startswith(".")


def _entries(
    source: Path,
) -> tuple[list[_Entry], list[dict[str, str]], bool, Any]:
    """Every regular file in the folder or zip, with paths inside it.

    Also says whether the archive is an Obsidian vault (it has ``.obsidian/``,
    a folder that is itself never imported), and the open zip (or None),
    which the caller closes."""
    skipped: list[dict[str, str]] = []
    out: list[_Entry] = []
    obsidian = False
    archive = None
    if source.is_dir():
        root = source.resolve()
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            here = Path(dirpath)
            keep = []
            for d in sorted(dirnames):
                rel = (here / d).relative_to(root).as_posix()
                if d == ".obsidian" and here == root:
                    obsidian = True
                if _skip_dir(d):
                    continue
                if (here / d).is_symlink():
                    skipped.append({"path": rel, "reason": "a link (not followed)"})
                    continue
                keep.append(d)
            dirnames[:] = keep
            for f in sorted(filenames):
                path = here / f
                rel = path.relative_to(root).as_posix()
                if path.is_symlink():
                    skipped.append({"path": rel, "reason": "a link (not followed)"})
                    continue
                if not path.is_file():
                    continue
                out.append(_Entry(rel, path.stat().st_size, path.read_bytes))
                if len(out) > MAX_FILES:
                    return out, skipped, obsidian, None
    elif source.is_file() and zipfile.is_zipfile(source):
        try:
            zf = zipfile.ZipFile(source)
        except (zipfile.BadZipFile, OSError, ValueError) as e:
            raise ImportError_(f"the zip cannot be read ({type(e).__name__})") from None
        archive = zf
        for info in zf.infolist():
            name = info.filename.replace("\\", "/")
            parts = PurePosixPath(name).parts
            if name.startswith("/") or ".." in parts or re.match(r"^[A-Za-z]:", name):
                zf.close()
                raise ImportError_(
                    f"the zip holds an unsafe path ({name!r}); not imported"
                )
            if ".obsidian" in parts[:-1] or (info.is_dir() and ".obsidian" in parts):
                obsidian = True
            if info.is_dir():
                continue
            if any(_skip_dir(p) for p in parts[:-1]):
                continue
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                skipped.append({"path": name, "reason": "a link (not followed)"})
                continue
            if info.flag_bits & 0x1:
                skipped.append({"path": name, "reason": "encrypted (not readable)"})
                continue
            out.append(_Entry(name, info.file_size, lambda i=info: _read_zip(zf, i)))
            if len(out) > MAX_FILES:
                break
    else:
        raise ImportError_("give a folder or a .zip file")
    return out, skipped, obsidian, archive


def _read_zip(zf: zipfile.ZipFile, info: zipfile.ZipInfo) -> bytes:
    try:
        with zf.open(info) as fh:
            data = fh.read(MAX_FILE_BYTES + 1)  # never trust the stated size
    except (
        RuntimeError,  # encrypted
        NotImplementedError,  # a compression zipfile lacks (Deflate64, ...)
        zipfile.BadZipFile,  # a bad CRC or header
        zlib.error,
        EOFError,
        OSError,
    ) as e:
        raise ImportError_(
            f"{info.filename} cannot be read from the zip ({type(e).__name__})"
        ) from None
    if len(data) > MAX_FILE_BYTES:
        raise ImportError_(f"{info.filename} is larger than stated; not imported")
    return data


def plan_import(source: Path, secret_values: list[str] | None = None) -> Plan:
    """What importing ``source`` would copy; changes nothing."""
    source = Path(source).expanduser()
    entries, skipped, obsidian, archive = _entries(source)
    try:
        plan = _plan(source, entries, skipped, obsidian, secret_values)
    except BaseException:
        if archive is not None:
            archive.close()
        raise
    plan.archive = archive
    return plan


def _plan(
    source: Path,
    entries: list[_Entry],
    skipped: list[dict[str, str]],
    obsidian: bool,
    secret_values: list[str] | None,
) -> Plan:
    if len(entries) > MAX_FILES:
        raise ImportError_(f"more than {MAX_FILES} files; import a smaller part")
    name = source.stem if source.is_file() else source.name
    style = _detect([e.rel for e in entries], obsidian)
    plan = Plan(name=name, style=style, skipped=skipped)
    total = 0
    used: set[str] = set()
    secrets = [v for v in (secret_values or []) if len(v) >= 6]
    # A zip of one folder ("My Vault/...") keeps that folder out of the paths.
    tops = {PurePosixPath(e.rel).parts[0] for e in entries}
    one_folder = len(tops) == 1 and all("/" in e.rel for e in entries)
    strip = 1 if source.is_file() and one_folder else 0
    for e in entries:
        parts = PurePosixPath(e.rel).parts[strip:]
        base = parts[-1]
        suffix = PurePosixPath(base).suffix.lower()
        if base.startswith("."):
            continue
        if suffix in NOTE_SUFFIXES:
            kind = "note"
        elif suffix in ATTACHMENT_SUFFIXES:
            kind = "attachment"
        else:
            plan.skipped.append(
                {
                    "path": e.rel,
                    "reason": f"not a note or attachment ({suffix or 'no extension'})",
                }
            )
            continue
        if e.size > MAX_FILE_BYTES:
            plan.skipped.append({"path": e.rel, "reason": "larger than 20 MB"})
            continue
        if total + e.size > MAX_TOTAL_BYTES:
            plan.skipped.append(
                {"path": e.rel, "reason": "over the 500 MB limit for one import"}
            )
            continue
        if secrets and (kind == "note" or suffix in TEXT_ATTACHMENTS):
            text = e.read().decode("utf-8", errors="replace")
            if any(v in text for v in secrets):
                plan.skipped.append(
                    {
                        "path": e.rel,
                        "reason": "holds a secret value (remove it, then import again)",
                    }
                )
                continue
        last = len(parts) - 1
        target = "/".join(
            _clean_part(p, style, is_file=i == last) for i, p in enumerate(parts)
        )
        if suffix == ".txt" or suffix == ".markdown":
            target = str(PurePosixPath(target).with_suffix(".md"))
        ext = PurePosixPath(target).suffix
        stem = target[: len(target) - len(ext)]
        n = 2
        while target.lower() in used:
            target = f"{stem}-{n}{ext}"
            n += 1
        used.add(target.lower())
        plan.items.append(Item(e.rel, target, e.size, kind))
        total += e.size
    plan.entries = {e.rel: e for e in entries}
    return plan


# -- state: which imported notes the librarian has ingested ----------------------


def _state_path(home: Path) -> Path:
    return Path(home) / STATE_FILE


@contextlib.contextmanager
def _state_lock(home: Path) -> Iterator[None]:
    """One writer at a time (``fathom import continue`` and the web UI)."""
    path = Path(home) / f".{STATE_FILE}.lock"
    with open(path, "a", encoding="utf-8") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def load_state(home: Path) -> dict[str, Any]:
    path = _state_path(home)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"batches": {}}
    if isinstance(data, dict) and isinstance(data.get("batches"), dict):
        return data
    return {"batches": {}}


def _save_state(home: Path, state: dict[str, Any]) -> None:
    path = _state_path(home)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".imports.", suffix=".tmp")
    try:
        with open(fd, "w", encoding="utf-8") as fh:
            json.dump(state, fh, indent=1, ensure_ascii=False)
        Path(tmp).replace(path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _order(state: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """The imports, oldest first (``seq`` only grows)."""
    return sorted(state["batches"].items(), key=lambda kv: int(kv[1].get("seq", 0)))


def _claimed(b: dict[str, Any], note: str, now: float) -> bool:
    at = b.get("claims", {}).get(note)
    return isinstance(at, int | float) and now - at < CLAIM_TTL_S


def batches(home: Path, vault: Vault) -> list[dict[str, Any]]:
    """Each import, newest first, with its notes still to ingest.

    A note the owner has since deleted from the vault is not counted.
    ``waiting`` are pending notes being ingested now or stopped at a question."""
    now = time.time()
    out = []
    for name, b in reversed(_order(load_state(home))):
        notes = [n for n in b.get("notes", []) if (vault.root / n).is_file()]
        done = set(b.get("done", []))
        pending = [n for n in notes if n not in done]
        out.append(
            {
                "batch": name,
                "source": b.get("source", name),
                "style": b.get("style", "markdown"),
                "at": b.get("at"),
                "commit": b.get("commit"),
                "notes": len(notes),
                "done": len(notes) - len(pending),
                "pending": pending,
                "waiting": [n for n in pending if _claimed(b, n, now)],
            }
        )
    return out


class Claim(NamedTuple):
    """One note handed out to be ingested."""

    batch: str
    note: str
    thread_id: str
    updated: bool  # a later import changed it after its first conversation


def thread_for(note: str, rev: int = 0) -> str:
    """The chat thread that ingests ``note`` (the same one every time, so a
    note stopped at a question is picked up where it stopped). A note changed
    by a later import (``rev``) gets a new conversation."""
    key = f"fathom-import:{note}" + (f"#{rev}" if rev else "")
    return str(uuid.uuid5(uuid.NAMESPACE_URL, key))


def ingest_prompt(note: str, updated: bool = False) -> str:
    """What the librarian is asked for one imported note (``note`` is the
    vault-relative path, ``raw/imports/...``)."""
    if updated:
        return (
            f"ingest /vault/{note} (a note from an imported notes archive that "
            "was imported again and has changed: update the pages already made "
            "from it instead of adding new ones, and keep the note's own dates "
            "and people)"
        )
    return (
        f"ingest /vault/{note} (a note from an imported notes archive: link it "
        "to the pages that already exist, and keep the note's own dates and "
        "people)"
    )


def claim_next(home: Path, vault: Vault, batch: str | None = None) -> Claim:
    """Pick the next note to ingest and claim it, in one step under the state
    lock, so two runs (the CLI and the web UI, two tabs) never take the same
    note. Oldest import first; a note that
    is claimed (being ingested, or stopped at a question) is passed over
    until its turn finishes or the claim is ``CLAIM_TTL_S`` old."""
    now = time.time()
    with _state_lock(home):
        state = load_state(home)
        if batch is not None and batch not in state["batches"]:
            raise ImportError_(f"no import named {batch!r}")
        busy = 0
        for name, b in _order(state):
            if batch is not None and name != batch:
                continue
            done = set(b.get("done", []))
            for note in b.get("notes", []):
                if note in done or not (vault.root / note).is_file():
                    continue
                if _claimed(b, note, now):
                    busy += 1
                    continue
                b.setdefault("claims", {})[note] = now
                rev = int(b.get("revs", {}).get(note, 0))
                thread_id = thread_for(note, rev)
                b.setdefault("threads", {})[thread_id] = note
                _save_state(home, state)
                return Claim(name, note, thread_id, rev > 0)
    if busy:
        raise ImportError_(
            f"{busy} note{'s' * (busy != 1)} left, being ingested or waiting "
            "for your answer (see Waiting for you)"
        )
    raise ImportError_("every imported note has been ingested")


def finish_turn(home: Path, thread_id: str, outcome: str) -> str | None:
    """After a turn on ``thread_id``, if it ingests an imported note.

    ``outcome`` is ``done`` (ran to the end: the note is ingested),
    ``waiting`` (stopped at a question: the note stays claimed until the
    answer finishes it) or ``failed`` (an error or Stop: the claim is
    released, so the note is tried again). Returns the note, if any."""
    if not _state_path(home).is_file():
        return None
    with _state_lock(home):
        state = load_state(home)
        for b in state["batches"].values():
            note = b.get("threads", {}).get(thread_id)
            if note is None:
                continue
            claims = b.setdefault("claims", {})
            if outcome == "done":
                claims.pop(note, None)
                if note not in b.setdefault("done", []):
                    b["done"].append(note)
            elif outcome == "waiting":
                claims[note] = time.time()
            else:
                claims.pop(note, None)
            _save_state(home, state)
            return note
    return None


# -- importing the same archive again --------------------------------------------


@dataclass
class _Change:
    """What one choice does to an import's folder, file by file."""

    write: list[tuple[Item, str]] = field(default_factory=list)  # (item, path)
    remove: list[str] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    seen: dict[str, str] = field(default_factory=dict)  # path -> archive's hash
    notes: list[str] = field(default_factory=list)  # note paths that are there after
    stale: list[str] = field(default_factory=list)  # changed or removed notes


def _digest(data: bytes) -> str:
    """git's own hash of a file, so an import made before the hashes were
    recorded can be compared through its commit."""
    head = b"blob %d\0" % len(data)
    return hashlib.sha1(head + data, usedforsecurity=False).hexdigest()


def _content(plan: Plan, item: Item) -> bytes:
    """The file as it is stored: notes are text, kept as UTF-8 whatever they
    came as."""
    data: bytes = plan.entries[item.source].read()
    if item.kind == "note":
        data = data.decode("utf-8", errors="replace").encode("utf-8")
    return data


def _digests(plan: Plan) -> dict[str, str]:
    return {i.target: _digest(_content(plan, i)) for i in plan.items}


def _same_name(a: str, b: str) -> bool:
    """Whether two archives have the same name, whatever the case, the
    punctuation, or the " (1)" a browser adds to a second download."""

    def key(name: str) -> str:
        name = unicodedata.normalize("NFKC", name).casefold()
        name = re.sub(r"\s*\(\d+\)$", "", name)
        return re.sub(r"[\W_]+", "-", name).strip("-")

    return bool(key(a)) and key(a) == key(b)


def _batch_dir(vault: Vault, batch: str) -> Path:
    """The folder of an import, which must really be inside the vault."""
    if not _BATCH_RE.fullmatch(batch):
        raise ImportError_(f"bad import name {batch!r}")
    path = vault.root / "raw" / "imports" / batch
    if path.resolve() != vault.root.resolve() / "raw" / "imports" / batch:
        raise ImportError_(f"raw/imports/{batch} is a link; not imported")
    return path


def _files_in(folder: Path) -> dict[str, str]:
    """Hash of every file of an import's folder, by its path in the folder.
    A link is listed without a hash: it is never read or written through."""
    out: dict[str, str] = {}
    for dirpath, dirnames, filenames in os.walk(folder, followlinks=False):
        here = Path(dirpath)
        for name in [*dirnames, *filenames]:
            path = here / name
            rel = path.relative_to(folder).as_posix()
            if path.is_symlink():
                out[rel] = ""
            elif path.is_file():
                out[rel] = _digest(path.read_bytes())
    return out


def _imported_files(vault: Vault, name: str, b: dict[str, Any]) -> dict[str, str]:
    """Hash of every file as the archive last had it, by path in the folder.

    Imports made before these were recorded are read from their commit; if
    that is gone, nothing is known, and a file that differs counts as edited."""
    files = b.get("files")
    if isinstance(files, dict):
        return dict(files)
    commit = str(b.get("commit") or "")
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        return {}
    prefix = f"raw/imports/{name}/"
    out = subprocess.run(
        ["git", "ls-tree", "-r", "-z", commit, "--", prefix],
        cwd=vault.root,
        capture_output=True,
        check=False,
    )
    found: dict[str, str] = {}
    for row in out.stdout.decode("utf-8", errors="replace").split("\0"):
        meta, _, path = row.partition("\t")
        if path.startswith(prefix):
            found[path[len(prefix) :]] = meta.split()[-1]
    return found


def _copy_name(target: str, taken: set[str]) -> str:
    """A free name beside ``target`` for the archive's version of a note that
    both the owner and the archive changed."""
    p = PurePosixPath(target)
    stem = f"{p.stem} (imported {datetime.now().astimezone():%Y-%m-%d})"
    name, n = f"{stem}{p.suffix}", 2
    while str(p.with_name(name)).lower() in taken:
        name = f"{stem}-{n}{p.suffix}"
        n += 1
    return str(p.with_name(name))


def _change(
    plan: Plan,
    digests: dict[str, str],
    now: dict[str, str],
    before: dict[str, str],
    mode: str,
) -> _Change:
    """What merging ``plan`` into an import, or replacing it, would do.

    ``now`` is the folder as it is, ``before`` the files as the archive had
    them the last time. Merging never loses anything: a file only the archive
    changed is updated, a file only the owner changed (or deleted) is left
    alone, and of a file both changed the owner's stays and the archive's is
    added beside it. Replacing leaves what the archive has now, and removes
    the files that an earlier import brought and this one does not have; a
    file the owner added is kept. In the counts, ``yours`` are files the owner
    edited: kept by a merge; by a replace, changed or removed like the rest
    (git's history has them)."""
    out = _Change()
    c = {
        k: 0 for k in ("new", "changed", "same", "yours", "both", "deleted", "removed")
    }
    # A path is the same file whatever its case, as on macOS and Windows.
    here = {rel.lower(): rel for rel in now}
    known = {rel.lower(): rel for rel in before}
    taken = set(here) | {i.target.lower() for i in plan.items}
    arrived: set[str] = set()
    for item in plan.items:
        low = item.target.lower()
        rel = here.get(low) or known.get(low) or item.target
        arrived.add(low)
        new, cur, old = digests[item.target], now.get(rel), before.get(rel)
        if cur == "":
            raise ImportError_(f"{rel} is a link in the vault; not imported")
        out.seen[rel] = new
        note = item.kind == "note"
        if cur == new:
            c["same"] += 1
        elif mode == "merge" and old == new:
            if cur is None:
                c["deleted"] += 1
                continue
            c["yours"] += 1
        elif mode == "merge" and cur is not None and cur != old:
            c["both"] += 1
            copy = _copy_name(rel, taken)
            taken.add(copy.lower())
            out.seen[copy] = new
            out.write.append((item, copy))
            if note:
                out.notes.append(copy)
        else:
            if cur is None:
                c["new"] += 1
            else:
                c["changed"] += 1
                c["yours"] += cur != old  # only a replace gets here
            out.write.append((item, rel))
            if note:
                out.stale.append(rel)
        if note:
            out.notes.append(rel)
    if mode == "replace":
        out.remove = sorted(
            rel
            for rel, h in now.items()
            if h and rel in before and rel.lower() not in arrived
        )
        out.stale += out.remove
        c["removed"] = len(out.remove)
        c["yours"] += sum(1 for rel in out.remove if now[rel] != before[rel])
    out.counts = c
    return out


def _usable(vault: Vault, batch: str) -> bool:
    """Whether an import's folder has files and no links, so an archive can be
    merged into it or replace it."""
    try:
        files = _files_in(_batch_dir(vault, batch))
    except ImportError_:
        return False
    return bool(files) and all(files.values())


def _find(
    vault: Vault, state: dict[str, Any], plan: Plan, digests: dict[str, str]
) -> list[tuple[str, dict[str, Any], str]]:
    """The imports ``plan`` repeats, as (name, import, why), best first.

    ``why`` is ``name`` (an archive of the same name) or ``content`` (at least
    half of its notes are in that import, unchanged and at the same path, so a
    renamed folder or a new export is recognised). An import whose files are
    all gone from the vault, or that has links in it, is not one to merge
    with or replace."""
    found = []
    mine = {i.target: digests[i.target] for i in plan.notes}
    for name, b in reversed(_order(state)):
        if not _BATCH_RE.fullmatch(name):
            continue
        if _same_name(plan.name, str(b.get("source", name))):
            why = "name"
        else:
            theirs = _imported_files(vault, name, b)
            shared = sum(1 for t, h in mine.items() if theirs.get(t) == h)
            if not mine or shared * 2 < len(mine):
                continue
            why = "content"
        if _usable(vault, name):
            found.append((name, b, why))
    return sorted(found, key=lambda f: f[2] != "name")  # stable: newest first


def find_repeats(home: Path, vault: Vault, plan: Plan) -> list[dict[str, Any]]:
    """Earlier imports that ``plan`` repeats, best match first, each with what
    merging into it and replacing it would do. Changes nothing."""
    state = load_state(home)
    if not state["batches"] or not plan.notes:
        return []
    digests = _digests(plan)
    out = []
    for name, b, why in _find(vault, state, plan, digests):
        now = _files_in(_batch_dir(vault, name))
        before = _imported_files(vault, name, b)
        merge = _change(plan, digests, now, before, "merge")
        replace = _change(plan, digests, now, before, "replace")
        out.append(
            {
                "batch": name,
                "source": b.get("source", name),
                "at": b.get("at"),
                "match": why,
                "merge": merge.counts,
                "replace": replace.counts
                | {"removed_sample": replace.remove[:_SAMPLE]},
            }
        )
    return out


def _apply(
    home: Path, vault: Vault, root: Path, plan: Plan, change: _Change, message: str
) -> str | None:
    """Write and remove the files of ``change`` under ``root`` and commit, or
    leave everything as it was. Every file is read from the archive before
    the first one in the vault is touched."""
    work = Path(tempfile.mkdtemp(dir=home, prefix=".import-"))
    undo: list[tuple[Path, Path | None]] = []  # (path in the vault, its old file)
    made: list[Path] = []  # folders created, outermost first
    try:
        for n, (item, _) in enumerate(change.write):
            (work / f"new-{n}").write_bytes(_content(plan, item))
        steps: list[tuple[str, Path | None]] = [
            *((rel, None) for rel in change.remove),
            *((rel, work / f"new-{n}") for n, (_, rel) in enumerate(change.write)),
        ]
        try:
            for n, (rel, new) in enumerate(steps):
                dest = root / rel
                if dest.resolve() != root.resolve() / rel:
                    raise ImportError_(f"unsafe target path {rel!r}")
                missing = []
                for parent in dest.parents:
                    if parent.exists():
                        break
                    missing.append(parent)
                dest.parent.mkdir(parents=True, exist_ok=True)
                made += reversed(missing)
                old = None
                if dest.exists():
                    old = work / f"old-{n}"
                    shutil.copy2(dest, old)
                undo.append((dest, old))
                if new is None:
                    dest.unlink()
                else:
                    shutil.copyfile(new, dest)
            sha = vault.commit(message)
        except BaseException as e:
            for dest, old in reversed(undo):
                with contextlib.suppress(OSError):
                    if old is None:
                        dest.unlink(missing_ok=True)
                    else:
                        shutil.copy2(old, dest)
            for folder in reversed(made):
                with contextlib.suppress(OSError):
                    folder.rmdir()
            if isinstance(e, OSError):
                raise ImportError_(
                    f"a file could not be written ({e.strerror or type(e).__name__}); "
                    "nothing was imported"
                ) from None
            raise
        for rel in change.remove:  # folders the removed files leave empty
            for parent in (root / rel).parents:
                if parent == root:
                    break
                try:
                    parent.rmdir()
                except OSError:
                    break
        return sha
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _new_batch(vault: Vault, state: dict[str, Any], name: str) -> str:
    base = _batch_name(name)
    batch, n = base, 2
    while (
        batch in state["batches"] or (vault.root / "raw" / "imports" / batch).exists()
    ):
        batch = f"{base}-{n}"
        n += 1
    return batch


def _record(b: dict[str, Any], batch: str, change: _Change) -> int:
    """Note in ``b`` what an import changed. Returns how many notes are left
    to ingest because of it. A changed note is ingested again, in a new
    conversation: an answer given in the old one must not mark it done."""
    prefix = f"raw/imports/{batch}/"
    stale = {prefix + rel for rel in change.stale}
    removed = {prefix + rel for rel in change.remove}
    notes = [n for n in b.get("notes", []) if n not in removed]
    known = set(notes)
    notes += [prefix + r for r in change.notes if prefix + r not in known]
    talked = set(b.get("done", [])) | set(b.get("threads", {}).values())
    revs = b.setdefault("revs", {})
    for note in stale & talked:
        revs[note] = int(revs.get(note, 0)) + 1
    b["notes"] = notes
    b["done"] = [n for n in b.get("done", []) if n not in stale]
    b["claims"] = {n: t for n, t in b.get("claims", {}).items() if n not in stale}
    b["threads"] = {t: n for t, n in b.get("threads", {}).items() if n not in stale}
    return sum(1 for item, _ in change.write if item.kind == "note")


def run_import(
    home: Path,
    vault: Vault,
    plan: Plan,
    mode: str | None = None,
    into: str | None = None,
) -> dict[str, Any]:
    """Copy the planned files into ``raw/imports/<batch>/`` and commit them.

    An archive that was imported before needs a ``mode`` (one of ``MODES``);
    without one ``RepeatImport`` is raised and nothing changes. ``into`` names
    the import to merge with or replace, else the best match is taken. One
    that was not imported before gets its own folder, whatever the mode."""
    if not plan.notes:
        raise ImportError_("nothing to import: no Markdown or text notes found")
    if mode is not None and mode not in MODES:
        raise ImportError_(f"choose one of {', '.join(MODES)}, not {mode!r}")
    if into is not None and mode not in ("merge", "replace"):
        raise ImportError_("naming an import goes with merge or replace")
    digests = _digests(plan)
    with vault.lock(), _state_lock(home):
        state = load_state(home)
        if into is not None:
            if into not in state["batches"]:
                raise ImportError_(f"no import named {into!r}")
            if not _batch_dir(vault, into).is_dir():
                raise ImportError_(f"raw/imports/{into} is gone; import again")
        elif mode != "duplicate":
            found = _find(vault, state, plan, digests)
            if found and mode is None:
                raise RepeatImport(found[0][0])
            into = found[0][0] if found else None
        vault.commit_owner_edits()  # the owner's edits keep their own commit
        batch = into or _new_batch(vault, state, plan.name)
        root = _batch_dir(vault, batch)
        n = len(plan.notes)
        count = f"{n} note{'s' * (n != 1)}"
        if into is None:
            did = "new"
            b: dict[str, Any] = {
                "seq": 1
                + max(
                    (int(x.get("seq", 0)) for x in state["batches"].values()),
                    default=0,
                ),
            }
            change = _change(plan, digests, {}, {}, "replace")
            before: dict[str, str] = {}
            message = f"import: {n} notes from {plan.name} ({plan.style})"
        else:
            did = str(mode)
            b = state["batches"][into]
            before = _imported_files(vault, into, b)
            change = _change(plan, digests, _files_in(root), before, did)
            message = (
                f"import: {count} from {plan.name} merged into {batch}"
                if did == "merge"
                else f"import: {count} from {plan.name}, replacing {batch}"
            )
        sha = None
        if change.write or change.remove:
            sha = _apply(home, vault, root, plan, change, message)
        to_ingest = _record(b, batch, change)
        b |= {
            "source": plan.name,
            "style": plan.style,
            "at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "commit": sha or b.get("commit"),
            "files": change.seen if did == "replace" else before | change.seen,
        }
        state["batches"][batch] = b
        _save_state(home, state)
    return {
        "batch": batch,
        "mode": did,
        "notes": n,
        "files": len(plan.items),
        "path": f"raw/imports/{batch}",
        "commit": sha,
        "to_ingest": to_ingest,
        "counts": change.counts,
    }
