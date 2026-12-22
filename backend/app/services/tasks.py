"""Task logic shared by the REST API and (later) the MCP server."""

import re
from collections.abc import Sequence
from datetime import date, datetime, time, timedelta
from typing import Any

from pydantic import ValidationError
from sqlalchemy import Select, and_, case, func, or_, select
from sqlalchemy.orm import Session

from app.models.tasks import Area, Task, TaskEvent, TaskPriority, TaskSource, TaskStatus
from app.schemas.tasks import MAX_NOTES, QuickAddPreview, TaskCreate, TaskUpdate, TodayOverview
from app.services.calendar import events_between
from app.services.clock import local_today, local_tz, utc_now
from app.services.quick_add import parse_quick_add
from app.services.recurrence import is_month_end, next_occurrence

ACTIVE = (TaskStatus.open, TaskStatus.in_progress)
PRIORITY_RANK = {
    TaskPriority.urgent: 0,
    TaskPriority.high: 1,
    TaskPriority.normal: 2,
    TaskPriority.low: 3,
}


class TaskError(ValueError):
    pass


def _jsonable(value: Any) -> Any:
    if isinstance(value, date | time | datetime):
        return value.isoformat()
    if isinstance(value, list):
        return [_jsonable(v) for v in value]
    return value.value if hasattr(value, "value") else value


def _event(session: Session, task: Task, type_: str, actor: str, payload: dict | None = None):
    session.add(TaskEvent(task=task, type=type_, actor=actor, payload=payload or {}))


def _sorted(tasks: Sequence[Task]) -> list[Task]:
    far = date.max
    return sorted(
        tasks,
        key=lambda t: (
            t.due_date or t.scheduled_date or far,
            t.due_time or time.max,
            PRIORITY_RANK[t.priority],
            t.sort_order,
            t.id,
        ),
    )


# --- Areas ---------------------------------------------------------------------------------


def list_areas(session: Session, include_archived: bool = False) -> list[Area]:
    stmt = select(Area).order_by(Area.sort_order, Area.name)
    if not include_archived:
        stmt = stmt.where(Area.archived.is_(False))
    return list(session.scalars(stmt))


def find_area(session: Session, slug: str) -> Area | None:
    """The area with exactly this slug, archived or not."""
    return session.scalar(select(Area).where(Area.slug == slug))


def area_lookup(session: Session) -> dict[str, str]:
    """Lowercase slug and name -> slug, for the quick-add parser."""
    lookup: dict[str, str] = {}
    for area in list_areas(session):
        lookup[area.slug.lower()] = area.slug
        lookup[area.name.lower().replace(" ", "-")] = area.slug
    return lookup


def contains(text: str) -> str:
    """A LIKE pattern for "contains this text"; % and _ in it are meant literally. Use it with
    escape="\\"."""
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


# --- Queries -------------------------------------------------------------------------------


def list_tasks(
    session: Session,
    *,
    status: Sequence[TaskStatus] | None = None,
    area_id: int | None = None,
    query: str | None = None,
    due_before: date | None = None,
    limit: int = 500,
) -> list[Task]:
    stmt: Select = select(Task)
    stmt = stmt.where(Task.status.in_(status or ACTIVE))
    if area_id is not None:
        stmt = stmt.where(Task.area_id == area_id)
    if query:
        like = contains(query)
        tags = " " + func.array_to_string(Task.tags, " ")
        if query.startswith("#"):  # only tasks with a tag that starts like this
            stmt = stmt.where(tags.ilike(contains(" " + query[1:]), escape="\\"))
        else:
            stmt = stmt.where(
                or_(
                    Task.title.ilike(like, escape="\\"),
                    Task.notes.ilike(like, escape="\\"),
                    tags.ilike(like, escape="\\"),
                )
            )
    if due_before is not None:
        stmt = stmt.where(Task.due_date <= due_before)
    # Open tasks first, so many done ones never push them past the limit (board view).
    active_first = case((Task.status.in_(ACTIVE), 0), else_=1)
    stmt = stmt.order_by(active_first, Task.updated_at.desc()).limit(limit)
    return _sorted(session.scalars(stmt).unique().all())


def today_overview(session: Session, today: date | None = None) -> TodayOverview:
    today = today or local_today()
    active = Task.status.in_(ACTIVE)

    overdue = session.scalars(select(Task).where(active, Task.due_date < today)).unique().all()
    due_today = session.scalars(select(Task).where(active, Task.due_date == today)).unique().all()
    scheduled = (
        session.scalars(
            select(Task).where(
                active,
                Task.scheduled_date <= today,
                or_(Task.due_date.is_(None), Task.due_date > today),
            )
        )
        .unique()
        .all()
    )
    upcoming = (
        session.scalars(
            select(Task).where(
                active,
                Task.due_date > today,
                Task.due_date <= today + timedelta(days=7),
                or_(Task.scheduled_date.is_(None), Task.scheduled_date > today),
            )
        )
        .unique()
        .all()
    )
    start = datetime.combine(today, time.min, tzinfo=local_tz())
    done_today = (
        session.scalars(
            select(Task).where(
                Task.status == TaskStatus.done,
                and_(Task.completed_at >= start, Task.completed_at < start + timedelta(days=1)),
            )
        )
        .unique()
        .all()
    )
    return TodayOverview.model_validate(
        {
            "today": today,
            "overdue": _sorted(overdue),
            "due_today": _sorted(due_today),
            "scheduled": _sorted(scheduled),
            "upcoming": _sorted(upcoming),
            "done_today": sorted(done_today, key=lambda t: t.completed_at or start),
            "events": events_between(session, today, today + timedelta(days=1)),
        },
        from_attributes=True,
    )


def completed_since(session: Session, since: date, area_id: int | None = None) -> list[Task]:
    """Tasks completed on or after the local day `since`, the last one first."""
    start = datetime.combine(since, time.min, tzinfo=local_tz())
    stmt = select(Task).where(Task.status == TaskStatus.done, Task.completed_at >= start)
    if area_id is not None:
        stmt = stmt.where(Task.area_id == area_id)
    return list(session.scalars(stmt.order_by(Task.completed_at.desc(), Task.id.desc())).unique())


def get_task(session: Session, task_id: int) -> Task | None:
    return session.get(Task, task_id)


# --- Mutations -----------------------------------------------------------------------------


def _check_area(session: Session, area_id: int | None) -> None:
    if area_id is not None and session.get(Area, area_id) is None:
        raise TaskError(f"area {area_id} does not exist")


def create_task(
    session: Session, data: TaskCreate, actor: str = "web", extra: dict | None = None
) -> Task:
    _check_area(session, data.area_id)
    task = Task(**data.model_dump())
    if task.status == TaskStatus.done:
        task.completed_at = utc_now()
    session.add(task)
    session.flush()
    _event(session, task, "created", actor, {"source": task.source.value, **(extra or {})})
    return task


def update_task(session: Session, task: Task, data: TaskUpdate, actor: str = "web") -> Task:
    changes = data.model_dump(exclude_unset=True)
    if "area_id" in changes:
        _check_area(session, changes["area_id"])
    if changes.get("title") is None:
        changes.pop("title", None)

    new_status = changes.pop("status", None)
    diff = {}
    for field, value in changes.items():
        old = getattr(task, field)
        if old != value:
            diff[field] = {"from": _jsonable(old), "to": _jsonable(value)}
            setattr(task, field, value)
    if diff:
        _event(session, task, "updated", actor, diff)

    if new_status is not None and new_status != task.status:
        set_status(session, task, new_status, actor)
    session.flush()
    return task


def append_note(
    session: Session, task: Task, text: str, actor: str = "web", today: date | None = None
) -> Task:
    """Add a dated paragraph at the end of the notes, e.g. where the work stands. Nothing
    already in them changes."""
    text = text.replace("\r\n", "\n").strip()
    if not text:
        raise TaskError("nothing to add")
    entry = f"{(today or local_today()).isoformat()}: {text}"
    notes = f"{task.notes.rstrip()}\n\n{entry}" if (task.notes or "").strip() else entry
    if len(notes) > MAX_NOTES:
        raise TaskError(f"the notes would be longer than {MAX_NOTES} characters")
    return update_task(session, task, TaskUpdate(notes=notes), actor)


# Their deadline belongs to the feed: a sync would set it back.
FEED_SOURCES = (TaskSource.ilias, TaskSource.feed)


def move_to(session: Session, task: Task, day: date, actor: str = "web") -> Task:
    """Put a task on another day with one tap ("today", "tomorrow", "next week"). The planned
    day moves there. A deadline that would lie before that day moves along, so the task is not
    overdue on the day it was moved to; a task that only has a deadline keeps only a deadline.
    Deadlines from a feed stay where they are."""
    changes: dict[str, Any] = {}
    moves_deadline = (
        task.due_date is not None and task.due_date < day and task.source not in FEED_SOURCES
    )
    if moves_deadline:
        changes["due_date"] = day
    if not moves_deadline or task.scheduled_date is not None:
        changes["scheduled_date"] = day
    return update_task(session, task, TaskUpdate(**changes), actor)


def sync_fields(session: Session, task: Task, fields: dict[str, Any], actor: str) -> bool:
    """Set fields owned by an external source (e.g. an ILIAS deadline). Records the changes as
    one "synced" event. Returns whether anything changed."""
    diff = {}
    for field, value in fields.items():
        old = getattr(task, field)
        if old != value:
            diff[field] = {"from": _jsonable(old), "to": _jsonable(value)}
            setattr(task, field, value)
    if diff:
        _event(session, task, "synced", actor, diff)
    return bool(diff)


def set_status(
    session: Session,
    task: Task,
    status: TaskStatus,
    actor: str = "web",
    extra: dict | None = None,
) -> Task:
    previous = task.status
    if previous == status:
        return task
    task.status = status
    if status == TaskStatus.done:
        task.completed_at = utc_now()
        _event(session, task, "completed", actor, extra)
        _spawn_next(session, task, actor)
    else:
        task.completed_at = None
        if previous == TaskStatus.done and status in ACTIVE:
            _drop_untouched_next(session, task)
        type_ = {TaskStatus.cancelled: "cancelled"}.get(status, "reopened")
        if previous in ACTIVE and status in ACTIVE:
            type_ = "status_changed"
        payload = {"from": previous.value, "to": status.value, **(extra or {})}
        _event(session, task, type_, actor, payload)
    session.flush()
    return task


# A paragraph append_note wrote, a checklist line, and the mark of a ticked one.
DATED = re.compile(r"\d{4}-\d{2}-\d{2}: ")
ITEM = re.compile(r"[ \t]*[-*] \[[ xX]\]")
TICKED = re.compile(r"^([ \t]*[-*] \[)[xX]\]", re.MULTILINE)


def _notes_for_next(notes: str | None) -> str | None:
    """The notes of a repeating task for its next instance: the checklist unticked, and without
    the dated entries, which stay with the instance they are about."""
    kept = []
    for paragraph in (notes or "").split("\n\n"):
        if DATED.match(paragraph):
            paragraph = "\n".join(line for line in paragraph.split("\n") if ITEM.match(line))
            if not paragraph:
                continue
        kept.append(paragraph)
    return TICKED.sub(r"\1 ]", "\n\n".join(kept)) or None


def _drop_untouched_next(session: Session, task: Task) -> None:
    """The completion is taken back, so its follow-up goes too, unless somebody already worked
    with it (any event besides its creation). Completing the task again creates it anew."""
    follow_ups = session.scalars(select(Task).where(Task.recurrence_parent_id == task.id)).unique()
    for follow_up in follow_ups:
        if all(event.type == "created" for event in follow_up.events):
            session.delete(follow_up)


def _anchor(task: Task) -> date | None:
    return task.scheduled_date or task.due_date


def _month_day(session: Session, task: Task) -> int | None:
    """The day of the month a series is meant for. The end of a short month may stand for a later
    day, which the instances before it still know."""
    day = 0
    current: Task | None = task
    while current is not None and (anchor := _anchor(current)):
        day = max(day, anchor.day)
        if day == 31 or not is_month_end(anchor) or current.recurrence_parent_id is None:
            break
        current = session.get(Task, current.recurrence_parent_id)
    return day or None


def _spawn_next(session: Session, task: Task, actor: str) -> Task | None:
    """Create the next instance of a recurring task. Returns None if not recurring."""
    if not task.recurrence:
        return None
    # Only one follow-up per instance, even if the task is reopened and completed again.
    exists = session.scalar(
        select(func.count()).select_from(Task).where(Task.recurrence_parent_id == task.id)
    )
    if exists:
        return None

    today = local_today()
    anchor = _anchor(task) or today
    nxt = next_occurrence(task.recurrence, anchor, today, _month_day(session, task))
    if nxt is None:
        return None
    shift = nxt - anchor

    follow_up = Task(
        title=task.title,
        notes=_notes_for_next(task.notes),
        area_id=task.area_id,
        tags=list(task.tags),
        priority=task.priority,
        status=TaskStatus.open,
        due_date=task.due_date + shift if task.due_date else None,
        due_time=task.due_time,
        scheduled_date=task.scheduled_date + shift if task.scheduled_date else None,
        recurrence=task.recurrence,
        recurrence_parent_id=task.id,
        source=task.source,
    )
    if follow_up.due_date is None and follow_up.scheduled_date is None:
        follow_up.scheduled_date = nxt
    session.add(follow_up)
    session.flush()
    _event(session, follow_up, "created", actor, {"recurrence_of": task.id})
    return follow_up


# --- Quick add -----------------------------------------------------------------------------


def preview_quick_add(session: Session, text: str, today: date | None = None) -> QuickAddPreview:
    parsed = parse_quick_add(text, today or local_today(), area_lookup(session))
    area = find_area(session, parsed.area_slug) if parsed.area_slug else None
    return QuickAddPreview.model_validate({**parsed.__dict__, "area": area}, from_attributes=True)


def quick_add(
    session: Session,
    text: str,
    actor: str = "web",
    today: date | None = None,
    source: TaskSource = TaskSource.manual,
) -> Task:
    preview = preview_quick_add(session, text, today)
    if not preview.title:
        raise TaskError("title is empty after parsing")
    try:
        data = TaskCreate(
            title=preview.title,
            area_id=preview.area.id if preview.area else None,
            tags=preview.tags,
            priority=preview.priority or TaskPriority.normal,
            due_date=preview.due_date,
            due_time=preview.due_time,
            scheduled_date=preview.scheduled_date,
            recurrence=preview.recurrence,
            source=source,
        )
    except ValidationError as exc:
        # The text is the user's own input (e.g. a #tag that is too long): a 422, not a crash.
        raise TaskError(exc.errors(include_url=False)[0]["msg"]) from exc
    return create_task(session, data, actor, extra={"quick_add": text})
