from datetime import date

from fastapi import APIRouter, HTTPException, status

from app.api.deps import SessionDep
from app.schemas.journal import JournalRead, JournalWrite
from app.services import journal

router = APIRouter(prefix="/journal", tags=["journal"])


@router.get("/{day}", response_model=JournalRead | None)
def get_day(day: date, session: SessionDep):
    """The entry of a day, null without one."""
    return journal.get(session, day)


@router.put("/{day}", response_model=JournalRead | None)
def save_day(day: date, data: JournalWrite, session: SessionDep):
    """Fields left out keep their value, null clears mood or energy. A day left without mood,
    energy and text has no entry, the answer is then null."""
    fields = {name: getattr(data, name) for name in data.model_fields_set}
    try:
        entry = journal.save(session, day, **fields)
    except journal.JournalError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    session.commit()
    return entry
