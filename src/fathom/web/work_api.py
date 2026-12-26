"""The web UI's Actions and Meeting screens (F-004, F-003).

Actions: the open and done items from every source line, and ticking one off,
which edits exactly that source line (as ``fathom actions done`` does).

Meetings: live capture without a model. Typing a line is one append to the
capture file and takes no lock, so it never waits for an agent's turn; an open
capture stays out of every commit until ``end`` seals and commits it whole.
``review`` then starts the notes turn, whose questions wait in the approvals
panel like any other.
"""

from __future__ import annotations

import re
import tempfile
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from fathom.core.actions import (
    action_flags,
    duplicate_ids,
    is_hand_edited,
    scan_actions,
    set_action_done,
    set_action_fields,
    sort_key,
)
from fathom.core.agenda import EVENT_ID_RE, find_event
from fathom.core.capture import (
    Capture,
    CaptureSealed,
    all_captures,
    review_request,
    seal_and_commit,
)
from fathom.core.derived import refresh_derived
from fathom.core.session import SessionResult
from fathom.core.text import split_page
from fathom.core.vault import VaultError

_ACTION_ID_RE = re.compile(r"^[a-z0-9]{4,12}$")
_CAPTURE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,180}\.capture$")
_LINE_RE = re.compile(r"^- \[(\d{2}:\d{2}:\d{2})\] (.*)$")
TRANSCRIPT_WEB_EXTS = (".vtt", ".txt")
MAX_TRANSCRIPT = 5_000_000


class ActionIn(BaseModel):
    done: bool = True


class ActionFieldsIn(BaseModel):
    """Only the fields sent change; null clears one."""

    model_config = ConfigDict(extra="forbid")

    priority: Literal["high", "medium", "low"] | None = None
    snooze: date | None = None
    recur: str | None = Field(default=None, max_length=40)


class MeetingIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    attendees: list[Annotated[str, Field(max_length=200)]] = Field(
        default_factory=list, max_length=100
    )
    # a calendar event from today's agenda: the notes are linked to it
    event_id: str | None = Field(default=None, max_length=300)


class PublishIn(BaseModel):
    page: str = Field(min_length=1, max_length=300)
    body: str = Field(max_length=70_000)  # the report the owner saw


class CommentIn(BaseModel):
    text: str = Field(min_length=1, max_length=20_000)


class TranscriptIn(BaseModel):
    name: str = Field(min_length=1, max_length=300)
    text: str = Field(min_length=1, max_length=MAX_TRANSCRIPT)


class EndIn(BaseModel):
    transcript: TranscriptIn | None = None


def _attendees(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(a) for a in value if str(a).strip()]


def capture_json(cap: Capture, vault_root: Path, lines: bool = False) -> dict[str, Any]:
    fm, body = split_page(cap._read())
    stem = cap.id.removesuffix(".capture")
    page = vault_root / "wiki" / "meetings" / f"{stem}.md"
    parsed = [
        {"time": m[1], "text": m[2]}
        for line in body.splitlines()
        if (m := _LINE_RE.match(line))
    ]
    thread_id, _ = review_request(cap)
    out: dict[str, Any] = {
        "id": cap.id,
        "title": str(fm.get("title") or cap.id),
        "date": str(fm.get("date") or ""),
        "started": str(fm.get("started") or ""),
        "ended": str(fm.get("ended") or ""),
        "attendees": _attendees(fm.get("attendees")),
        "status": "sealed" if fm.get("status") == "sealed" else "open",
        "transcript": str(fm["transcript"]) if fm.get("transcript") else None,
        "count": len(parsed),
        "page": f"wiki/meetings/{stem}.md" if page.is_file() else None,
        "thread_id": thread_id,
        "event_id": str(fm["event_id"]) if fm.get("event_id") else None,
    }
    if lines:
        out["lines"] = parsed
    return out


def work_router(
    state: Any,
    run_turn: Callable[[str, Callable[[], SessionResult]], dict[str, Any]],
) -> APIRouter:
    """Routes for the Actions and Meeting screens; ``state`` is the ``WebState``."""
    r = APIRouter()

    # -- actions --------------------------------------------------------------------
    @r.get("/actions")
    def actions() -> dict[str, Any]:
        vault = state.vault
        today = date.today()
        items = scan_actions(vault)
        dups = duplicate_ids(items)
        return {
            "today": today.isoformat(),
            "hand_edited": is_hand_edited(vault),
            "items": [
                {
                    "id": i.id,
                    "text": i.text,
                    "done": i.done,
                    "owner": i.owner,
                    "due": i.due.isoformat() if i.due else None,
                    "path": i.path,
                    "line": i.line_no,
                    "initiatives": i.initiatives,
                    "platforms": i.platforms,
                    "communities": i.communities,
                    "flags": [] if i.done else action_flags(i, today, dups),
                    "priority": i.priority,
                    "recur": i.recur,
                    "snooze": i.snooze.isoformat() if i.snooze else None,
                    "snoozed": i.snoozed(today),
                    "duplicate": i.id in dups,
                }
                for i in sorted(items, key=sort_key)
            ],
        }

    @r.post("/actions/{action_id}")
    def set_done(action_id: str, body: ActionIn) -> dict[str, Any]:
        if not _ACTION_ID_RE.match(action_id):
            raise HTTPException(400, "bad action id")
        vault = state.vault
        with state.owner_change(), vault.lock():
            vault.commit_owner_edits()  # the owner's own edits keep their commit
            try:
                path = set_action_done(vault, action_id, body.done)
            except KeyError:
                raise HTTPException(
                    404, f"no action item with id {action_id}"
                ) from None
            except ValueError as e:
                raise HTTPException(409, str(e)) from None
            warnings = refresh_derived(vault, {path.relative_to(vault.root).as_posix()})
            verb = "done" if body.done else "reopened"
            sha = vault.commit(f"fathom: action {action_id} {verb}")
        return {"id": action_id, "done": body.done, "commit": sha, "warnings": warnings}

    @r.patch("/actions/{action_id}")
    def set_fields(action_id: str, body: ActionFieldsIn) -> dict[str, Any]:
        """Set or clear an item's priority, snooze date or repeat rule."""
        if not _ACTION_ID_RE.match(action_id):
            raise HTTPException(400, "bad action id")
        changes = body.model_dump(exclude_unset=True)
        if not changes:
            raise HTTPException(422, "nothing to change")
        if changes.get("recur"):
            changes["recur"] = " ".join(changes["recur"].lower().split())
        vault = state.vault
        with state.owner_change(), vault.lock():
            vault.commit_owner_edits()
            try:
                path = set_action_fields(vault, action_id, **changes)
            except KeyError:
                raise HTTPException(
                    404, f"no action item with id {action_id}"
                ) from None
            except ValueError as e:
                raise HTTPException(422, str(e)) from None
            warnings = refresh_derived(vault, {path.relative_to(vault.root).as_posix()})
            what = ", ".join(
                f"{k} {v if v is not None else 'cleared'}" for k, v in changes.items()
            )
            sha = vault.commit(f"fathom: action {action_id}: {what}")
        return {
            "id": action_id,
            **{k: (str(v) if v else None) for k, v in changes.items()},
            "commit": sha,
            "warnings": warnings,
        }

    # -- meetings -------------------------------------------------------------------
    def find(capture_id: str) -> Capture:
        if not _CAPTURE_ID_RE.match(capture_id):
            raise HTTPException(400, "bad meeting id")
        path = state.vault.root / "raw" / "meetings" / f"{capture_id}.md"
        if path.is_symlink() or not path.is_file():
            raise HTTPException(404, "no such meeting capture")
        return Capture(path)

    @r.get("/meetings")
    def meetings() -> dict[str, Any]:
        root = state.vault.root
        caps = [capture_json(c, root) for c in all_captures(state.vault)]
        open_first = [c for c in caps if c["status"] == "open"]
        sealed = sorted(
            (c for c in caps if c["status"] == "sealed"),
            key=lambda c: c["id"],
            reverse=True,
        )
        return {"meetings": open_first + sealed}

    @r.post("/meetings")
    def start(body: MeetingIn) -> dict[str, Any]:
        title = " ".join(body.title.split())
        if not title:
            raise HTTPException(400, "a title is required")
        people = list(
            dict.fromkeys(" ".join(a.split()) for a in body.attendees if a.strip())
        )
        event_id = body.event_id
        if event_id is not None:
            if not EVENT_ID_RE.match(event_id):
                raise HTTPException(400, "bad event id")
            if find_event(state.home, event_id) is None:
                raise HTTPException(404, "no such event in today's agenda")
        cap = Capture.start(state.vault, title, people, event_id=event_id)
        return capture_json(cap, state.vault.root, lines=True)

    @r.get("/meetings/{capture_id}")
    def meeting(capture_id: str) -> dict[str, Any]:
        return capture_json(find(capture_id), state.vault.root, lines=True)

    @r.post("/meetings/{capture_id}/comments")
    def comment(capture_id: str, body: CommentIn) -> dict[str, Any]:
        cap = find(capture_id)
        try:
            line = cap.append(body.text)
        except CaptureSealed:
            raise HTTPException(409, "this meeting has ended") from None
        m = _LINE_RE.match(line)
        return {"time": m[1], "text": m[2]} if m else {"time": "", "text": ""}

    @r.post("/meetings/{capture_id}/end")
    def end(capture_id: str, body: EndIn) -> dict[str, Any]:
        cap = find(capture_id)
        vault = state.vault
        if cap.status == "sealed":
            raise HTTPException(409, "this meeting has already ended")
        with tempfile.TemporaryDirectory() as tmp:
            transcript: Path | None = None
            if body.transcript is not None:
                ext = Path(body.transcript.name).suffix.lower()
                if ext not in TRANSCRIPT_WEB_EXTS:
                    raise HTTPException(
                        400, "a transcript must be a .vtt or .txt file here"
                    )
                transcript = Path(tmp) / f"transcript{ext}"
                transcript.write_text(body.transcript.text, encoding="utf-8")
            warnings: list[str] = []
            sha: str | None = None
            try:
                sha = seal_and_commit(vault, cap, transcript)
            except CaptureSealed:
                raise HTTPException(409, "this meeting has already ended") from None
            except VaultError as e:
                if cap.status != "sealed":
                    raise HTTPException(500, str(e)) from None
                # ended, but not committed: the next commit records it
                warnings.append(f"the meeting ended, but the commit failed: {e}")
            except (ValueError, OSError) as e:
                raise HTTPException(400, str(e)) from None
        out = capture_json(cap, vault.root, lines=True)
        out["commit"] = sha
        out["warnings"] = warnings
        return out

    @r.post("/meetings/{capture_id}/review")
    def review(capture_id: str) -> dict[str, Any]:
        cap = find(capture_id)
        if cap.status == "open":
            raise HTTPException(409, "end the meeting before writing the notes")
        thread_id, text = review_request(cap)

        def turn() -> SessionResult:
            s = state.session()
            if s.pending(thread_id) is not None:
                raise HTTPException(
                    409, "the notes are waiting for your answer; see Waiting for you"
                )
            return s.send(thread_id, text)

        return run_turn(thread_id, turn)

    # -- publish a status page (F-049) ------------------------------
    @r.get("/publish/preview")
    def publish_preview(page: str) -> dict[str, Any]:
        from fathom.core import status_publish as cp

        try:
            report, spec = cp.preview(state.home, page)
        except cp.PublishError as e:
            raise HTTPException(404, str(e)) from None
        return {
            "available": spec is not None,
            "why": None if spec is not None else cp.NO_SOURCE,
            "page": report.page,
            "title": report.title,
            "body": report.body,
            "target": report.target(),
            "ready": spec is not None and bool(report.publish_page or report.space),
        }

    @r.post("/publish")
    def publish(body: PublishIn) -> dict[str, Any]:
        from fathom.core import status_publish as cp

        try:
            with state.owner_change():
                return cp.publish(state.home, body.page, body.body)
        except cp.PublishError as e:
            raise HTTPException(409, str(e)) from None

    return r
