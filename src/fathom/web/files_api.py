"""Routes for files received about initiatives, platforms and communities
(F-020, F-023).

The browser sends the file as the request body (not a form), with its name,
initiatives, platforms, communities, sender and note in the query. Attaching needs no
model; "summarise" is one agent turn on its own thread.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date, datetime
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from fathom.core import attachments
from fathom.core.attachments import AttachError
from fathom.core.session import SessionResult

_STEM_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,200}$")


def files_router(
    state: Any,
    run_turn: Callable[[str, Callable[[], SessionResult]], dict[str, Any]],
    secrets: Callable[[], list[str]],
) -> APIRouter:
    r = APIRouter()

    @r.get("/files")
    def list_files(
        initiative: str | None = None,
        platform: str | None = None,
        community: str | None = None,
    ) -> dict[str, Any]:
        files = attachments.list_files(state.vault)
        if initiative:
            files = [f for f in files if initiative in f.initiatives]
        if platform:
            files = [f for f in files if platform in f.platforms]
        if community:
            files = [f for f in files if community in f.communities]
        return {
            "files": [f.to_json() for f in files],
            "max_bytes": attachments.MAX_BYTES,
            "readable": attachments.READABLE,
        }

    @r.post("/files")
    async def attach(
        request: Request,
        name: Annotated[str, Query(min_length=1, max_length=255)],
        initiative: Annotated[list[str] | None, Query()] = None,
        platform: Annotated[list[str] | None, Query()] = None,
        community: Annotated[list[str] | None, Query()] = None,
        sender: Annotated[str, Query(max_length=200)] = "",
        note: Annotated[str, Query(max_length=2000)] = "",
        received: Annotated[str | None, Query(max_length=10)] = None,
    ) -> dict[str, Any]:
        """Keep the uploaded file next to the named pages and commit it."""
        when: date | None = None
        if received:
            try:
                when = date.fromisoformat(received)
            except ValueError:
                raise HTTPException(400, "received must be YYYY-MM-DD") from None
        chunks: list[bytes] = []
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > attachments.MAX_BYTES:
                mb = attachments.MAX_BYTES // (1024 * 1024)
                raise HTTPException(413, f"the file is larger than {mb} MB")
            chunks.append(chunk)
        data = b"".join(chunks)

        def work() -> dict[str, Any]:
            with state.owner_change():
                att = attachments.attach(
                    state.vault,
                    data,
                    name,
                    initiatives=initiative or [],
                    platforms=platform or [],
                    communities=community or [],
                    note=note,
                    sender=sender,
                    received=when,
                    source="web",
                    secrets=secrets(),
                )
            return att.to_json()

        try:
            return await run_in_threadpool(work)
        except AttachError as e:
            raise HTTPException(422, str(e)) from None

    @r.get("/files/{stem}/download")
    def download(stem: str) -> FileResponse:
        if not _STEM_RE.fullmatch(stem):
            raise HTTPException(400, "bad file id")
        found = attachments.raw_file(state.vault, stem)
        if found is None:
            raise HTTPException(404, "no such file")
        path, filename = found
        # Always a download, never shown inline: an uploaded .html or .svg
        # must not run in the app's origin.
        return FileResponse(
            path,
            media_type="application/octet-stream",
            filename=filename,
            content_disposition_type="attachment",
        )

    @r.post("/files/{stem}/summarise")
    def summarise(stem: str) -> dict[str, Any]:
        """One agent turn that summarises the file onto its pages."""
        if not _STEM_RE.fullmatch(stem):
            raise HTTPException(400, "bad file id")
        if not any(f.stem == stem for f in attachments.list_files(state.vault)):
            raise HTTPException(404, "no such file")
        thread_id = f"file-summary-{datetime.now():%Y-%m-%d-%H%M%S}"

        def turn() -> SessionResult:
            return state.session().send(thread_id, attachments.summarise_request(stem))

        return run_turn(thread_id, turn)

    return r
