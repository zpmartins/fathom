"""Today's agenda cache (core/agenda.py). Offline."""

from __future__ import annotations

import json
import stat
from datetime import date, datetime, timedelta

from langchain_core.messages import AIMessage
from test_mcp_agents import fathom_env  # noqa: F401

from fathom.core.agenda import (
    Event,
    agenda_day,
    agenda_thread,
    find_event,
    load_agenda,
    parse_events,
    refresh_agenda,
    save_agenda,
)


def test_parse_events_normalises_and_sorts():
    reply = """```json
{"events": [
  {"id": "b", "title": "  Late   sync ", "start": "2026-12-10T15:00:00", "end": "16:00"},
  {"id": "a", "title": "Standup", "start": "9:05", "attendees": ["Ana", "Ana", " "],
   "join_url": "https://meet.example.com/x"},
  {"title": "Holiday", "start": ""},
  {"id": "c", "title": "", "start": "10:00"},
  {"id": "x y", "title": "Odd id", "start": "25:00", "join_url": "javascript:alert(1)"},
  "nonsense"
]}
```"""
    events = parse_events(reply)
    assert events is not None
    assert [e.title for e in events] == ["Holiday", "Odd id", "Standup", "Late sync"]
    standup = events[2]
    assert standup.start == "09:05" and standup.attendees == ["Ana"]
    assert standup.join_url == "https://meet.example.com/x"
    odd = events[1]
    assert odd.start == "" and odd.join_url == "" and odd.id.startswith("ev-")
    assert events[3].start == "15:00" and events[3].end == "16:00"


def test_parse_events_rejects_replies_without_a_list():
    assert parse_events(None) is None
    assert parse_events("I could not read the calendar.") is None
    assert parse_events('{"events": null}') is None
    assert parse_events("[]") == []


def test_save_load_find_and_prune(tmp_path):
    today = date(2026, 12, 10)
    old = today - timedelta(days=20)
    save_agenda(tmp_path, old, [], now=datetime(2026, 11, 20, 7))
    assert load_agenda(tmp_path, old) is not None
    agenda = save_agenda(
        tmp_path,
        today,
        [Event("e1", "Sync", "09:00", attendees=["Ana"])],
        now=datetime(2026, 12, 10, 7, 0, 5),
    )
    assert agenda.fetched_at == "2026-12-10T07:00:05"
    path = tmp_path / "agenda" / "2026-12-10.json"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert load_agenda(tmp_path, old) is None  # pruned
    got = load_agenda(tmp_path, today)
    assert got is not None and got.events[0].attendees == ["Ana"]
    assert find_event(tmp_path, "e1", today).title == "Sync"
    assert find_event(tmp_path, "nope", today) is None
    path.write_text("{broken", encoding="utf-8")
    assert load_agenda(tmp_path, today) is None


def test_refresh_agenda_saves_the_reply(fathom_env):  # noqa: F811
    env = fathom_env
    env.model.script.append(
        AIMessage(
            json.dumps(
                {"events": [{"id": "x1", "title": "Planning", "start": "14:00"}]}
            )
        )
    )
    with env.open() as s:
        agenda = refresh_agenda(s, env.home)
    agenda, result, thread = agenda
    assert agenda is not None and [e.id for e in agenda.events] == ["x1"]
    assert thread.startswith(f"agenda-{date.today().isoformat()}-")
    assert result.interrupt is None
    assert load_agenda(env.home, date.today()).events[0].title == "Planning"
    sent = str(env.model.seen[-1][-1].content)
    assert "inbox-calendar" in sent and date.today().isoformat() in sent


def test_refresh_agenda_keeps_the_cache_on_a_bad_reply(fathom_env):  # noqa: F811
    env = fathom_env
    save_agenda(env.home, date.today(), [Event("k", "Kept", "08:00")])
    env.model.script.append(AIMessage("The calendar is not connected."))
    with env.open() as s:
        agenda, _, _ = refresh_agenda(s, env.home)
    assert agenda is None
    assert load_agenda(env.home, date.today()).events[0].title == "Kept"
    t = agenda_thread(date(2026, 1, 2), datetime(2026, 1, 2, 9, 5, 7, 12))
    assert t == "agenda-2026-01-02-090507000012"
    assert agenda_day(t) == date(2026, 1, 2) and agenda_day("agenda-x") is None


def test_times_in_the_shapes_models_write():
    from fathom.core.agenda import _hhmm

    cases = {
        "2:00 PM": "14:00",
        "12:30 am": "00:30",
        "12 pm": "12:00",
        "9:05": "09:05",
        "09:30:00": "09:30",
        "2026-12-10 14:00": "14:00",
        "2026-12-10T08:15:00": "08:15",
        "14": "",
        "13:00 PM": "",
        "25:00": "",
        "noon": "",
        "9.30": "09:30",
    }
    assert {k: _hhmm(k) for k in cases} == cases


def test_cli_agenda_lists_refreshes_and_fails_cleanly(fathom_env):  # noqa: F811
    from typer.testing import CliRunner

    from fathom.cli.app import app

    env = fathom_env
    runner = CliRunner()
    r = runner.invoke(app, ["agenda"])
    assert r.exit_code == 0 and "No agenda for today yet" in r.output
    env.model.script.append(
        AIMessage(
            '{"events": [{"id": "e1", "title": "Standup", "start": "09:00", '
            '"end": "09:15", "attendees": ["Ana"]}]}'
        )
    )
    r = runner.invoke(app, ["agenda", "--refresh"])
    assert r.exit_code == 0, r.output
    assert "09:00-09:15  Standup  (Ana)  [e1]" in r.output
    env.model.script.append(AIMessage("nothing"))
    r = runner.invoke(app, ["agenda", "--refresh"])
    assert r.exit_code == 1 and "no event list" in r.output
    assert "Standup" in runner.invoke(app, ["agenda"]).output  # cache kept


def test_meeting_start_takes_the_event_from_the_agenda(fathom_env):  # noqa: F811
    from typer.testing import CliRunner

    from fathom.cli.app import app

    env = fathom_env
    save_agenda(
        env.home,
        date.today(),
        [Event("e9", "Atlas review", "10:00", attendees=["Ana"])],
    )
    r = CliRunner().invoke(app, ["meeting", "start", "--event", "e9"], input="/end\n")
    assert r.exit_code == 0, r.output
    cap = next((env.vault / "raw" / "meetings").glob("*.capture.md")).read_text()
    assert 'title: "Atlas review"' in cap and '"Ana"' in cap and 'event_id: "e9"' in cap
    assert not env.model.seen  # no model call: the agenda had it
