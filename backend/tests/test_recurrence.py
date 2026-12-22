from datetime import date

import pytest

from app.services.recurrence import next_occurrence, validate_rrule


def test_weekly_on_time():
    assert next_occurrence("FREQ=WEEKLY;BYDAY=MO", date(2026, 10, 19), date(2026, 10, 19)) == date(
        2026, 10, 26
    )


def test_completed_late_skips_to_today_or_later():
    # Daily task from Monday, completed on Thursday: next instance is Thursday, not Tuesday.
    assert next_occurrence("FREQ=DAILY", date(2026, 10, 12), date(2026, 10, 15)) == date(
        2026, 10, 15
    )


def test_monthly_end_of_month_takes_the_last_day_of_a_short_month():
    jan, feb = date(2026, 1, 31), date(2026, 2, 28)
    assert next_occurrence("FREQ=MONTHLY", jan, jan) == feb
    # The series was meant for the 31st (or the 30th), the 28th was only the end of February.
    assert next_occurrence("FREQ=MONTHLY", feb, feb, 31) == date(2026, 3, 31)
    assert next_occurrence("FREQ=MONTHLY", feb, feb, 30) == date(2026, 3, 30)
    assert next_occurrence("FREQ=MONTHLY", feb, feb) == date(2026, 3, 28)
    assert next_occurrence("FREQ=MONTHLY;INTERVAL=2", jan, jan) == date(2026, 3, 31)
    # Completed months late: the first one from today on.
    assert next_occurrence("FREQ=MONTHLY", jan, date(2026, 4, 2)) == date(2026, 4, 30)
    # A rule that names its days is left alone.
    assert next_occurrence("FREQ=MONTHLY;BYMONTHDAY=31", jan, jan) == date(2026, 3, 31)


def test_validate_rejects_garbage():
    with pytest.raises(ValueError):
        validate_rrule("FREQ=SOMETIMES")
    assert validate_rrule("RRULE:FREQ=DAILY") == "FREQ=DAILY"
