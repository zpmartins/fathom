"""conftest takes a module's TODAY again as the module starts, so a test run
that crosses midnight does not compare yesterday with today."""

from datetime import date

from conftest import refreshed_today

DAY1, DAY2 = date(2026, 12, 22), date(2026, 12, 23)


def test_a_today_taken_at_import_is_taken_again():
    assert refreshed_today(DAY1, DAY1, DAY2) == DAY2
    assert refreshed_today("2026-12-22", DAY1, DAY2) == "2026-12-23"


def test_a_fixed_date_stays():
    assert refreshed_today(date(2026, 12, 15), DAY1, DAY2) == date(2026, 12, 15)
    assert refreshed_today("2026-12-15", DAY1, DAY2) == "2026-12-15"
    assert refreshed_today(None, DAY1, DAY2) is None
