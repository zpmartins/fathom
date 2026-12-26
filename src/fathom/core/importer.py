"""Import an existing notes archive (F-017): Obsidian, Notion, or plain Markdown.

``plan_import`` reads a folder or a ``.zip`` without changing anything and
says what would be copied and what is skipped (and why). ``run_import``
copies the notes and their attachments into ``raw/imports/<batch>/``
(sources are kept as they came; the librarian builds wiki pages from them)
and commits them in one commit. The librarian is then asked to ingest the
notes one at a time (``fathom import continue``, or from the web UI's chat):
which notes are done is kept in ``<home>/imports.json``, so an import can be
stopped and picked up again.

Nothing is followed outside the archive: symlinks are skipped, zip entries
with absolute paths or ``..`` are refused, and sizes are capped. A file that
holds a known secret value is skipped (by name only), since the vault is a
git repository that may be backed up elsewhere.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import shutil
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
from typing import Any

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


class ImportError_(ValueError):
    """An archive that cannot be imported; the message names no file contents."""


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


def thread_for(note: str) -> str:
    """The chat thread that ingests ``note`` (the same one every time, so a
    note stopped at a question is picked up where it stopped)."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"fathom-import:{note}"))


def ingest_prompt(note: str) -> str:
    """What the librarian is asked for one imported note (``note`` is the
    vault-relative path, ``raw/imports/...``)."""
    return (
        f"ingest /vault/{note} (a note from an imported notes archive: link it "
        "to the pages that already exist, and keep the note's own dates and "
        "people)"
    )


def claim_next(
    home: Path, vault: Vault, batch: str | None = None
) -> tuple[str, str, str]:
    """Pick the next note to ingest and claim it, in one step under the state
    lock, so two runs (the CLI and the web UI, two tabs) never take the same
    note. Returns (batch, note, thread id). Oldest import first; a note that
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
                thread_id = thread_for(note)
                b.setdefault("threads", {})[thread_id] = note
                _save_state(home, state)
                return name, note, thread_id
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


def run_import(home: Path, vault: Vault, plan: Plan) -> dict[str, Any]:
    """Copy the planned files into ``raw/imports/<batch>/`` and commit them."""
    if not plan.notes:
        raise ImportError_("nothing to import: no Markdown or text notes found")
    entries = plan.entries
    imports = vault.root / "raw" / "imports"
    with vault.lock(), _state_lock(home):
        state = load_state(home)
        base = _batch_name(plan.name)
        batch = base
        n = 2
        while batch in state["batches"] or (imports / batch).exists():
            batch = f"{base}-{n}"
            n += 1
        if not _BATCH_RE.fullmatch(batch):
            raise ImportError_(f"bad import name {batch!r}")
        dest_root = imports / batch
        vault.commit_owner_edits()  # the owner's edits keep their own commit
        try:
            for item in plan.items:
                dest = (dest_root / item.target).resolve()
                if not dest.is_relative_to(dest_root.resolve()):
                    raise ImportError_(f"unsafe target path {item.target!r}")
                dest.parent.mkdir(parents=True, exist_ok=True)
                data = entries[item.source].read()
                if item.kind == "note":
                    # Notes are text: store them as UTF-8 whatever they came as.
                    data = data.decode("utf-8", errors="replace").encode("utf-8")
                dest.write_bytes(data)
            sha = vault.commit(
                f"import: {len(plan.notes)} notes from {plan.name} ({plan.style})"
            )
        except BaseException:
            shutil.rmtree(dest_root, ignore_errors=True)
            raise
        notes = [f"raw/imports/{batch}/{i.target}" for i in plan.notes]
        state["batches"][batch] = {
            "source": plan.name,
            "style": plan.style,
            "at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "commit": sha,
            "seq": 1
            + max((int(b.get("seq", 0)) for b in state["batches"].values()), default=0),
            "notes": notes,
            "done": [],
            "threads": {},
        }
        _save_state(home, state)
    return {
        "batch": batch,
        "notes": len(notes),
        "files": len(plan.items),
        "path": f"raw/imports/{batch}",
        "commit": sha,
    }
