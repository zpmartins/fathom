"""The web UI's Today screen: one page to start the day from.

``GET /api/today`` gathers, without a model call: today's calendar events
(from the agenda cache, see ``core/agenda.py``) with the meeting notes taken
for each, the to-dos that are overdue or due today, the meetings still to
finish, and today's daily brief if the routine has run. ``GET
/api/today/prep/{event_id}`` is the prep for one event (``core/prep.py``).
``POST /api/today/agenda`` refreshes the agenda with one agent turn.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from fathom.core.actions import action_flags, duplicate_ids, scan_actions, sort_key
from fathom.core.agenda import (
    EVENT_ID_RE,
    Agenda,
    find_event,
    load_agenda,
    refresh_agenda,
)
from fathom.core.capture import all_captures
from fathom.core.config import load_config
from fathom.core.drafts import all_drafts
from fathom.core.prep import build_prep, people_index
from fathom.core.quick_capture import add_capture, filing_request, inbox_notes
from fathom.core.routines import routine_thread
from fathom.core.session import SessionResult
from fathom.core.settings import SettingsError, edit_config
from fathom.core.text import fold, split_page
from fathom.core.waiting_on import waiting_on
from fathom.core.worklog import Pages
from fathom.web.worklog_api import logged_json

BRIEF_ROUTINE = "daily-brief"


class MeIn(BaseModel):
    names: list[str] = Field(max_length=20)


class CaptureIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    kind: Literal["todo", "note", "log", "decision"] | None = None


class IssueOfferIn(BaseModel):
    decision: Literal["move", "dismiss"]


class ReviewIn(BaseModel):
    decision: Literal["accept", "reject"]
    text: str | None = Field(None, max_length=2000)  # the owner's edit


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            b.get("text", "") if isinstance(b, dict) else str(b) for b in content
        )
    return str(content)


def _captures_by_event(state: Any, day: str) -> dict[str, dict[str, Any]]:
    """Captures started from one of ``day``'s events (a recurring event can
    keep its id from week to week: last week's notes are not today's)."""
    root = state.vault.root
    out: dict[str, dict[str, Any]] = {}
    for cap in all_captures(state.vault):
        fm, _ = split_page(cap._read())
        event_id = str(fm.get("event_id") or "")
        if not event_id or str(fm.get("date") or "") != day:
            continue
        stem = cap.id.removesuffix(".capture")
        page = root / "wiki" / "meetings" / f"{stem}.md"
        out[event_id] = {
            "id": cap.id,
            "status": "sealed" if fm.get("status") == "sealed" else "open",
            "page": f"wiki/meetings/{stem}.md" if page.is_file() else None,
        }
    return out


def agenda_json(state: Any, agenda: Agenda | None) -> dict[str, Any] | None:
    if agenda is None:
        return None
    people = people_index(state.vault)
    captures = _captures_by_event(state, agenda.day)
    out = agenda.to_json()
    for ev in out["events"]:
        ev["people"] = [
            {"name": a, "page": people.get(fold(a).strip())} for a in ev["attendees"]
        ]
        ev["capture"] = captures.get(ev["id"])
    return out


def _due(state: Any, today: date) -> list[dict[str, Any]]:
    items = scan_actions(state.vault)
    dups = duplicate_ids(items)
    return [
        {
            "id": i.id,
            "text": i.text,
            "owner": i.owner,
            "due": i.due.isoformat() if i.due else None,
            "path": i.path,
            "overdue": i.due is not None and i.due < today,
            "flags": action_flags(i, today, dups),
            "priority": i.priority,
            "recur": i.recur,
        }
        for i in sorted(items, key=sort_key)
        if not i.done and i.due is not None and i.due <= today and not i.snoozed(today)
    ]


def _to_finish(state: Any) -> list[dict[str, Any]]:
    """Open captures, and ended ones that have no notes page yet."""
    root = state.vault.root
    out = []
    for cap in all_captures(state.vault):
        fm, _ = split_page(cap._read())
        stem = cap.id.removesuffix(".capture")
        status = "sealed" if fm.get("status") == "sealed" else "open"
        if status == "sealed" and (root / "wiki" / "meetings" / f"{stem}.md").is_file():
            continue
        out.append(
            {
                "id": cap.id,
                "title": str(fm.get("title") or cap.id),
                "date": str(fm.get("date") or ""),
                "status": status,
            }
        )
    return out


def _prep_minutes(state: Any) -> int | None:
    """How long before a meeting its prep is pushed (``prep:``), or None."""
    try:
        cfg = load_config(state.home).prep
    except Exception:  # noqa: BLE001 - a broken config must not hide Today
        return None
    return cfg.minutes_before if cfg.enabled else None


def _me(state: Any) -> list[str]:
    try:
        return list(load_config(state.home).me)
    except Exception:  # noqa: BLE001 - a broken config must not hide Today
        return []


def _owed_summary(state: Any, day: date) -> dict[str, Any]:
    me = _me(state)
    if not me:
        return {"me_set": False, "people": 0, "items": 0, "overdue": 0, "top": []}
    groups = waiting_on(state.vault, me, day)
    return {
        "me_set": True,
        "people": len(groups),
        "items": sum(len(g.items) for g in groups),
        "overdue": sum(g.overdue for g in groups),
        "top": [
            {
                "owner": g.owner,
                "page": g.page,
                "count": len(g.items),
                "overdue": g.overdue,
            }
            for g in groups[:4]
        ],
    }


def today_router(
    state: Any,
    run_turn: Callable[[str, Callable[[], SessionResult]], dict[str, Any]],
) -> APIRouter:
    """Routes for the Today screen; ``state`` is the ``WebState``."""
    r = APIRouter()

    def brief(today: date) -> dict[str, Any] | None:
        thread_id = routine_thread(BRIEF_ROUTINE, today)

        def read(s: Any) -> dict[str, Any]:
            messages = s.messages(thread_id)
            if not messages:
                return {"brief": None}
            text = ""
            for m in messages:
                if getattr(m, "type", None) == "ai":
                    t = _text(m.content).strip()
                    if t:
                        text = t
            waiting = s.pending(thread_id) is not None
            return {"brief": {"thread_id": thread_id, "text": text, "waiting": waiting}}

        try:
            return state.read(f"brief:{today.isoformat()}", read)["brief"]
        except HTTPException as e:
            if e.status_code == 503:  # busy with a turn and never read: skip it
                return None
            raise

    @r.get("/today")
    def today() -> dict[str, Any]:
        day = date.today()
        return {
            "date": day.isoformat(),
            "agenda": agenda_json(state, load_agenda(state.home, day)),
            "due": _due(state, day),
            "to_finish": _to_finish(state),
            "brief": brief(day),
            "inbox_notes": inbox_notes(state.vault),
            "prep_minutes": _prep_minutes(state),
            "waiting_on": _owed_summary(state, day),
            "drafts": sum(d.status == "draft" for d in all_drafts(state.home)),
        }

    @r.get("/waiting-on")
    def owed() -> dict[str, Any]:
        """Open to-dos that other people owe you, grouped by person."""
        me = _me(state)
        groups = waiting_on(state.vault, me) if me else []
        return {"me": me, "people": [g.to_json() for g in groups]}

    @r.post("/me")
    def set_me(body: MeIn) -> dict[str, Any]:
        """Who you are on to-do lines (``me:`` in config.yaml)."""
        names = list(dict.fromkeys(n.strip() for n in body.names if n.strip()))
        if any(len(n) > 120 for n in names):
            raise HTTPException(422, "a name is too long")

        def change(data: Any) -> None:
            data["me"] = names

        # Read fresh from config.yaml on each request: no session to reset.
        try:
            edit_config(state.home, change)
        except SettingsError as e:
            raise HTTPException(422, str(e)) from None
        return {"me": names}

    @r.get("/today/prep/{event_id:path}")
    def prep(event_id: str) -> dict[str, Any]:
        """What to know before one of today's events (no model call)."""
        if not EVENT_ID_RE.match(event_id):
            raise HTTPException(400, "not an event id")
        event = find_event(state.home, event_id)
        if event is None:
            raise HTTPException(404, "no such event on today's agenda")
        return build_prep(state.vault, event).to_json()

    @r.post("/today/agenda")
    def refresh() -> dict[str, Any]:
        day = date.today()
        got: dict[str, Any] = {}

        def turn() -> SessionResult:
            agenda, result, thread_id = refresh_agenda(state.session(), state.home, day)
            got["agenda"], got["thread"] = agenda, thread_id
            return result

        out = run_turn("agenda", turn)
        out["thread_id"] = got.get("thread", out["thread_id"])
        out["agenda"] = agenda_json(state, got.get("agenda"))
        out["updated"] = got.get("agenda") is not None
        if not out["updated"] and out.get("interrupt") is None:
            out["warnings"] = [
                *out.get("warnings", []),
                (
                    "The calendar reply held no event list; the agenda was not "
                    "changed. Is a calendar MCP server set up (Settings → MCP servers)?"
                ),
            ]
        return out

    # -- quick capture ------------------------------------------------------------
    @r.get("/capture")
    def capture_inbox() -> dict[str, Any]:
        return {"notes": inbox_notes(state.vault)}

    @r.post("/capture")
    def capture(body: CaptureIn) -> dict[str, Any]:
        if not body.text.strip():
            raise HTTPException(400, "nothing to capture")
        vault = state.vault
        with state.owner_change():
            try:
                cap = add_capture(vault, body.text, body.kind, source="web")
            except ValueError as e:
                raise HTTPException(400, str(e)) from None
        out = {
            "kind": cap.kind,
            "text": cap.text,
            "owner": cap.owner,
            "due": cap.due.isoformat() if cap.due else None,
            "id": cap.id,
            "commit": cap.commit,
            "tags": cap.tags or [],
        }
        if cap.logged is not None:  # a worklog entry (F-021)
            out["log"] = logged_json(cap.logged, Pages(vault))
        return out

    @r.post("/capture/mail")
    def capture_mail() -> dict[str, Any]:
        """Check the mailbox now for mails tagged for Fathom (F-037)."""
        from fathom.core.mail_capture import MailCaptureError, fetch_new, run_check

        try:
            # The mail server first, outside the turn lock: it can be slow.
            reply = fetch_new(state.home)
            with state.owner_change():
                result = run_check(state.home, reply=reply)
        except MailCaptureError as e:
            raise HTTPException(502, str(e)) from None
        return result.to_json()

    # -- captures from email that wait for review (F-039) -------------------------
    @r.get("/capture/review")
    def capture_review_list() -> dict[str, Any]:
        from fathom.core import capture_review as cr

        vault = state.vault
        try:
            waiting = cr.items(state.home)
        except cr.QueueUnreadable as e:
            raise HTTPException(409, str(e)) from None
        return {"pending": [cr.describe(vault, i) for i in waiting]}

    @r.post("/capture/review/{item_id}")
    def capture_review_answer(item_id: str, body: ReviewIn) -> dict[str, Any]:
        from fathom.core import capture_review as cr
        from fathom.core.worklog import VaultBusy

        vault = state.vault
        try:
            with state.owner_change():
                item = cr.answer(
                    state.home, vault, item_id, body.decision == "accept", body.text
                )
        except KeyError:
            raise HTTPException(404, "no capture waits with that id") from None
        except cr.QueueUnreadable as e:
            raise HTTPException(409, str(e)) from None
        except VaultBusy as e:
            raise HTTPException(409, f"{e}; it still waits") from None
        except cr.ReviewError as e:
            raise HTTPException(422, str(e)) from None
        except ValueError as e:
            raise HTTPException(409, str(e)) from None
        return cr.describe(vault, item)

    # -- two-way issue to-dos (F-048) ----------------------------------------------
    @r.post("/issue-todos/check")
    def issue_todos_check() -> dict[str, Any]:
        from fathom.core import issue_todos as jt

        try:
            with state.owner_change():
                return jt.run_check(state.home).to_json()
        except jt.IssueError as e:
            raise HTTPException(502, str(e)) from None

    @r.get("/issue-todos/offers")
    def issue_todos_offers() -> dict[str, Any]:
        from dataclasses import asdict

        from fathom.core import issue_todos as jt

        return {"offers": [asdict(o) for o in jt.offers(state.home)]}

    @r.post("/issue-todos/offers/{offer_id}")
    def issue_todos_answer(offer_id: str, body: IssueOfferIn) -> dict[str, Any]:
        from fathom.core import issue_todos as jt

        try:
            done = jt.answer(state.home, offer_id, body.decision == "move")
        except KeyError:
            raise HTTPException(404, "no such offer") from None
        except jt.IssueError as e:
            raise HTTPException(502, f"{e}; it still waits") from None
        return {"result": done}

    @r.post("/capture/file")
    def file_notes() -> dict[str, Any]:
        """One agent turn that files the inbox notes into their pages."""
        if not inbox_notes(state.vault):
            raise HTTPException(409, "no notes wait in the inbox")
        thread_id = f"capture-filing-{datetime.now():%Y-%m-%d-%H%M%S}"

        def turn() -> SessionResult:
            return state.session().send(thread_id, filing_request())

        return run_turn(thread_id, turn)

    return r
