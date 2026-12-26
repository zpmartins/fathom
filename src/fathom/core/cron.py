"""Standard cron strings as APScheduler triggers.

APScheduler 3's ``CronTrigger.from_crontab`` is not standard cron:

- its weekday numbers start at Monday (0 = mon ... 6 = sun), where cron's
  start at Sunday (0 or 7 = sun, 1 = mon ... 6 = sat), so ``1-5`` would run
  Tuesday to Saturday and ``7`` is rejected;
- when both day-of-month and day-of-week are restricted it requires both to
  match, where cron runs when either matches (``0 9 1 * 1``: the 1st of the
  month *and* every Monday).

``cron_trigger`` reads the five fields the cron way and builds the trigger.
"""

from __future__ import annotations

from datetime import tzinfo

from apscheduler.triggers.base import BaseTrigger
from apscheduler.triggers.combining import OrTrigger
from apscheduler.triggers.cron import CronTrigger

# Cron weekday numbers (0 = Sunday) to the names APScheduler reads unambiguously.
_DAY_NAMES = ("sun", "mon", "tue", "wed", "thu", "fri", "sat")
_DAY_NUMBERS = {name: i for i, name in enumerate(_DAY_NAMES)}


def _weekday(token: str) -> int:
    """A cron weekday (0-7 or a name) as 0 = Sunday ... 7 = Sunday again."""
    name = token.strip().lower()
    if name in _DAY_NUMBERS:
        return _DAY_NUMBERS[name]
    if not name.isdigit() or not 0 <= int(name) <= 7:
        raise ValueError(f"invalid day of week {token!r} (0-7 or sun-sat)")
    return int(name)


def cron_days(field: str) -> str:
    """A cron day-of-week field as APScheduler weekday names (``1-5`` ->
    ``mon,tue,wed,thu,fri``); ``*`` stays ``*``."""
    if field == "*":
        return "*"
    days: set[int] = set()
    for part in field.split(","):
        base, sep, step_text = part.partition("/")
        step = 1
        if sep:
            if not step_text.isdigit() or int(step_text) < 1:
                raise ValueError(f"invalid step in day of week {part!r}")
            step = int(step_text)
        if base == "*":
            first, last = 0, 6
        elif "-" in base:
            lo, hi = base.split("-", 1)
            first, last = _weekday(lo), _weekday(hi)
            if first > last:
                raise ValueError(f"invalid day of week range {base!r}")
        else:
            first = _weekday(base)
            last = 7 if sep else first  # "1/2": from Monday, every other day
        days.update(d % 7 for d in range(first, last + 1, step))
    return ",".join(_DAY_NAMES[d] for d in sorted(days))


def cron_trigger(expr: str, timezone: tzinfo | str | None = None) -> BaseTrigger:
    """The trigger for a standard five-field cron string (raises ValueError)."""
    fields = expr.split()
    if len(fields) != 5:
        raise ValueError(f"wrong number of fields; got {len(fields)}, expected 5")
    minute, hour, day, month, weekday = fields
    days = cron_days(weekday)

    def trigger(day: str, day_of_week: str) -> CronTrigger:
        return CronTrigger(
            minute=minute,
            hour=hour,
            day=day,
            month=month,
            day_of_week=day_of_week,
            timezone=timezone,
        )

    if not day.startswith("*") and not weekday.startswith("*"):
        # Both restricted: cron runs on either match.
        return OrTrigger([trigger(day, "*"), trigger("*", days)])
    return trigger(day, days)
