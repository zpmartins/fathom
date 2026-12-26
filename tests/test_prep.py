"""Meeting prep (core/prep.py): the gathered prep, the API, the CLI and the
notices before a meeting. Offline: no model is called."""

# ruff: noqa: F811
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from test_mcp_agents import fathom_env as base_env  # noqa: F401
from typer.testing import CliRunner

from fathom.core import notify, prep
from fathom.core.agenda import Event, save_agenda
from fathom.core.config import load_config
from fathom.core.vault import Vault
from fathom.web.app import create_app

TOKEN = "test-token-123456"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
TODAY = date.today()
PAST = (TODAY - timedelta(days=2)).isoformat()


@pytest.fixture
def env(base_env):
    return base_env


def seed(env, rel: str, text: str) -> None:
    page = env.vault / rel
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text(text, encoding="utf-8")


@pytest.fixture
def seeded(env):
    seed(env, "wiki/orgs/acme.md", "---\ntype: org\ntitle: Acme Ltd\n---\n# Acme\n")
    seed(
        env,
        "wiki/people/ana-silva.md",
        "---\ntype: person\ntitle: Ana Silva\naliases: [Ana]\nrole: CTO\n"
        'org: "[[acme]]"\n---\n# Ana\n',
    )
    seed(
        env, "wiki/people/bob-lee.md", "---\ntype: person\ntitle: Bob Lee\n---\n# Bob\n"
    )
    seed(
        env,
        "wiki/initiatives/atlas.md",
        "---\ntype: initiative\ntitle: Project Atlas\nstatus: amber\n"
        "status_reason: Cutover slipped\n---\n# Atlas\n",
    )
    for i, (day, who) in enumerate(
        [
            ("2026-01-05", "[[Ana Silva]]"),
            ("2026-02-05", "[[Bob Lee]]"),
            ("2026-03-05", "[[Ana]]"),
        ]
    ):
        seed(
            env,
            f"wiki/meetings/{day}-m{i}.md",
            f"---\ntype: meeting\ntitle: Meeting {i}\ndate: {day}\n"
            f'attendees: ["{who}", "[[Zed]]"]\ninitiatives: ["[[atlas]]"]\n---\n'
            f"# Meeting {i}\n\n## Summary\n\nWe talked about thing {i}.\n\n## Decisions\n\n- x\n",
        )
    seed(
        env,
        "wiki/meetings/2026-03-05-m2.md",
        (env.vault / "wiki/meetings/2026-03-05-m2.md").read_text()
        + f"\n- [ ] Send the plan 👤 [[Ana]] 📅 {PAST} ^a-aaaa\n"
        "- [ ] Someone else's 👤 [[Carla]] ^a-bbbb\n"
        "- [x] Done already 👤 [[Ana]] ^a-cccc\n",
    )
    Vault(env.vault).commit("seed")
    return env


def test_build_prep_gathers_people_todos_meetings_and_goals(seeded):
    ev = Event("ev1", "Atlas sync", "09:00", "09:30", ["Ana", "Bob Lee", "Guest"])
    p = prep.build_prep(Vault(seeded.vault), ev, TODAY)
    assert [(x.name, x.page, x.role, x.org) for x in p.people] == [
        ("Ana", "wiki/people/ana-silva.md", "CTO", "Acme Ltd"),
        ("Bob Lee", "wiki/people/bob-lee.md", "", ""),
        ("Guest", None, "", ""),
    ]
    assert [(t.id, t.overdue) for t in p.todos] == [("aaaa", True)]
    # newest first, all three share an attendee; the Zed-only link is ignored
    assert [m.title for m in p.meetings] == ["Meeting 2", "Meeting 1", "Meeting 0"]
    assert p.meetings[0].summary == "We talked about thing 2."
    assert p.meetings[1].shared == ["bob-lee"]
    assert [(g.title, g.status, g.reason) for g in p.goals] == [
        ("Project Atlas", "amber", "Cutover slipped")
    ]
    text = prep.render(p)
    assert "Ana (CTO, Acme Ltd)" in text and "Send the plan" in text
    assert "Project Atlas [amber]: Cutover slipped" in text


def test_build_prep_skips_meetings_on_or_after_today_and_unknown_people(seeded):
    ev = Event("ev1", "Chat", "09:00", "", ["Nobody Known"])
    p = prep.build_prep(Vault(seeded.vault), ev, date(2026, 2, 1))
    assert p.todos == [] and p.meetings == [] and p.goals == []
    p = prep.build_prep(
        Vault(seeded.vault), Event("e", "x", "", "", ["Ana"]), date(2026, 3, 5)
    )
    assert [m.title for m in p.meetings] == ["Meeting 0"]  # not the one held that day


def test_prep_api(seeded):
    save_agenda(seeded.home, TODAY, [Event("ev/1", "Atlas sync", "09:00", "", ["Ana"])])
    with TestClient(create_app(seeded.home, TOKEN)) as c:
        c.headers.update(AUTH)
        r = c.get("/api/today/prep/ev/1")
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["event"]["title"] == "Atlas sync"
        assert data["people"][0]["page"] == "wiki/people/ana-silva.md"
        assert data["todos"][0]["id"] == "aaaa"
        assert c.get("/api/today/prep/nope").status_code == 404
        assert c.get("/api/today/prep/%20bad").status_code == 400
        assert c.get("/api/today").json()["prep_minutes"] == 10


def test_prep_cli_prints_the_next_event(seeded, monkeypatch):
    from fathom.cli.app import app

    save_agenda(
        seeded.home, TODAY, [Event("ev1", "Atlas sync", "23:58", "23:59", ["Ana"])]
    )
    monkeypatch.setattr(
        "fathom.cli.app.datetime",
        type("D", (), {"now": staticmethod(lambda: datetime(2026, 1, 1, 8, 0))}),
    )
    r = CliRunner().invoke(app, ["prep"])
    assert r.exit_code == 0, r.output
    assert "Atlas sync (23:58–23:59)" in r.output and "Send the plan" in r.output
    r = CliRunner().invoke(app, ["prep", "ev1"])
    assert r.exit_code == 0 and "Ana (CTO, Acme Ltd)" in r.output


def test_prep_cli_without_a_meeting_left(seeded, monkeypatch):
    from fathom.cli.app import app

    save_agenda(seeded.home, TODAY, [])
    r = CliRunner().invoke(app, ["prep"])
    assert r.exit_code != 0 and "no meeting left" in r.output


# -- notices --------------------------------------------------------------------


def test_due_events_window(env):
    save_agenda(
        env.home,
        TODAY,
        [
            Event("a", "A", "09:05"),
            Event("b", "B", "09:20"),
            Event("c", "C", "08:59"),
            Event("d", "All day", ""),
        ],
    )
    now = datetime.combine(TODAY, datetime.min.time()).replace(hour=9)
    assert [(e.id, m) for e, m in prep.due_events(env.home, now, 10)] == [("a", 5)]
    assert [e.id for e, _ in prep.due_events(env.home, now, 30)] == ["a", "b"]


def test_notice_text_names_nothing_unless_details():
    ev = Event("a", "Secret merger talk", "09:05", "", ["A", "B", "C", "D"])
    plain = prep.notice_text(ev, 5, details=False)
    assert "Secret" not in plain and "A" not in plain.replace("A meeting", "")
    assert plain == "a meeting starts in 5 min (09:05). Its prep is on the Today page."
    assert prep.notice_text(ev, 0, True) == (
        "Secret merger talk starts now (09:05) with A, B, C +1."
    )


def test_check_and_notify_sends_once_and_retries_failures(env, monkeypatch):
    sent: list[tuple[str, str, str]] = []
    ok = {"v": False}

    def fake_send(home, routine, outcome, *, force=False, text=None):
        sent.append((routine, outcome, text))
        return notify.Sent(ok["v"], "x")

    monkeypatch.setattr(notify, "send", fake_send)
    save_agenda(env.home, TODAY, [Event("a", "A", "09:05")])
    now = datetime.combine(TODAY, datetime.min.time()).replace(hour=9)
    assert prep.check_and_notify(env.home, now) == []  # not delivered
    ok["v"] = True
    assert prep.check_and_notify(env.home, now) == ["a"]
    assert prep.check_and_notify(env.home, now + timedelta(minutes=2)) == []
    assert len(sent) == 2 and sent[-1][:2] == ("fathom:prep", "prep")
    state = json.loads((env.home / prep.STATE_FILE).read_text())
    assert state == {TODAY.isoformat(): ["a"]}


def test_check_and_notify_prunes_other_days_and_honours_off(env, monkeypatch):
    monkeypatch.setattr(notify, "send", lambda *a, **k: notify.Sent(True, "x"))
    (env.home / prep.STATE_FILE).write_text('{"2020-01-01": ["old"]}')
    save_agenda(env.home, TODAY, [])
    now = datetime.combine(TODAY, datetime.min.time()).replace(hour=9)
    prep.check_and_notify(env.home, now)
    assert json.loads((env.home / prep.STATE_FILE).read_text()) == {
        TODAY.isoformat(): []
    }
    cfg = env.home / "config.yaml"
    cfg.write_text(cfg.read_text() + "\nprep:\n  enabled: false\n")
    save_agenda(env.home, TODAY, [Event("a", "A", "09:05")])
    assert prep.check_and_notify(env.home, now) == []


def test_broken_state_file_is_ignored(env, monkeypatch):
    monkeypatch.setattr(notify, "send", lambda *a, **k: notify.Sent(True, "x"))
    (env.home / prep.STATE_FILE).write_text("[not a dict")
    save_agenda(env.home, TODAY, [Event("a", "A", "09:05")])
    now = datetime.combine(TODAY, datetime.min.time()).replace(hour=9)
    assert prep.check_and_notify(env.home, now) == ["a"]


def test_wanted_schedule_needs_a_notify_url(env):
    cfg = load_config(env.home)
    assert prep.wanted_schedule(cfg) is None
    cfg.notify.url = "https://ntfy.sh/x"
    assert prep.wanted_schedule(cfg) == prep.CHECK_EVERY
    cfg.prep.enabled = False
    assert prep.wanted_schedule(cfg) is None


def test_scheduler_adds_the_check_once_notify_has_a_url(env):
    from fathom.core.scheduler import build_scheduler, sync_jobs

    cfg = env.home / "config.yaml"
    sched = build_scheduler(env.home, lambda name: None)
    sched.start(paused=True)
    try:
        assert sched.get_job(prep.JOB_ID) is None
        cfg.write_text(
            cfg.read_text() + "\nnotify:\n  url: https://ntfy.sh/x\n", encoding="utf-8"
        )
        sync_jobs(sched, env.home, lambda name: None)
        job = sched.get_job(prep.JOB_ID)
        assert job is not None and job.executor == "prep"
        cfg.write_text(cfg.read_text() + "prep:\n  enabled: false\n", encoding="utf-8")
        sync_jobs(sched, env.home, lambda name: None)
        assert sched.get_job(prep.JOB_ID) is None
    finally:
        sched.shutdown(wait=False)
