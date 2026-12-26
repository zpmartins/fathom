"""Calendar capture from email (F-038): offline, no model, no calendar server."""

from __future__ import annotations

import contextlib
import json
from datetime import datetime

import pytest
from test_mail_capture import ME, NOW, SOURCE, mail, reply, todos
from test_mcp_agents import fathom_env as base_env  # noqa: F401

from fathom.core import capture_review as cr
from fathom.core import mail_capture as mc
from fathom.core import mail_events as me
from fathom.core.vault import Vault

THU = datetime(2026, 12, 17, 10, 0)  # a Thursday


@pytest.mark.parametrize(
    "text, start, minutes, title",
    [
        ("event: Lunch with Ana friday 12:30 for 1h", "2026-12-18 12:30", 60, "Lunch with Ana"),
        ("event: Call the bank tomorrow at 9", "2026-12-18 09:00", 30, "Call the bank"),
        ("event: Dentist 3pm", "2026-12-17 15:00", 30, "Dentist"),
        ("event: Budget review 22/12 14.00 for 45m", "2026-12-22 14:00", 45, "Budget review"),
        ("event: Cutover drill on 2026-12-29 at 7am for 1.5h", "2026-12-29 07:00", 90, "Cutover drill"),
        ("Plain text next tue 16:15", "2026-12-22 16:15", 30, "Plain text"),
    ],
)
def test_parse_event(text, start, minutes, title):
    ev = me.parse_event(text, THU)
    assert (f"{ev.start:%Y-%m-%d %H:%M}", ev.minutes, ev.title) == (start, minutes, title)


@pytest.mark.parametrize(
    "text, why",
    [
        ("event: Ana's birthday friday", "say when it starts"),
        ("event: Standup 8:00", "already passed"),
        ("event: Offsite friday 9:00 for 13h", "5 minutes to 12 hours"),
        ("event: Room 12 friday", "say when it starts"),
    ],
)
def test_parse_event_refuses(text, why):
    with pytest.raises(me.EventError, match=why):
        me.parse_event(text, THU)


CALENDAR = """  calendar:
    server: calendar
    tool: add_event
    args:
      title: "{subject}"
      begin: {at: "{start_utc}", zone: UTC}
      finish: {at: "{end_utc}", zone: UTC}
"""


def test_the_calendar_says_what_to_call(env):
    cc = me.target(env.home)
    assert (cc["server"], cc["tool"]) == ("calendar", "add_event")
    ev = me.parse_event("event: Lunch friday 12:30", THU)
    args = me.call_args(cc, ev)
    assert args["title"] == "Lunch" and args["begin"]["zone"] == "UTC"
    start = datetime.fromisoformat(args["begin"]["at"])
    end = datetime.fromisoformat(args["finish"]["at"])
    assert (end - start).seconds == 30 * 60


def test_fill_keeps_a_lone_placeholder_typed():
    assert me.fill({"n": "{minutes}", "t": "for {minutes} min"}, {"minutes": 45}) == {
        "n": 45,
        "t": "for 45 min",
    }


@pytest.fixture
def env(base_env, monkeypatch):  # noqa: F811
    cfg = base_env.home / "config.yaml"
    cfg.write_text(
        cfg.read_text()
        + f"mail_capture:\n  enabled: true\n  safe_senders: [{ME}]\n"
        + SOURCE
        + CALENDAR
    )
    monkeypatch.setattr(me, "now", lambda: datetime(2026, 12, 18, 9, 0))
    return base_env


def _queue(env, subject):
    r = mc.run_check(env.home, now=NOW, reply=reply(mail("e1", subject)))
    [o] = r.outcomes
    return o


def test_an_event_always_waits_even_with_review_off(env, monkeypatch):
    monkeypatch.setattr("fathom.core.doctor.open_hub", lambda *a: pytest.fail("not before accept"))
    o = _queue(env, "[fathom event] Lunch with Ana friday 12:30 for 1h")
    assert o.status == "queued"
    [w] = cr.items(env.home)
    p = cr.preview(Vault(env.vault), w)
    assert p["kind"] == "event" and p["text"] == "Lunch with Ana"
    assert p["when"] == "Fri 2026-12-25 12:30–13:30"  # mailed on a Friday: next week's
    assert not [t for t in todos(env) if "Lunch" in t.text]


def test_add_to_calendar_calls_the_create_tool(env, monkeypatch):
    calls = []

    class Hub:
        def call_full(self, server, tool, args, max_chars=0):
            calls.append((server, tool, args))
            return json.dumps({"id": "AAMk"})

    monkeypatch.setattr("fathom.core.doctor.open_hub", lambda *a: contextlib.nullcontext(Hub()))
    _queue(env, "[fathom meeting] Budget call tomorrow at 9")
    [w] = cr.items(env.home)
    done = cr.answer(env.home, Vault(env.vault), w.id, True)
    assert done.status == "accepted"
    assert done.result == "event: Budget call, Sat 2026-12-19 09:00–09:30; added to the calendar (calendar)"
    [(server, tool, args)] = calls
    assert (server, tool) == ("calendar", "add_event")
    assert args["title"] == "Budget call"


def test_a_blocked_or_refused_create_leaves_it_waiting(env, monkeypatch):
    _queue(env, "[fathom event] Lunch friday 12:30")
    [w] = cr.items(env.home)
    (env.home / "mcp_tools.json").write_text(
        json.dumps({"servers": {"calendar": {"tools": {"add_event": {"permission": "deny"}}}}})
    )
    with pytest.raises(cr.ReviewError, match="set to Block.*still waits"):
        cr.answer(env.home, Vault(env.vault), w.id, True)
    (env.home / "mcp_tools.json").unlink()

    class Hub:
        def call_full(self, *a, **k):
            return "Error: calendar: not signed in"

    monkeypatch.setattr("fathom.core.doctor.open_hub", lambda *a: contextlib.nullcontext(Hub()))
    with pytest.raises(cr.ReviewError, match="not signed in"):
        cr.answer(env.home, Vault(env.vault), w.id, True)
    assert cr.items(env.home)[0].status == "pending"
    cr.answer(env.home, Vault(env.vault), w.id, False)
    assert cr.items(env.home) == []


def test_a_past_or_vague_event_cannot_be_added(env, monkeypatch):
    _queue(env, "[fathom event] Ana's birthday friday")
    [w] = cr.items(env.home)
    assert "say when it starts" in cr.preview(Vault(env.vault), w)["problem"]
    with pytest.raises(cr.ReviewError, match="say when"):
        cr.answer(env.home, Vault(env.vault), w.id, True)
    # fixed with an edit, but by then the time has gone
    monkeypatch.setattr(me, "now", lambda: datetime(2027, 1, 30, 9, 0))
    with pytest.raises(cr.ReviewError, match="already passed"):
        cr.answer(env.home, Vault(env.vault), w.id, True, "event: Ana's birthday friday 18:00")


def test_dummy_mode_adds_to_the_dummy_calendar(env, monkeypatch):
    from fathom.core import dummy

    monkeypatch.setattr(dummy, "enabled", lambda: True)
    mc.send_dummy(env.home, "[fathom] event: Pairing with Lena tomorrow 10:00", ME)
    mc.run_check(env.home, now=NOW)
    [w] = cr.items(env.home)
    done = cr.answer(env.home, Vault(env.vault), w.id, True)
    assert done.result.endswith("added to the dummy calendar")
    [ev] = me.dummy_events(env.home)
    assert (ev["subject"], ev["start"]) == ("Pairing with Lena", "2026-12-19T10:00")


def test_no_calendar_says_how_to_get_one(base_env, monkeypatch):  # noqa: F811
    cfg = base_env.home / "config.yaml"
    cfg.write_text(
        cfg.read_text()
        + "mail_capture:\n  enabled: true\n  safe_senders: [" + ME + "]\n"
        + "  source: {server: mymail, tool: list, items: data.messages, id: id, subject: title, from: sender.address}\n"
    )
    (base_env.home / "mcp.json").write_text(json.dumps({"mymail": {"command": "x"}}))
    monkeypatch.setattr(me, "now", lambda: datetime(2026, 12, 18, 9, 0))
    mc.run_check(base_env.home, now=NOW, reply=reply(mail("e1", "[fathom] event: Lunch friday 12:30")))
    [w] = cr.items(base_env.home)
    with pytest.raises(cr.ReviewError, match="no calendar"):
        cr.answer(base_env.home, Vault(base_env.vault), w.id, True)
