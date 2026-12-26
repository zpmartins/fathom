"""The web UI's Today screen (GET /api/today, POST /api/today/agenda). Offline."""

# ruff: noqa: F811
from __future__ import annotations

import json
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from test_mcp_agents import fathom_env as base_env  # noqa: F401

from fathom.core.agenda import Event, load_agenda, save_agenda
from fathom.core.routines import routine_thread
from fathom.core.vault import Vault
from fathom.web.app import create_app

TOKEN = "test-token-123456"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
TODAY = date.today()
PAST = (TODAY - timedelta(days=2)).isoformat()
LATER = (TODAY + timedelta(days=5)).isoformat()


@pytest.fixture
def env(base_env):
    return base_env


@pytest.fixture
def client(env):
    with TestClient(create_app(env.home, TOKEN)) as c:
        c.headers.update(AUTH)
        yield c


def seed(env, rel: str, text: str) -> None:
    page = env.vault / rel
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text(text, encoding="utf-8")
    Vault(env.vault).commit(f"seed {rel}")


def test_today_without_anything(env, client):
    r = client.get("/api/today")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["date"] == TODAY.isoformat()
    assert data["agenda"] is None and data["due"] == [] and data["to_finish"] == []
    assert data["brief"] is None


def test_today_gathers_agenda_due_and_meetings(env, client):
    seed(
        env,
        "wiki/people/ana-silva.md",
        "---\ntitle: Ana Silva\naliases: [Ana]\n---\n# Ana\n",
    )
    seed(
        env,
        "wiki/meetings/2026-12-01-sync.md",
        "# Sync\n\n"
        f"- [ ] Overdue thing 👤 [[Ana]] 📅 {PAST} ^a-aaaa\n"
        f"- [ ] Today thing 📅 {TODAY.isoformat()} ^a-bbbb\n"
        f"- [ ] Later thing 📅 {LATER} ^a-cccc\n"
        f"- [x] Done thing 📅 {PAST} ^a-dddd\n",
    )
    save_agenda(
        env.home,
        TODAY,
        [
            Event("ev1", "Atlas sync", "09:00", "09:30", ["ana", "Bob"]),
            Event("ev2", "Review", "15:00"),
        ],
    )
    # start notes for the first event: the capture is linked to it
    r = client.post(
        "/api/meetings",
        json={"title": "Atlas sync", "attendees": ["Ana"], "event_id": "ev1"},
    )
    assert r.status_code == 200, r.text
    cid = r.json()["id"]
    assert r.json()["event_id"] == "ev1"

    data = client.get("/api/today").json()
    events = data["agenda"]["events"]
    assert [e["id"] for e in events] == ["ev1", "ev2"]
    assert events[0]["people"] == [
        {"name": "ana", "page": "ana-silva"},
        {"name": "Bob", "page": None},
    ]
    assert events[0]["capture"] == {"id": cid, "status": "open", "page": None}
    assert events[1]["capture"] is None
    assert [(d["id"], d["overdue"]) for d in data["due"]] == [
        ("aaaa", True),
        ("bbbb", False),
    ]
    assert [(m["id"], m["status"]) for m in data["to_finish"]] == [(cid, "open")]


def test_start_from_an_unknown_or_bad_event(env, client):
    save_agenda(env.home, TODAY, [Event("ev1", "Sync", "09:00")])
    assert (
        client.post(
            "/api/meetings", json={"title": "X", "event_id": "nope"}
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/meetings", json={"title": "X", "event_id": "../x y"}
        ).status_code
        == 400
    )


def test_refresh_agenda_runs_one_turn(env, client):
    env.model.script.append(
        AIMessage(
            json.dumps({"events": [{"id": "n1", "title": "New", "start": "10:00"}]})
        )
    )
    r = client.post("/api/today/agenda")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["updated"] is True
    assert body["thread_id"].startswith(f"agenda-{TODAY.isoformat()}-")
    assert [e["title"] for e in body["agenda"]["events"]] == ["New"]
    assert load_agenda(env.home, TODAY).events[0].id == "n1"

    env.model.script.append(AIMessage("No calendar here."))
    body = client.post("/api/today/agenda").json()
    assert body["updated"] is False and body["agenda"] is None
    assert any("no event list" in w for w in body["warnings"])
    assert load_agenda(env.home, TODAY).events[0].id == "n1"  # kept
    assert body["thread_id"] != r.json()["thread_id"]  # a fresh thread each time


def test_answering_a_waiting_calendar_read_saves_its_events(env, client):
    from test_mcp_agents import call

    seed(env, "wiki/x.md", "# X\n")
    # the read stops for an approval (a delete asks by default)
    env.model.script.append(call("delete", {"file_path": "/vault/wiki/x.md"}, "d1"))
    body = client.post("/api/today/agenda").json()
    assert body["interrupt"] is not None and body["updated"] is False
    thread = body["thread_id"]
    # Refresh again while it waits: the same read is returned, nothing new starts
    again = client.post("/api/today/agenda").json()
    assert again["thread_id"] == thread and again["interrupt"] is not None
    env.model.script.append(
        AIMessage(
            json.dumps({"events": [{"id": "w1", "title": "Waited", "start": "11:00"}]})
        )
    )
    r = client.post(
        f"/api/approvals/{thread}",
        json={"interrupt_id": body["interrupt"]["id"], "value": {"type": "reject"}},
    )
    assert r.status_code == 200, r.text
    assert load_agenda(env.home, TODAY).events[0].title == "Waited"


def test_last_weeks_notes_are_not_linked_to_todays_event(env, client):
    save_agenda(env.home, TODAY, [Event("weekly", "Weekly sync", "09:30")])
    old = (TODAY - timedelta(days=7)).isoformat()
    seed(
        env,
        f"raw/meetings/{old}-weekly-sync.capture.md",
        f'---\ntype: capture\ntitle: "Weekly sync"\ndate: {old}\nevent_id: "weekly"\nstatus: sealed\n---\n',
    )
    ev = client.get("/api/today").json()["agenda"]["events"][0]
    assert ev["capture"] is None


def test_today_shows_the_daily_brief(env, client):
    env.model.script.append(AIMessage("## Calendar\n- None."))
    with env.open() as s:
        s.send(routine_thread("daily-brief", TODAY), "Routine 'daily-brief': go")
    brief = client.get("/api/today").json()["brief"]
    assert brief == {
        "thread_id": routine_thread("daily-brief", TODAY),
        "text": "## Calendar\n- None.",
        "waiting": False,
    }
