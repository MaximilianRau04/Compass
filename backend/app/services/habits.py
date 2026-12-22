"""Habits: something to do every day, ticked by hand or by Compass from the day's data.

Rules: steps_goal (steps at least the goal "steps"), protein_goal (logged protein at least the
goal "protein_g"), sleep_need (asleep at least SLEEP_NEED_MINUTES the night before), journal (a
journal entry for the day). A rule without its goal is never met. The streak counts the days in a
row up to today; today only adds once done, so an open today does not break it."""

from dataclasses import dataclass, field
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.habits import Habit, HabitCheck
from app.models.health import DailyMetrics, SleepSession
from app.models.journal import JournalEntry
from app.models.nutrition import Goal
from app.services import health, nutrition
from app.services.clock import local_today

RULES = ("steps_goal", "protein_goal", "sleep_need", "journal")
# Days of history handed out; a streak that fills them is followed further back.
WINDOW = 60


class HabitError(ValueError):
    pass


@dataclass
class HabitStatus:
    habit: Habit
    done_today: bool
    streak: int
    # Oldest first, the last WINDOW days including today.
    days: list[bool] = field(default_factory=list)


GOAL_RULES = {"steps_goal": "steps", "protein_goal": "protein_g"}


def _goals_by_day(session: Session, days: list[date]) -> dict[date, dict[str, float]]:
    """The goals valid on each day, read in one query (like nutrition.goals_on per day)."""
    rows = list(
        session.scalars(
            select(Goal)
            .where(Goal.metric.in_(GOAL_RULES.values()), Goal.valid_from <= max(days))
            .order_by(Goal.valid_from)
        )
    )
    out, current, i = {}, {}, 0
    for day in sorted(days):
        while i < len(rows) and rows[i].valid_from <= day:
            current[rows[i].metric] = float(rows[i].value)
            i += 1
        out[day] = dict(current)
    return out


def _days_met(session: Session, rule: str, since: date, today: date) -> set[date]:
    """The days on which the rule was met. A day without data is not."""
    if rule == "journal":
        # An entry exists only with mood, energy or text (see app.services.journal).
        return set(
            session.scalars(
                select(JournalEntry.local_date).where(
                    JournalEntry.local_date >= since, JournalEntry.local_date <= today
                )
            )
        )
    if rule == "sleep_need":
        nights = session.scalars(
            select(SleepSession).where(
                SleepSession.local_date >= since, SleepSession.local_date <= today
            )
        )
        need = get_settings().sleep_need_minutes
        return {n.local_date for n in health.main_nights(list(nights)) if n.asleep_minutes >= need}
    if rule == "steps_goal":
        values = {
            m.local_date: m.steps
            for m in session.scalars(
                select(DailyMetrics).where(
                    DailyMetrics.local_date >= since,
                    DailyMetrics.local_date <= today,
                    DailyMetrics.steps.is_not(None),
                )
            )
        }
    elif rule == "protein_goal":
        values = {
            d.date: round(d.protein_g)
            for d in nutrition.days(session, since, today)
            if d.protein_g is not None
        }
    else:
        return set()
    if not values:
        return set()
    goals = _goals_by_day(session, list(values))
    metric = GOAL_RULES[rule]
    return {
        day for day, value in values.items() if metric in goals[day] and value >= goals[day][metric]
    }


def _days_ticked(session: Session, habit: Habit, since: date) -> set[date]:
    return set(
        session.scalars(
            select(HabitCheck.local_date).where(
                HabitCheck.habit_id == habit.id, HabitCheck.local_date >= since
            )
        )
    )


def _status(session: Session, habit: Habit, today: date) -> HabitStatus:
    window = WINDOW
    while True:
        since = today - timedelta(days=window - 1)
        if habit.rule:
            met = _days_met(session, habit.rule, since, today)
        else:
            met = _days_ticked(session, habit, since)
        streak = 0
        while today - timedelta(days=streak + 1) in met:
            streak += 1
        if streak < window - 1:
            break
        window *= 4  # the streak fills the window: look further back
    done_today = today in met
    return HabitStatus(
        habit=habit,
        done_today=done_today,
        streak=streak + done_today,
        days=[today - timedelta(days=i) in met for i in reversed(range(WINDOW))],
    )


def active(session: Session) -> list[Habit]:
    return list(
        session.scalars(
            select(Habit).where(Habit.archived.is_(False)).order_by(Habit.sort_order, Habit.id)
        )
    )


def create(session: Session, name: str, rule: str | None = None) -> Habit:
    name = " ".join(name.split())
    if not name:
        raise HabitError("a habit needs a name")
    if rule is not None and rule not in RULES:
        raise HabitError(f"unknown rule {rule!r}, use one of {', '.join(RULES)}")
    habit = Habit(name=name[:120], rule=rule, sort_order=len(active(session)), archived=False)
    session.add(habit)
    session.flush()
    return habit


def archive(session: Session, habit: Habit) -> None:
    habit.archived = True
    session.flush()


def check(session: Session, habit: Habit, day: date, done: bool) -> None:
    """Tick or untick a manual habit; a habit with a rule follows its data."""
    if habit.rule is not None:
        raise HabitError("this habit is ticked from the data")
    if day > local_today():
        raise HabitError("the day lies in the future")
    existing = session.get(HabitCheck, (habit.id, day))
    if done and existing is None:
        session.add(HabitCheck(habit_id=habit.id, local_date=day))
    elif not done and existing is not None:
        session.delete(existing)
    session.flush()


def statuses(session: Session, today: date | None = None) -> list[HabitStatus]:
    today = today or local_today()
    return [_status(session, habit, today) for habit in active(session)]
