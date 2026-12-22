import calendar
from datetime import date, datetime, timedelta

from dateutil.rrule import rrulestr


def validate_rrule(rule: str) -> str:
    """Raise ValueError if rule is not a valid RRULE body (without the "RRULE:" prefix)."""
    rule = rule.strip().removeprefix("RRULE:")
    rrulestr(f"RRULE:{rule}", dtstart=datetime(2000, 1, 1))
    return rule


def is_month_end(day: date) -> bool:
    return day.day == calendar.monthrange(day.year, day.month)[1]


def next_occurrence(
    rule: str, anchor: date, today: date, month_day: int | None = None
) -> date | None:
    """Next date of the series after anchor, but never in the past.

    anchor is the date of the instance that was just completed. If the task was finished late,
    the next instance is the first occurrence from today on, so it is not overdue right away.

    A plain monthly rule on the 29th to 31st takes the last day of a shorter month; RRULE itself
    skips that month. month_day is the day the series is meant for when the anchor was such a
    shortened one (28 February of a series on the 31st).
    """
    month_day = month_day or anchor.day
    if month_day > 28 and "FREQ=MONTHLY" in rule and "BY" not in rule:
        days = ",".join(str(d) for d in range(28, month_day + 1))
        rule = f"{rule};BYMONTHDAY={days};BYSETPOS=-1"
    series = rrulestr(f"RRULE:{rule}", dtstart=datetime.combine(anchor, datetime.min.time()))
    nxt = series.after(datetime.combine(anchor, datetime.min.time()))
    if nxt is not None and nxt.date() < today:
        nxt = series.after(datetime.combine(today - timedelta(days=1), datetime.min.time()))
    return nxt.date() if nxt else None
