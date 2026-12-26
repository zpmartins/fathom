"""Routine schedules read as standard cron (0 and 7 = Sunday; dom OR dow)."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from fathom.core.config import RoutineCfg
from fathom.core.cron import cron_days, cron_trigger

UTC = ZoneInfo("UTC")
# Sunday 2026-12-06 00:00 UTC; the next 14 days cover every weekday twice.
START = datetime(2026, 12, 6, tzinfo=UTC)


def fire_days(expr: str, n: int = 10) -> list[str]:
    trigger = cron_trigger(expr, timezone=UTC)
    out, prev, now = [], None, START
    for _ in range(n):
        nxt = trigger.get_next_fire_time(prev, now)
        out.append(nxt.strftime("%a %d"))
        prev, now = nxt, nxt + timedelta(seconds=1)
    return out


def test_weekdays_are_monday_to_friday():
    days = fire_days("0 7 * * 1-5", 5)
    assert days == ["Mon 07", "Tue 08", "Wed 09", "Thu 10", "Fri 11"]


@pytest.mark.parametrize("field", ["0", "7", "sun", "SUN"])
def test_sunday_is_0_or_7(field):
    assert fire_days(f"0 7 * * {field}", 2) == ["Sun 06", "Sun 13"]


@pytest.mark.parametrize(
    ("field", "names"),
    [
        ("*", "*"),
        ("1-5", "mon,tue,wed,thu,fri"),
        ("mon-fri", "mon,tue,wed,thu,fri"),
        ("0,6", "sun,sat"),
        ("5-7", "sun,fri,sat"),
        ("0-3", "sun,mon,tue,wed"),
        ("*/2", "sun,tue,thu,sat"),
        ("1-5/2", "mon,wed,fri"),
        ("6", "sat"),
    ],
)
def test_cron_days(field, names):
    assert cron_days(field) == names


@pytest.mark.parametrize("field", ["8", "-1", "5-1", "fri-mon", "1/0", "x", ""])
def test_bad_weekdays_rejected(field):
    with pytest.raises(ValueError):
        cron_days(field)


def test_day_of_month_or_day_of_week():
    # cron: the 10th of the month *or* any Monday
    assert fire_days("0 9 10 * 1", 3) == ["Mon 07", "Thu 10", "Mon 14"]
    # a "*" field keeps AND (every Monday in any month)
    assert fire_days("0 9 */1 * 1", 2) == ["Mon 07", "Mon 14"]


def test_wrong_field_count_rejected():
    with pytest.raises(ValueError, match="expected 5"):
        cron_trigger("0 7 * *")


def test_config_accepts_7_and_rejects_8():
    assert RoutineCfg(schedule="0 7 * * 7").schedule == "0 7 * * 7"
    with pytest.raises(ValueError, match="invalid cron expression"):
        RoutineCfg(schedule="0 7 * * 8")
