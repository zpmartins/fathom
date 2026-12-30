"""Replies to review: drafts an agent wrote, edited and sent by the owner.

``GET /api/drafts`` lists them (``core/drafts.py``), ``PUT`` edits one,
``POST /api/drafts/{id}/send`` starts the one agent turn that sends it
through the mail (or chat) MCP server, where the send call waits for the
owner's approval as always, and ``DELETE`` discards it.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, HTTPException
from langchain_core.messages import AIMessage
from pydantic import BaseModel, ConfigDict, Field

from fathom.core import drafts
from fathom.core.config import load_config
from fathom.core.session import FathomSession, SessionResult
from fathom.core.usage import BudgetExceeded


class DraftIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    to: list[str] | None = Field(default=None, max_length=50)
    cc: list[str] | None = Field(default=None, max_length=50)
    subject: str | None = Field(default=None, max_length=300)
    body: str | None = Field(default=None, max_length=drafts.MAX_BODY)


def drafts_router(
    state: Any,
    run_turn: Callable[[str, Callable[[], SessionResult]], dict[str, Any]],
) -> APIRouter:
    r = APIRouter()
    home = state.home

    def get(draft_id: str) -> drafts.Draft:
        try:
            return drafts.load(home, draft_id)
        except KeyError:
            raise HTTPException(404, "no such draft") from None

    def _waiting(s: FathomSession, items: list[drafts.Draft]) -> dict[str, Any]:
        return {
            "waiting": [
                d.id
                for d in items
                if d.status == "sending" and s.pending(d.send_thread) is not None
            ]
        }

    @r.get("/drafts")
    def list_drafts() -> dict[str, Any]:
        """Drafted replies, newest first; ``waiting`` = the send waits for you."""
        items = drafts.all_drafts(home)
        sending = [d for d in items if d.status == "sending"]
        waiting: set[str] = set()
        if sending:
            got = state.read(
                "drafts:" + ",".join(d.id for d in sending),
                lambda s: _waiting(s, sending),
            )
            waiting = set(got.get("waiting", []))
        return {"drafts": [d.to_json() | {"waiting": d.id in waiting} for d in items]}

    @r.put("/drafts/{draft_id}")
    def edit(draft_id: str, body: DraftIn) -> dict[str, Any]:
        get(draft_id)
        changes = body.model_dump(exclude_none=True)
        try:
            return drafts.update(home, draft_id, changes).to_json()
        except ValueError as e:
            raise HTTPException(
                409 if "being sent" in str(e) else 422, str(e)
            ) from None

    @r.post("/drafts/{draft_id}/send")
    def send(draft_id: str) -> dict[str, Any]:
        """One agent turn that sends the draft exactly as written."""
        d = get(draft_id)
        if d.status != "draft":
            raise HTTPException(409, "this draft is already being sent")
        if not d.to and not d.in_reply_to:
            raise HTTPException(422, "add a recipient first")
        thread_id = drafts.send_thread(d.id)
        unsent: list[bool] = []

        def turn() -> SessionResult:
            # Read it again under the turn lock: a send that waited for the
            # lock behind another send of the same draft must not send twice.
            fresh = get(draft_id)
            if fresh.status != "draft":
                raise HTTPException(409, "this draft is already being sent")
            drafts.mark_sending(home, fresh.id, thread_id)
            s = state.session()
            request = drafts.send_request(fresh, load_config(state.home).drafts)
            try:
                return s.send(thread_id, request)
            except BudgetExceeded:
                # Refused at the first model call, nothing was sent. A limit
                # reached later may come after the send.
                if not any(isinstance(m, AIMessage) for m in s.messages(thread_id)):
                    unsent.append(True)
                raise

        try:
            out = run_turn(thread_id, turn)
        except HTTPException:
            # After any other failure the owner checks the thread and reopens it.
            if unsent:
                drafts.reopen(home, d.id)
            raise
        return out | {"draft": d.id}

    @r.post("/drafts/{draft_id}/reopen")
    def reopen(draft_id: str) -> dict[str, Any]:
        """Back to an editable draft (when the send was rejected or failed)."""
        d = get(draft_id)
        if d.status == "sending":
            got = state.read(f"drafts:{d.id}", lambda s: _waiting(s, [d]))
            if got.get("busy") or got.get("waiting"):
                raise HTTPException(
                    409, "the send is waiting for your approval in Waiting for you"
                )
        return drafts.reopen(home, draft_id).to_json()

    @r.delete("/drafts/{draft_id}")
    def discard(draft_id: str) -> dict[str, Any]:
        get(draft_id)
        drafts.discard(home, draft_id)
        return {"ok": True}

    return r
