"""To-dos with priority, repeat and snooze: the line signs, ticking a
repeating item, the API, the CLI and quick capture. Offline."""

# ruff: noqa: F811
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from test_mcp_agents import fathom_env as base_env  # noqa: F401
from typer.testing import CliRunner

from fathom.core.actions import (
    action_flags,
    next_due,
    parse_line,
    scan_actions,
    set_action_done,
    set_action_fields,
    sort_key,
)
from fathom.core.quick_capture import parse_capture
from fathom.core.vault import Vault
from fathom.web.app import create_app

TOKEN = "test-token-123456"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
TODAY = date.today()


@pytest.fixture
def env(base_env):
    return base_env


def seed(env, text: str) -> None:
    page = env.vault / "wiki/meetings/2026-12-01-sync.md"
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text(text, encoding="utf-8")
    Vault(env.vault).commit("seed")


def page(env) -> str:
    return (env.vault / "wiki/meetings/2026-12-01-sync.md").read_text(encoding="utf-8")


def test_parse_signs_in_any_order():
    it = parse_line(
        "- [ ] Report 👤 [[Ana]] 📅 2026-12-10 ⏳ 2026-12-12 🔁 every week ⏫ #initiative/x ^a-abcd"
    )
    assert (it.text, it.owner, it.priority, it.recur, it.snooze) == (
        "Report",
        "Ana",
        "high",
        "every week",
        date(2026, 12, 12),
    )
    assert it.initiatives == ["x"]
    plain = parse_line("- [ ] Plain 📅 2026-12-10 ^a-abcd")
    assert (plain.priority, plain.recur, plain.snooze) == (None, None, None)
    # an unknown rule is not a repeat
    assert parse_line("- [ ] X 🔁 every blue moon ^a-abcd").recur is None


@pytest.mark.parametrize(
    "rule,after,expected",
    [
        ("every day", date(2026, 12, 10), date(2026, 12, 11)),
        ("every 3 days", date(2026, 12, 10), date(2026, 12, 13)),
        ("every weekday", date(2026, 12, 11), date(2026, 12, 14)),  # Fri -> Mon
        ("every week", date(2026, 12, 10), date(2026, 12, 17)),
        ("every 2 weeks", date(2026, 12, 1), date(2026, 12, 15)),
        ("every month", date(2026, 1, 31), date(2026, 2, 28)),
        ("every year", date(2024, 2, 29), date(2025, 2, 28)),
        ("every monday", date(2026, 12, 14), date(2026, 12, 21)),  # a Monday
        ("every friday", date(2026, 12, 14), date(2026, 12, 18)),
    ],
)
def test_next_due(rule, after, expected):
    assert next_due(rule, after) == expected


def test_sort_and_flags():
    a = parse_line("- [ ] A 📅 2026-12-10 🔽 ^a-aaaa")
    b = parse_line("- [ ] B 📅 2026-12-10 ⏫ ^a-bbbb")
    c = parse_line("- [ ] C 📅 2026-12-10 ^a-cccc")
    assert [i.id for i in sorted([a, b, c], key=sort_key)] == ["bbbb", "cccc", "aaaa"]
    late = parse_line("- [ ] Late 👤 [[A]] 📅 2026-12-01 ⏳ 2026-12-20 ^a-dddd")
    assert "overdue" not in action_flags(late, date(2026, 12, 10), set())
    assert "overdue" in action_flags(late, date(2026, 12, 20), set())


def test_ticking_a_repeating_item_adds_the_next(env):
    seed(
        env,
        "# Sync\n\n"
        "- [ ] Weekly report 👤 [[Ana]] 📅 2026-12-07 ⏫ 🔁 every week ⏳ 2026-12-08 #initiative/x ^a-aaaa\n"
        "- [ ] Other ^a-bbbb\n",
    )
    v = Vault(env.vault)
    set_action_done(v, "aaaa", today=date(2026, 12, 10))
    lines = page(env).splitlines()
    assert lines[2].startswith("- [x] Weekly report")
    nxt = parse_line(lines[3])
    assert (nxt.text, nxt.owner, nxt.due, nxt.priority, nxt.recur, nxt.snooze) == (
        "Weekly report",
        "Ana",
        date(2026, 12, 14),
        "high",
        "every week",
        None,
    )
    assert nxt.initiatives == ["x"] and nxt.id != "aaaa" and not nxt.done
    # untick and tick again: no second copy
    set_action_done(v, "aaaa", done=False)
    set_action_done(v, "aaaa", today=date(2026, 12, 10))
    assert len([i for i in scan_actions(v) if i.text == "Weekly report"]) == 2


def test_long_overdue_repeat_comes_back_once(env):
    seed(env, "- [ ] Daily check 📅 2026-11-01 🔁 every day ^a-aaaa\n")
    set_action_done(Vault(env.vault), "aaaa", today=date(2026, 12, 10))
    nxt = [i for i in scan_actions(Vault(env.vault)) if not i.done]
    assert [i.due for i in nxt] == [date(2026, 12, 10)]


def test_set_fields_keeps_the_rest_of_the_line(env):
    seed(env, "  - [ ] Task 👤 [[Ana|A]] 📅 2026-12-10 #initiative/x ^a-aaaa\n")
    v = Vault(env.vault)
    set_action_fields(v, "aaaa", priority="medium", snooze=date(2026, 12, 12))
    assert page(env) == (
        "  - [ ] Task 👤 [[Ana|A]] 📅 2026-12-10 🔼 ⏳ 2026-12-12 #initiative/x ^a-aaaa\n"
    )
    set_action_fields(v, "aaaa", snooze=None, recur="every month")
    assert page(env) == (
        "  - [ ] Task 👤 [[Ana|A]] 📅 2026-12-10 🔼 🔁 every month #initiative/x ^a-aaaa\n"
    )
    with pytest.raises(ValueError, match="repeat rule"):
        set_action_fields(v, "aaaa", recur="every blue moon")
    with pytest.raises(ValueError, match="priority"):
        set_action_fields(v, "aaaa", priority="urgent")
    with pytest.raises(KeyError):
        set_action_fields(v, "zzzz", priority="low")


def test_api(env):
    later = (TODAY + timedelta(days=3)).isoformat()
    seed(env, f"- [ ] Task 👤 [[Ana]] 📅 {TODAY.isoformat()} ^a-aaaa\n")
    with TestClient(create_app(env.home, TOKEN)) as c:
        c.headers.update(AUTH)
        r = c.patch("/api/actions/aaaa", json={"priority": "high", "snooze": later})
        assert r.status_code == 200, r.text
        item = c.get("/api/actions").json()["items"][0]
        assert (item["priority"], item["snooze"], item["snoozed"]) == (
            "high",
            later,
            True,
        )
        assert c.get("/api/today").json()["due"] == []  # snoozed: not on Today
        r = c.patch("/api/actions/aaaa", json={"snooze": None, "recur": "Every  Week"})
        assert r.status_code == 200, r.text
        item = c.get("/api/actions").json()["items"][0]
        assert (item["snooze"], item["recur"]) == (None, "every week")
        assert [d["id"] for d in c.get("/api/today").json()["due"]] == ["aaaa"]
        assert c.patch("/api/actions/aaaa", json={}).status_code == 422
        assert (
            c.patch("/api/actions/aaaa", json={"recur": "every blue moon"}).status_code
            == 422
        )
        assert (
            c.patch("/api/actions/aaaa", json={"priority": "urgent"}).status_code == 422
        )
        assert c.patch("/api/actions/aaaa", json={"colour": "red"}).status_code == 422
        assert c.patch("/api/actions/zzzz", json={"priority": "low"}).status_code == 404
        # ticking it adds the next one
        assert c.post("/api/actions/aaaa", json={"done": True}).status_code == 200
        items = c.get("/api/actions").json()["items"]
        assert len([i for i in items if not i["done"]]) == 1


def test_cli(env):
    from fathom.cli.app import app, parse_snooze

    seed(env, "- [ ] Task 📅 2026-12-10 ^a-aaaa\n")
    r = CliRunner().invoke(app, ["actions", "priority", "aaaa", "high"])
    assert r.exit_code == 0, r.output
    r = CliRunner().invoke(app, ["actions", "repeat", "aaaa", "2", "weeks"])
    assert r.exit_code == 0, r.output
    r = CliRunner().invoke(app, ["actions", "snooze", "^a-aaaa", "2026-12-12"])
    assert r.exit_code == 0, r.output
    assert (
        page(env)
        == "- [ ] Task 📅 2026-12-10 ⏫ 🔁 every 2 weeks ⏳ 2026-12-12 ^a-aaaa\n"
    )
    r = CliRunner().invoke(app, ["actions", "snooze", "aaaa", "someday"])
    assert r.exit_code != 0
    thu = date(2026, 12, 10)
    assert parse_snooze("tomorrow", thu) == date(2026, 12, 11)
    assert parse_snooze("next-week", thu) == date(2026, 12, 14)
    assert parse_snooze("monday", thu) == date(2026, 12, 14)
    assert parse_snooze("thursday", thu) == date(2026, 12, 17)
    assert parse_snooze("3d", thu) == date(2026, 12, 13)
    assert parse_snooze("2w", thu) == date(2026, 12, 24)
    assert parse_snooze("none", thu) is None


@pytest.mark.parametrize(
    "typed,text,priority,recur,due",
    [
        (
            "Send report ! every friday",
            "Send report",
            "high",
            "every friday",
            date(2026, 12, 11),
        ),
        (
            "Water plants every 2 weeks !low",
            "Water plants",
            "low",
            "every 2 weeks",
            date(2026, 12, 10),
        ),
        (
            "Standup notes every weekday",
            "Standup notes",
            None,
            "every weekday",
            date(2026, 12, 10),
        ),
        (
            "Pay rent every month by 2026-12-28",
            "Pay rent",
            None,
            "every month",
            date(2026, 12, 28),
        ),
        ("Wow! great", "Wow! great", None, None, None),
        ("Review [[every week]] page", "Review [[every week]] page", None, None, None),
    ],
)
def test_quick_capture_words(env, typed, text, priority, recur, due):
    cap = parse_capture(typed, Vault(env.vault), date(2026, 12, 10))  # a Thursday
    assert (cap.text, cap.priority, cap.recur, cap.due) == (text, priority, recur, due)


def test_quick_capture_writes_the_signs(env):
    from fathom.core.quick_capture import add_capture

    cap = add_capture(
        Vault(env.vault), "Status mail !! every monday", now=datetime(2026, 12, 10, 9)
    )
    assert cap.line == f"- [ ] Status mail 📅 2026-12-14 ⏫ 🔁 every monday ^a-{cap.id}"
    it = parse_line(cap.line)
    assert (it.priority, it.recur) == ("high", "every monday")
