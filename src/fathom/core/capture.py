"""Live meeting capture: append-only lines, sealed read-only at the end.

No LLM and no network here: an append is one ``open(..., "a")``, one write and
one flush. The status is cached so appends never re-read the frontmatter.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import shutil
from collections.abc import Iterator, Sequence
from datetime import datetime
from pathlib import Path
from typing import Literal

from fathom.core.text import split_page
from fathom.core.vault import Vault, _unique, is_open_capture, slugify_title

TRANSCRIPT_EXTS = {".vtt", ".txt", ".docx"}
_STATUS_RE = re.compile(r"^status:[ \t]*open[ \t]*$", re.MULTILINE)


class CaptureSealed(Exception):
    """The capture is sealed and is never written again."""


def _q(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


@contextlib.contextmanager
def _capture_lock(path: Path) -> Iterator[None]:
    """Keep an append and the seal of the same capture apart (any process).

    The seal rewrites the file and swaps it in; a line appended in between
    would land in the old file and be lost. The lock file sits in the vault's
    ``.git`` (never committed); without one, a lock next to the capture.
    """
    root = path.parent.parent.parent
    git = root / ".git"
    lock = (
        git / "fathom-capture.lock"
        if git.is_dir()
        else path.with_name(".fathom-capture.lock")
    )
    with open(lock, "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


class Capture:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._status: Literal["open", "sealed"] | None = None

    @property
    def id(self) -> str:
        return self.path.name.removesuffix(".md")

    @classmethod
    def start(
        cls,
        vault: Vault,
        title: str,
        attendees: Sequence[str] = (),
        now: datetime | None = None,
        event_id: str | None = None,
    ) -> Capture:
        now = now or datetime.now()
        title = " ".join(title.split())
        directory = vault.root / "raw" / "meetings"
        directory.mkdir(parents=True, exist_ok=True)
        slug = slugify_title(title) or "untitled"
        path = _unique(directory, f"{now.date().isoformat()}-{slug}", ".capture.md")
        people = ", ".join(_q(a) for a in attendees)
        event = f"event_id: {_q(event_id)}\n" if event_id else ""
        front = (
            f"---\ntype: capture\ntitle: {_q(title)}\ndate: {now.date().isoformat()}\n"
            f'started: "{now:%H:%M}"\nattendees: [{people}]\n{event}status: open\n---\n\n'
        )
        try:
            path.write_text(front + f"# {title}\n\n", encoding="utf-8")
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        cap = cls(path)
        cap._status = "open"
        return cap

    def _read(self) -> str:
        return self.path.read_text(encoding="utf-8")

    @property
    def status(self) -> Literal["open", "sealed"]:
        fm, _ = split_page(self._read())
        self._status = "sealed" if fm.get("status") == "sealed" else "open"
        return self._status

    @property
    def title(self) -> str:
        fm, _ = split_page(self._read())
        return str(fm.get("title") or self.id)

    def append(self, text: str, now: datetime | None = None) -> str:
        if self._status is None:
            _ = self.status
        if self._status == "sealed":
            raise CaptureSealed(self.id)
        text = " ".join(text.split())
        if not text:
            return ""
        now = now or datetime.now()
        line = f"- [{now:%H:%M:%S}] {text}"
        with _capture_lock(self.path):
            # A seal made by another handle (request, process) since the
            # status was read: the frontmatter on disk says so. Reading it
            # stops at its closing line, so this stays a few small reads.
            if not os.access(self.path, os.W_OK) or not is_open_capture(self.path):
                self._status = "sealed"
                raise CaptureSealed(self.id)
            try:
                with open(self.path, "a", encoding="utf-8") as f:
                    f.write(line + "\n")
                    f.flush()
            except PermissionError:
                self._status = "sealed"
                raise CaptureSealed(self.id) from None
        return line

    def seal(
        self, transcript: Path | None = None, now: datetime | None = None
    ) -> Path | None:
        with _capture_lock(self.path):
            return self._seal(transcript, now)

    def _seal(self, transcript: Path | None, now: datetime | None) -> Path | None:
        if self.status == "sealed":
            raise CaptureSealed(self.id)
        dest: Path | None = None
        if transcript is not None:
            transcript = Path(transcript)
            ext = transcript.suffix.lower()
            if ext not in TRANSCRIPT_EXTS:
                raise ValueError(
                    f"unsupported transcript type '{transcript.suffix}' "
                    f"(use {', '.join(sorted(TRANSCRIPT_EXTS))})"
                )
            if not transcript.is_file():
                raise FileNotFoundError(f"transcript not found: {transcript}")
            stem = self.path.name.removesuffix(".capture.md")
            dest = self.path.with_name(f"{stem}.transcript{ext}")
            if dest.exists():
                raise FileExistsError(f"transcript already exists: {dest.name}")
        now = now or datetime.now()
        text = self._read()
        extra = f'ended: "{now:%H:%M}"\n'
        if dest is not None:
            extra += f"transcript: {_q(dest.name)}\n"
        head, sep, rest = text.partition("\n---\n")
        new_head, n = _STATUS_RE.subn("status: sealed\n" + extra.rstrip("\n"), head, 1)
        if not sep or n != 1:
            raise ValueError(f"malformed capture frontmatter: {self.path.name}")
        tmp_cap = self.path.with_name(f".{self.path.name}.tmp")
        tmp_tr = dest.with_name(f".{dest.name}.tmp") if dest is not None else None
        placed = False
        try:
            tmp_cap.write_text(new_head + sep + rest, encoding="utf-8")
            tmp_cap.chmod(0o444)
            if dest is not None and tmp_tr is not None:
                shutil.copyfile(transcript, tmp_tr)  # type: ignore[arg-type]
                tmp_tr.chmod(0o444)
                os.replace(tmp_tr, dest)
                placed = True
            os.replace(tmp_cap, self.path)
        except BaseException:
            tmp_cap.unlink(missing_ok=True)
            if tmp_tr is not None:
                tmp_tr.unlink(missing_ok=True)
            if placed and dest is not None:
                dest.unlink(missing_ok=True)
            raise
        self._status = "sealed"
        return dest


def seal_and_commit(
    vault: Vault, cap: Capture, transcript: Path | None = None
) -> str | None:
    """Seal ``cap`` and commit it whole, in one hold of the vault lock.

    Until it is sealed, ``Vault.commit`` leaves an open capture out of every
    commit, so its lines never land in another turn's commit.
    """
    with vault.lock():
        vault.commit_owner_edits()  # the owner's own edits keep their commit
        cap.seal(transcript)
        return vault.commit(f"fathom: meeting capture {cap.title}")


def review_request(cap: Capture) -> tuple[str, str]:
    """The thread id and the opening message of ``cap``'s review turn."""
    fm, _ = split_page(cap._read())
    transcript = fm.get("transcript")
    where = f"/vault/raw/meetings/{transcript}" if transcript else "none"
    text = (
        f"Process the meeting capture /vault/raw/meetings/{cap.id}.md "
        f"(transcript: {where}). Draft the notes, then run the clarify loop."
    )
    return f"meeting-{cap.id}", text


def all_captures(vault: Vault) -> list[Capture]:
    directory = vault.root / "raw" / "meetings"
    return [Capture(p) for p in sorted(directory.glob("*.capture.md"))]


def open_captures(vault: Vault) -> list[Capture]:
    return [c for c in all_captures(vault) if c.status == "open"]
