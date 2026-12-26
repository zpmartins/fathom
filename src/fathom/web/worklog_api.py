"""Routes for the worklog (F-021): the timeline, written entries, the pages
it can be filtered by. No model is called."""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from fathom.core import worklog as wl

_STEM_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,200}$")


class EntryIn(BaseModel):
    text: str = Field(min_length=1, max_length=wl.MAX_TEXT * 2)


def _day(value: str | None, name: str) -> date | None:
    if value is None or value == "":
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise HTTPException(400, f"{name} is not a date (YYYY-MM-DD)") from None


def _stem(value: str | None, name: str) -> str | None:
    if value is None or value == "":
        return None
    if not _STEM_RE.match(value):
        raise HTTPException(400, f"not a page name: {name}")
    return value


def logged_json(logged: wl.Logged, pages: wl.Pages) -> dict[str, Any]:
    d = logged.draft
    return {
        "id": logged.id,
        "day": d.day.isoformat(),
        "time": d.time,
        "minutes": d.minutes,
        "path": logged.path,
        "commit": logged.commit,
        "parts": wl.text_parts(d.text, pages),
        "linked": [p.as_json() for p in d.pages],
        "unknown": d.unknown,
    }


def worklog_router(state: Any) -> APIRouter:
    r = APIRouter()

    @r.get("/worklog")
    def timeline(
        start: str | None = None,
        end: str | None = None,
        days: int | None = None,
        person: str | None = None,
        initiative: str | None = None,
        platform: str | None = None,
        community: str | None = None,
        show: str = "all",
    ) -> dict[str, Any]:
        """Entries from ``start`` to ``end`` (default: the last ``days`` days,
        or today), oldest first, with each day's totals.

        ``show``: ``all``, ``written`` (the owner's lines) or ``activity``."""
        if show not in ("all", "written", "activity"):
            raise HTTPException(400, "show must be all, written or activity")
        today = date.today()
        last = _day(end, "end") or today
        first = _day(start, "start")
        if first is None:
            n = days if days is not None else 1
            if not 1 <= n <= wl.MAX_DAYS:
                raise HTTPException(400, f"days must be 1 to {wl.MAX_DAYS}")
            first = last - timedelta(days=n - 1)
        flt = wl.Filter(
            _stem(person, "person"),
            _stem(initiative, "initiative"),
            _stem(platform, "platform"),
            _stem(community, "community"),
        )
        vault = state.vault
        pages = wl.Pages(vault)
        try:
            entries = wl.worklog(
                vault,
                state.home,
                first,
                last,
                flt,
                written=show != "activity",
                activity=show != "written",
                pages=pages,
            )
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        return {
            "start": first.isoformat(),
            "end": last.isoformat(),
            "today": today.isoformat(),
            "entries": [e.as_json(pages) for e in entries],
            "days": wl.day_totals(entries, first, last),
        }

    @r.get("/worklog/pages")
    def filter_pages() -> dict[str, Any]:
        """The people, initiatives, platforms and communities the log can be
        filtered by."""
        pages = wl.Pages(state.vault)
        return {
            kind: [
                {"stem": p.stem, "title": p.title, "path": p.path}
                for p in sorted(pages.kinds[k], key=lambda p: p.title.casefold())
            ]
            for kind, k in (
                ("people", "person"),
                ("initiatives", "initiative"),
                ("platforms", "platform"),
                ("communities", "community"),
            )
        }

    @r.post("/worklog/preview")
    def preview(body: EntryIn) -> dict[str, Any]:
        """What a typed line would be logged as (nothing is written)."""
        from datetime import datetime

        pages = wl.Pages(state.vault)
        try:
            d = wl.parse_entry(body.text, pages, datetime.now())
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        return {
            "day": d.day.isoformat(),
            "time": d.time,
            "minutes": d.minutes,
            "parts": wl.text_parts(d.text, pages),
            "linked": [p.as_json() for p in d.pages],
            "unknown": d.unknown,
        }

    @r.post("/worklog")
    def add(body: EntryIn) -> dict[str, Any]:
        if not body.text.strip():
            raise HTTPException(400, "nothing to log")
        vault = state.vault
        with state.owner_change():
            try:
                logged = wl.add_entry(vault, body.text, source="web")
            except ValueError as e:
                raise HTTPException(400, str(e)) from None
        return logged_json(logged, wl.Pages(vault))

    @r.delete("/worklog/{day}/{entry_id}")
    def remove(day: str, entry_id: str) -> dict[str, Any]:
        d = _day(day, "day")
        assert d is not None
        with state.owner_change():
            try:
                sha = wl.remove_entry(state.vault, d, entry_id)
            except ValueError as e:
                raise HTTPException(400, str(e)) from None
            except KeyError:
                raise HTTPException(404, "no such entry") from None
        return {"removed": entry_id, "commit": sha}

    return r
