"""Routes for importing a notes archive from the web UI (F-017).

The browser uploads a ``.zip`` (the request body itself, not a form), the
server keeps it under ``<home>/uploads/`` and answers with what would be
imported; a second call imports it. Notes are then ingested one turn at a
time, each on its own chat thread (see ``fathom.core.importer``).
"""

from __future__ import annotations

import contextlib
import os
import re
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from fathom.core import importer
from fathom.core.importer import ImportError_
from fathom.core.session import SessionResult
from fathom.core.vault import VaultError

_UPLOAD_RE = re.compile(r"^[0-9a-f]{32}$")
_NAME_RE = re.compile(r"[^\w .,()&+-]+")
_UPLOAD_TTL = 24 * 3600
_PENDING_SHOWN = 10


class ImportIn(BaseModel):
    upload: str = Field(pattern=_UPLOAD_RE.pattern)
    # What to do with an archive that was imported before; asked for if needed.
    mode: Literal["merge", "duplicate", "replace"] | None = None
    into: str | None = Field(default=None, max_length=100)


class NextIn(BaseModel):
    batch: str | None = Field(default=None, max_length=100)


def import_router(
    state: Any,
    run_turn: Callable[[str, Callable[[], SessionResult]], dict[str, Any]],
    secrets: Callable[[], list[str]],
) -> APIRouter:
    """``state`` is the ``WebState``; ``secrets`` gives the values to keep out."""
    r = APIRouter()
    home: Path = state.home
    uploads = home / "uploads"

    def upload_paths(upload: str) -> tuple[Path, Path]:
        if not _UPLOAD_RE.fullmatch(upload):
            raise HTTPException(400, "bad upload id")
        return uploads / f"{upload}.zip", uploads / f"{upload}.name"

    def sweep() -> None:
        """Drop uploads nobody imported within a day."""
        if not uploads.is_dir():
            return
        now = time.time()
        for p in uploads.iterdir():
            with contextlib.suppress(OSError):
                if now - p.stat().st_mtime > _UPLOAD_TTL:
                    p.unlink()

    def plan_for(upload: str) -> importer.Plan:
        zpath, npath = upload_paths(upload)
        if not zpath.is_file():
            raise HTTPException(404, "that upload is gone; upload the file again")
        name = npath.read_text(encoding="utf-8") if npath.is_file() else "notes"
        plan = importer.plan_import(zpath, secrets())
        plan.name = name
        return plan

    @r.post("/imports/upload")
    async def upload(request: Request, name: str = "notes.zip") -> dict[str, Any]:
        """Keep the uploaded .zip and say what importing it would do, also to
        an earlier import that it repeats."""
        await run_in_threadpool(sweep)
        uploads.mkdir(parents=True, exist_ok=True)
        upload_id = uuid.uuid4().hex
        zpath, npath = upload_paths(upload_id)
        size = 0
        fd = os.open(zpath, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "wb") as fh:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > importer.MAX_TOTAL_BYTES:
                        raise HTTPException(413, "the file is larger than 500 MB")
                    await run_in_threadpool(fh.write, chunk)
        except BaseException:
            zpath.unlink(missing_ok=True)
            raise
        stem = Path(name).stem
        clean = _NAME_RE.sub("-", stem).strip(" .-")[:80] or "notes"
        npath.write_text(clean, encoding="utf-8")

        def look() -> dict[str, Any]:
            plan = plan_for(upload_id)
            try:
                repeats = importer.find_repeats(home, state.vault, plan)
                return {"plan": plan.summary(), "repeats": repeats}
            finally:
                plan.close()

        try:
            found = await run_in_threadpool(look)
        except ImportError_ as e:
            zpath.unlink(missing_ok=True)
            npath.unlink(missing_ok=True)
            raise HTTPException(422, str(e)) from None
        return {"upload": upload_id} | found

    @r.delete("/imports/upload/{upload}")
    def discard(upload: str) -> dict[str, Any]:
        for p in upload_paths(upload):
            p.unlink(missing_ok=True)
        return {"discarded": True}

    @r.post("/imports")
    def run(body: ImportIn) -> dict[str, Any]:
        """Import an uploaded archive: copy it into raw/imports/ and commit.
        One that was imported before needs a ``mode`` (409 without)."""
        with state.owner_change():
            try:
                plan = plan_for(body.upload)
                try:
                    result = importer.run_import(
                        home, state.vault, plan, body.mode, body.into
                    )
                finally:
                    plan.close()
            except importer.RepeatImport as e:
                raise HTTPException(409, str(e)) from None
            except ImportError_ as e:
                raise HTTPException(422, str(e)) from None
            except VaultError as e:
                raise HTTPException(500, str(e)) from None
        for p in upload_paths(body.upload):
            p.unlink(missing_ok=True)
        return result

    @r.get("/imports")
    def list_imports() -> dict[str, Any]:
        out = []
        for b in importer.batches(home, state.vault):
            pending = b.pop("pending")
            waiting = set(b.pop("waiting"))
            b["pending"] = len(pending)
            b["waiting"] = len(waiting)
            b["next"] = [n for n in pending if n not in waiting][:_PENDING_SHOWN]
            out.append(b)
        return {"imports": out}

    @r.post("/imports/next")
    def ingest_next(body: NextIn) -> dict[str, Any]:
        """Have the librarian ingest the next imported note (one turn)."""
        try:
            claim = importer.claim_next(home, state.vault, body.batch)
        except ImportError_ as e:
            raise HTTPException(409, str(e)) from None
        batch, note, thread_id, updated = claim

        def turn() -> SessionResult:
            s = state.session()
            if s.pending(thread_id) is not None:
                # An old claim ran out while the question still waits.
                importer.finish_turn(home, thread_id, "waiting")
                raise HTTPException(
                    409,
                    f"{note} is waiting for your answer; see Waiting for you",
                )
            return s.send(thread_id, importer.ingest_prompt(note, updated))

        # The session records how the turn ended: done, waiting, or failed.
        try:
            out = run_turn(thread_id, turn)
        except HTTPException as e:
            if e.status_code != 409:
                importer.finish_turn(home, thread_id, "failed")
            raise
        return out | {"batch": batch, "note": note}

    return r
