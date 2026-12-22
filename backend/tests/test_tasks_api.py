from datetime import date, timedelta

from sqlalchemy import select, update

from app.models.tasks import Task, TaskStatus
from app.schemas.tasks import TaskCreate
from app.services import tasks
from app.services.clock import local_today, utc_now


def today() -> date:
    return local_today()


def create(client, **fields):
    response = client.post("/api/tasks", json={"title": "Task", **fields})
    assert response.status_code == 201, response.text
    return response.json()


def area_id(client, slug: str) -> int:
    return next(a["id"] for a in client.get("/api/areas").json() if a["slug"] == slug)


def test_seeded_areas(client):
    slugs = [a["slug"] for a in client.get("/api/areas").json()]
    assert slugs == ["study", "work", "sport", "projects", "personal"]


def test_create_area(client):
    data = {"slug": "family", "name": "Family", "color": "teal", "sort_order": 60}
    response = client.post("/api/areas", json=data)
    assert response.status_code == 201
    assert (response.json()["name"], response.json()["archived"]) == ("Family", False)
    assert "family" in [a["slug"] for a in client.get("/api/areas").json()]

    assert client.post("/api/areas", json=data).status_code == 409
    bad_slug = client.post("/api/areas", json={"slug": "Not Valid", "name": "X"})
    assert bad_slug.status_code == 422


def test_rename_and_archive_area(client):
    study = area_id(client, "study")
    response = client.patch(f"/api/areas/{study}", json={"name": "School"})
    assert (response.json()["slug"], response.json()["name"]) == ("study", "School")

    assert client.patch(f"/api/areas/{study}", json={"archived": True}).json()["archived"] is True
    assert "study" not in [a["slug"] for a in client.get("/api/areas").json()]
    everything = client.get("/api/areas?include_archived=true").json()
    assert "study" in [a["slug"] for a in everything]


def test_update_unknown_area(client):
    assert client.patch("/api/areas/999999", json={"name": "X"}).status_code == 404


def test_quick_add_creates_task_with_parsed_fields(client):
    response = client.post(
        "/api/tasks/quick", json={"text": "morgen 14 Uhr Blatt 3 abgeben #study !hoch"}
    )
    assert response.status_code == 201
    task = response.json()
    assert task["title"] == "Blatt 3 abgeben"
    assert task["area"]["slug"] == "study"
    assert task["priority"] == "high"
    assert task["due_date"] == (today() + timedelta(days=1)).isoformat()
    assert task["due_time"] == "14:00:00"

    events = client.get(f"/api/tasks/{task['id']}/events").json()
    assert events[0]["type"] == "created"
    assert events[0]["payload"]["quick_add"].startswith("morgen 14 Uhr")


def test_quick_add_preview_does_not_create(client):
    preview = client.post("/api/tasks/quick/preview", json={"text": "Paper lesen #work"}).json()
    assert preview["title"] == "Paper lesen"
    assert preview["area"]["slug"] == "work"
    assert client.get("/api/tasks").json() == []


def test_quick_add_rejects_empty_title(client):
    response = client.post("/api/tasks/quick", json={"text": "morgen #study"})
    assert response.status_code == 422


def test_today_overview_buckets(client):
    t = today()
    overdue = create(client, title="overdue", due_date=(t - timedelta(days=1)).isoformat())
    due = create(client, title="due today", due_date=t.isoformat())
    planned = create(client, title="planned", scheduled_date=t.isoformat())
    carried = create(
        client, title="carried over", scheduled_date=(t - timedelta(days=2)).isoformat()
    )
    upcoming = create(client, title="upcoming", due_date=(t + timedelta(days=3)).isoformat())
    create(client, title="far away", due_date=(t + timedelta(days=30)).isoformat())
    done = create(client, title="done")
    client.post(f"/api/tasks/{done['id']}/complete")

    overview = client.get("/api/today").json()

    def ids(key):
        return [task["id"] for task in overview[key]]

    assert ids("overdue") == [overdue["id"]]
    assert ids("due_today") == [due["id"]]
    assert set(ids("scheduled")) == {planned["id"], carried["id"]}
    assert ids("upcoming") == [upcoming["id"]]
    assert ids("done_today") == [done["id"]]


def test_completing_recurring_task_creates_next_instance_once(client):
    t = today()
    task = create(client, title="Müll", scheduled_date=t.isoformat(), recurrence="FREQ=DAILY")

    client.post(f"/api/tasks/{task['id']}/complete")
    open_tasks = client.get("/api/tasks").json()
    assert len(open_tasks) == 1
    follow_up = open_tasks[0]
    assert follow_up["title"] == "Müll"
    assert follow_up["scheduled_date"] == (t + timedelta(days=1)).isoformat()

    # Reopen and complete again: no second follow-up.
    client.post(f"/api/tasks/{task['id']}/reopen")
    client.post(f"/api/tasks/{task['id']}/complete")
    assert len(client.get("/api/tasks").json()) == 1


def test_the_next_instance_starts_with_a_fresh_checklist(client):
    notes = (
        "- [x] Bad\n  * [X] Küche\n- [ ] Flur\n\nMittel im Schrank\n\n"
        "2026-12-01: Bad dauert\n- [x] Keller"
    )
    task = create(client, notes=notes, due_date=today().isoformat(), recurrence="FREQ=WEEKLY")
    client.post(f"/api/tasks/{task['id']}/complete")
    [follow_up] = client.get("/api/tasks").json()
    assert follow_up["notes"] == (
        "- [ ] Bad\n  * [ ] Küche\n- [ ] Flur\n\nMittel im Schrank\n\n- [ ] Keller"
    )
    assert client.get(f"/api/tasks/{task['id']}").json()["notes"] == notes


def test_reopening_takes_back_an_untouched_follow_up(client):
    task = create(client, due_date=today().isoformat(), recurrence="FREQ=DAILY")
    client.post(f"/api/tasks/{task['id']}/complete")
    client.post(f"/api/tasks/{task['id']}/reopen")
    assert [t["id"] for t in client.get("/api/tasks").json()] == [task["id"]]

    # One that was edited meanwhile stays, and completing again adds no second one.
    client.post(f"/api/tasks/{task['id']}/complete")
    [follow_up] = client.get("/api/tasks").json()
    client.patch(f"/api/tasks/{follow_up['id']}", json={"notes": "schon angefangen"})
    client.post(f"/api/tasks/{task['id']}/reopen")
    assert len(client.get("/api/tasks").json()) == 2
    client.post(f"/api/tasks/{task['id']}/complete")
    assert [t["id"] for t in client.get("/api/tasks").json()] == [follow_up["id"]]


def test_a_monthly_task_on_the_31st_comes_back_to_it(session, monkeypatch):
    monkeypatch.setattr(tasks, "local_today", lambda: date(2026, 1, 1))
    task = tasks.create_task(
        session, TaskCreate(title="Miete", due_date=date(2026, 1, 31), recurrence="FREQ=MONTHLY")
    )
    days = []
    for _ in range(4):
        tasks.set_status(session, task, TaskStatus.done)
        task = session.scalar(select(Task).where(Task.recurrence_parent_id == task.id))
        days.append(task.due_date)
    assert days == [date(2026, 2, 28), date(2026, 3, 31), date(2026, 4, 30), date(2026, 5, 31)]


def test_recurrence_keeps_offset_between_scheduled_and_due(client):
    t = today()
    task = create(
        client,
        scheduled_date=t.isoformat(),
        due_date=(t + timedelta(days=2)).isoformat(),
        recurrence="FREQ=WEEKLY",
    )
    client.post(f"/api/tasks/{task['id']}/complete")
    follow_up = client.get("/api/tasks").json()[0]
    assert follow_up["scheduled_date"] == (t + timedelta(days=7)).isoformat()
    assert follow_up["due_date"] == (t + timedelta(days=9)).isoformat()


def test_update_records_diff_and_cancel_is_the_undo(client):
    task = create(client, title="Alt")
    response = client.patch(
        f"/api/tasks/{task['id']}",
        json={
            "title": "Neu",
            "area_id": area_id(client, "personal"),
            "tags": ["#Einkauf", "einkauf"],
        },
    )
    assert response.status_code == 200
    assert response.json()["tags"] == ["einkauf"]

    client.patch(f"/api/tasks/{task['id']}", json={"status": "cancelled"})
    assert client.get("/api/tasks").json() == []
    cancelled = client.get("/api/tasks", params={"status": "cancelled"}).json()
    assert [t["id"] for t in cancelled] == [task["id"]]

    types = [e["type"] for e in client.get(f"/api/tasks/{task['id']}/events").json()]
    assert types == ["created", "updated", "cancelled"]
    updated = client.get(f"/api/tasks/{task['id']}/events").json()[1]["payload"]
    assert updated["title"] == {"from": "Alt", "to": "Neu"}


def test_validation_errors(client):
    assert client.post("/api/tasks", json={"title": "x", "area_id": 99999}).status_code == 422
    assert (
        client.post("/api/tasks", json={"title": "x", "recurrence": "FREQ=NIE"}).status_code == 422
    )
    assert client.post("/api/tasks", json={"title": ""}).status_code == 422
    assert client.get("/api/tasks/99999").status_code == 404


def test_filters(client):
    study = area_id(client, "study")
    a = create(client, title="Vorlesung nacharbeiten", area_id=study)
    create(client, title="Einkaufen")
    assert [t["id"] for t in client.get("/api/tasks", params={"area_id": study}).json()] == [
        a["id"]
    ]
    assert [t["id"] for t in client.get("/api/tasks", params={"q": "vorlesung"}).json()] == [
        a["id"]
    ]


def test_the_search_finds_tags(client):
    tagged = create(client, title="Kisten holen", tags=["umzug"])
    named = create(client, title="Umzug planen", tags=["haus"])
    ids = lambda q: {t["id"] for t in client.get("/api/tasks", params={"q": q}).json()}  # noqa: E731
    assert ids("umzug") == {tagged["id"], named["id"]}
    assert ids("#umz") == {tagged["id"]}
    assert ids("#zug") == set()


def test_done_tasks_never_push_open_ones_past_the_limit(session):
    old = tasks.create_task(session, TaskCreate(title="lange offen"))
    session.execute(update(Task).values(updated_at=utc_now() - timedelta(days=365)))
    for i in range(3):
        tasks.create_task(session, TaskCreate(title=f"erledigt {i}", status=TaskStatus.done))
    found = tasks.list_tasks(session, status=[TaskStatus.open, TaskStatus.done], limit=2)
    assert old.id in [t.id for t in found]


def test_no_delete_endpoint(client):
    task = create(client)
    assert client.delete(f"/api/tasks/{task['id']}").status_code == 405


def test_tags_and_notes_have_length_limits(client):
    assert create(client, tags=["a" * 60], notes="n" * 20_000)["tags"] == ["a" * 60]

    too_long_tag = client.post("/api/tasks", json={"title": "Task", "tags": ["a" * 61]})
    assert too_long_tag.status_code == 422
    too_long_notes = client.post("/api/tasks", json={"title": "Task", "notes": "n" * 20_001})
    assert too_long_notes.status_code == 422

    task = create(client)
    patch = client.patch(f"/api/tasks/{task['id']}", json={"tags": ["b" * 61]})
    assert patch.status_code == 422


def test_quick_add_with_a_too_long_tag_is_a_clear_error(client):
    response = client.post("/api/tasks/quick", json={"text": "Paper lesen #" + "x" * 61})
    assert response.status_code == 422
    assert "longer than 60" in response.json()["detail"]


def move(client, task, day: str) -> dict:
    response = client.post(f"/api/tasks/{task['id']}/move", json={"date": day})
    assert response.status_code == 200, response.text
    return response.json()


def test_moving_a_task_with_only_a_deadline_moves_the_deadline(client):
    task = create(client, due_date="2026-03-02", due_time="14:00")
    moved = move(client, task, "2026-03-04")
    assert (moved["due_date"], moved["scheduled_date"]) == ("2026-03-04", None)
    assert moved["due_time"] == "14:00:00"

    events = client.get(f"/api/tasks/{task['id']}/events").json()
    assert events[-1]["type"] == "updated"
    assert events[-1]["payload"] == {"due_date": {"from": "2026-03-02", "to": "2026-03-04"}}


def test_moving_plans_the_day_and_keeps_a_later_deadline(client):
    undated = create(client)
    assert move(client, undated, "2026-03-04")["scheduled_date"] == "2026-03-04"

    task = create(client, due_date="2026-03-10", scheduled_date="2026-03-02")
    moved = move(client, task, "2026-03-04")
    assert (moved["due_date"], moved["scheduled_date"]) == ("2026-03-10", "2026-03-04")

    # Past its deadline, both dates move, so it is not overdue on its new day.
    moved = move(client, task, "2026-03-12")
    assert (moved["due_date"], moved["scheduled_date"]) == ("2026-03-12", "2026-03-12")


def test_moving_a_feed_deadline_only_plans_it(client):
    task = create(client, due_date="2026-03-02", source="ilias", external_id="ilias:1")
    moved = move(client, task, "2026-03-04")
    assert (moved["due_date"], moved["scheduled_date"]) == ("2026-03-02", "2026-03-04")


def test_moving_an_unknown_task_or_without_a_date(client):
    assert client.post("/api/tasks/999999/move", json={"date": "2026-03-04"}).status_code == 404
    task = create(client)
    assert client.post(f"/api/tasks/{task['id']}/move", json={}).status_code == 422
