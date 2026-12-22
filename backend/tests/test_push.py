from datetime import time, timedelta
from types import SimpleNamespace

import pytest
from py_vapid import Vapid
from pywebpush import WebPushException
from sqlalchemy import select

from app.config import get_settings
from app.ingestion import calendar
from app.models.finance import BankConnection
from app.models.integrations import IntegrationState
from app.models.push import PushSubscription
from app.models.tasks import Task, TaskStatus
from app.services import notify, push
from app.services.clock import local_today
from tests.test_analysis import sleep
from tests.test_calendar import ics, stamp, vevent
from tests.test_healthconnect import at, ingest

TODAY = local_today()
TOMORROW = TODAY + timedelta(days=1)
ENDPOINT = "https://fcm.googleapis.com/fcm/send/abc123"


@pytest.fixture
def sent(monkeypatch):
    """Push switched on; messages land in the returned list instead of a push service."""
    settings = get_settings()
    monkeypatch.setattr(settings, "vapid_public_key", "public")
    monkeypatch.setattr(settings, "vapid_private_key", "private")
    out = []
    monkeypatch.setattr(push, "_deliver", lambda sub, message: out.append((sub.endpoint, message)))
    return out


def device(session, endpoint=ENDPOINT, topics=None):
    return push.subscribe(session, endpoint, "p256dh-key", "auth-key", topics)


def test_generated_keys_work_for_signing():
    public, private = push.generate_keys()
    assert len(public) == 87 and len(private) == 43  # 65 and 32 bytes, base64url
    headers = Vapid.from_string(private).sign(
        {"sub": "mailto:me@example.com", "aud": "https://fcm.googleapis.com"}
    )
    assert headers["Authorization"].startswith("vapid ")


def test_subscribe_through_the_api(client, sent):
    config = client.get("/api/push/config").json()
    assert config["enabled"] and config["public_key"] == "public"

    data = {"endpoint": ENDPOINT, "keys": {"p256dh": "k", "auth": "a"}}
    r = client.post("/api/push/subscriptions", json=data)
    assert r.status_code == 200
    assert r.json()["topics"] == list(push.TOPICS)

    r = client.post(
        "/api/push/subscriptions/topics", json={"endpoint": ENDPOINT, "topics": ["deadlines"]}
    )
    assert r.json()["topics"] == ["deadlines"]
    bad = {"endpoint": ENDPOINT, "topics": ["spam"]}
    assert client.post("/api/push/subscriptions/topics", json=bad).status_code == 422
    # Subscribing again (new keys) keeps the chosen topics.
    client.post("/api/push/subscriptions", json=data)
    lookup = client.post("/api/push/subscriptions/lookup", json={"endpoint": ENDPOINT})
    assert lookup.json()["topics"] == ["deadlines"]

    assert client.post("/api/push/test", json={"endpoint": ENDPOINT}).json() == {"sent": True}
    assert sent[0][1].tag == "test"

    remove = client.post("/api/push/subscriptions/remove", json={"endpoint": ENDPOINT})
    assert remove.status_code == 204
    lookup = client.post("/api/push/subscriptions/lookup", json={"endpoint": ENDPOINT})
    assert lookup.status_code == 404


def test_subscribe_needs_keys_on_the_server(client):
    assert client.get("/api/push/config").json()["enabled"] is False
    data = {"endpoint": ENDPOINT, "keys": {"p256dh": "k", "auth": "a"}}
    assert client.post("/api/push/subscriptions", json=data).status_code == 409


def test_send_once_per_key_and_only_to_the_topic(session, sent):
    device(session)
    device(session, "https://fcm.googleapis.com/fcm/send/laptop", ["weekly"])
    message = push.Message("Titel", "Text")
    assert push.send(session, "deadlines", "deadline:1", message) == 1
    assert push.send(session, "deadlines", "deadline:1", message) == 0
    assert [endpoint for endpoint, _ in sent] == [ENDPOINT]
    with pytest.raises(push.PushError):
        push.send(session, "spam", "x", message)


def test_gone_devices_are_removed(session, sent, monkeypatch):
    device(session)

    def gone(sub, message):
        raise WebPushException("gone", response=SimpleNamespace(status_code=410))

    monkeypatch.setattr(push, "_deliver", gone)
    assert push.send(session, "deadlines", "deadline:1", push.Message("T", "B")) == 0
    assert session.query(PushSubscription).count() == 0
    # Nothing was delivered, so the key may go out once a device is there.
    assert not push.was_sent(session, "deadline:1")


def test_deadlines_within_24_hours_in_one_notification(session, sent):
    device(session)
    now = at(TODAY, "10:00")
    session.add_all(
        [
            Task(title="Blatt 3", due_date=TOMORROW, due_time=time(9, 0)),
            Task(title="Bericht", due_date=TODAY, due_time=time(18, 0)),
            Task(title="Später", due_date=TOMORROW, due_time=time(12, 0)),
            Task(title="Ohne Zeit", due_date=TODAY),
        ]
    )
    session.flush()
    assert notify.check_deadlines(session, now) == 1
    [(_, message)] = sent
    assert message.title == "3 deadlines within 24 h"
    assert message.body.splitlines() == [
        "today 18:00: Bericht",
        "today 23:59: Ohne Zeit",
        "tomorrow 09:00: Blatt 3",
    ]
    assert notify.check_deadlines(session, now) == 0
    # Two hours later the next one comes within 24 hours, alone.
    assert notify.check_deadlines(session, now + timedelta(hours=2)) == 1
    assert sent[-1][1].title == "Due tomorrow 12:00"
    assert sent[-1][1].body == "Später"


def test_a_task_with_a_time_is_announced_shortly_before_it(session, sent, monkeypatch):
    device(session)
    session.add_all(
        [
            Task(title="Anmeldung", due_date=TODAY, due_time=time(14, 0)),
            Task(title="Erledigt", due_date=TODAY, due_time=time(14, 0), status=TaskStatus.done),
            Task(title="Ohne Zeit", due_date=TODAY),
        ]
    )
    session.flush()
    assert notify.check_soon(session, at(TODAY, "13:25")) == 0
    assert notify.check_soon(session, at(TODAY, "13:30")) == 1
    [(_, message)] = sent
    assert (message.title, message.body) == ("Due at 14:00", "Anmeldung")
    assert message.ttl == 30 * 60
    assert notify.check_soon(session, at(TODAY, "13:35")) == 0
    assert notify.check_soon(session, at(TODAY, "14:05")) == 0

    # Moved to a later time, it is announced again; with the lead set to 0, nothing is.
    task = session.scalars(select(Task).where(Task.title == "Anmeldung")).one()
    task.due_time = time(16, 0)
    session.flush()
    assert notify.check_soon(session, at(TODAY, "15:40")) == 1
    task.due_time = time(18, 0)
    session.flush()
    monkeypatch.setattr(get_settings(), "push_task_lead_minutes", 0)
    assert notify.check_soon(session, at(TODAY, "17:40")) == 0


def test_a_task_announced_shortly_before_is_not_a_deadline_again(session, sent):
    device(session)
    session.add_all(
        [
            Task(title="Gleich", due_date=TODAY, due_time=time(14, 0)),
            Task(title="Abends", due_date=TODAY, due_time=time(20, 0)),
        ]
    )
    session.commit()
    assert notify.check_all(session, at(TODAY, "13:45"))["soon"] == 1
    assert [(m.title, m.body) for _, m in sent] == [
        ("Due at 14:00", "Gleich"),
        ("Due today 20:00", "Abends"),
    ]


def test_no_announcement_of_a_time_in_the_quiet_hours(session, sent):
    device(session)
    session.add(Task(title="Früh", due_date=TOMORROW, due_time=time(7, 30)))
    session.flush()
    assert notify.check_soon(session, at(TOMORROW, "07:10")) == 0


def test_no_deadline_notifications_in_the_quiet_hours(session, sent):
    device(session)
    session.add(Task(title="Blatt 3", due_date=TOMORROW, due_time=time(10, 0)))
    session.flush()
    assert notify.check_deadlines(session, at(TODAY, "23:30")) == 0
    assert notify.check_deadlines(session, at(TOMORROW, "05:00")) == 0
    assert notify.check_deadlines(session, at(TOMORROW, "08:00")) == 1


def lecture_tomorrow(session, start="0800"):
    calendar.sync_feed(
        session, "campus", ics(vevent("l", "Vorlesung", stamp(TOMORROW, start))), TODAY
    )


def test_bedtime_reminder_before_the_latest_bedtime(session, sent):
    device(session)
    lecture_tomorrow(session)  # up at 06:00, latest bedtime 22:00
    assert notify.check_bedtime(session, at(TODAY, "21:00")) == 0
    assert notify.check_bedtime(session, at(TODAY, "21:40")) == 1
    [(_, message)] = sent
    assert message.title == "Bed by 22:00 at the latest"
    assert message.body.startswith("Tomorrow 08:00 Vorlesung, get up at 06:00.")
    assert notify.check_bedtime(session, at(TODAY, "21:50")) == 0


def test_notifications_in_german(session, sent, monkeypatch):
    monkeypatch.setattr(get_settings(), "compass_language", "de")
    device(session)
    lecture_tomorrow(session)
    session.add(Task(title="Blatt 3", due_date=TOMORROW, due_time=time(12, 0)))
    session.flush()
    assert notify.check_bedtime(session, at(TODAY, "21:40")) == 1
    assert sent[-1][1].title == "Spätestens 22:00 ins Bett"
    assert sent[-1][1].body == "Morgen 08:00 Vorlesung, aufstehen 06:00. Für 7,5 h Schlaf."
    assert notify.check_deadlines(session, at(TODAY, "21:41")) == 1
    assert sent[-1][1].title == "Fällig morgen 12:00"


def failing_state(session, name, since, error="HTTP 503 Service Unavailable"):
    session.add(IntegrationState(name=name, stats={}, last_success_at=since, last_error=error))
    session.flush()


def test_a_source_failing_for_hours_is_reported_once(session, sent):
    device(session)
    now = at(TODAY, "12:00")
    failing_state(session, "calendar:uni", now - timedelta(hours=2))
    assert notify.check_sync(session, now) == 0
    now = at(TODAY, "18:30")
    assert notify.check_sync(session, now) == 1
    [(_, message)] = sent
    assert message.title == "calendar:uni is not syncing"
    assert "HTTP 503" in message.body
    assert notify.check_sync(session, now + timedelta(minutes=5)) == 0


def test_uploads_and_working_sources_are_not_reported(session, sent):
    device(session)
    now = at(TODAY, "12:00")
    failing_state(session, "strong", now - timedelta(days=3))
    failing_state(session, "news:hn", now - timedelta(days=3), error=None)
    assert notify.check_sync(session, now) == 0


def test_a_bank_is_reported_only_after_a_second_failed_sync(session, sent):
    device(session)
    now = at(TODAY, "12:00")
    hours = get_settings().finance_sync_hours
    session.add(
        BankConnection(
            aspsp_name="Sparkasse",
            aspsp_country="DE",
            status="active",
            last_sync_at=now - timedelta(hours=hours, minutes=-10),
            last_error="HTTP 500",
        )
    )
    session.flush()
    # One failed try after the last good one: not yet.
    assert notify.check_sync(session, now) == 0
    # The second try failed too: reported once two intervals have passed since the good one.
    assert notify.check_sync(session, now + timedelta(hours=hours)) == 0
    assert notify.check_sync(session, now + timedelta(hours=hours, minutes=10)) == 1
    assert sent[-1][1].title == "Sparkasse is not syncing"


def test_a_silent_health_bridge_is_reported(session, sent, monkeypatch):
    monkeypatch.setattr(get_settings(), "health_token", "token")
    device(session)
    now = at(TODAY, "12:00")
    failing_state(session, "healthconnect", now - timedelta(hours=13), error=None)
    assert notify.check_sync(session, now) == 1
    assert sent[-1][1].title == "No health data"
    assert "13 h" in sent[-1][1].body


def test_depot_prices_are_reported_after_two_failed_evenings(session, sent):
    device(session)
    now = at(TODAY, "22:35")
    failing_state(session, "depot", now - timedelta(days=1), error="no price for EUNL.DE")
    assert notify.check_sync(session, now) == 0
    assert notify.check_sync(session, now + timedelta(days=1)) == 1
    assert "no price for EUNL.DE" in sent[-1][1].body


def test_a_backup_that_stopped_running_is_reported_once(session, sent):
    device(session)
    now = at(TODAY, "12:00")
    failing_state(session, "ops:backup", now - timedelta(hours=33), error=None)
    assert notify.check_sync(session, now) == 0
    now += timedelta(hours=4)
    assert notify.check_sync(session, now) == 1
    assert sent[-1][1].title == "No new backup"
    assert "37 h" in sent[-1][1].body
    assert notify.check_sync(session, now + timedelta(minutes=5)) == 0


def test_no_sync_alerts_in_the_quiet_hours(session, sent):
    device(session)
    now = at(TODAY, "23:30")
    failing_state(session, "mail:uni", now - timedelta(days=1))
    assert notify.check_sync(session, now) == 0


def test_no_bedtime_reminder_when_usually_in_bed_earlier(session, sent):
    device(session)
    d = lambda n: TODAY - timedelta(days=n)  # noqa: E731
    ingest(session, [sleep(f"n{i}", d(i), 1, "21:00", "05:00") for i in range(5)])
    lecture_tomorrow(session)
    assert notify.check_bedtime(session, at(TODAY, "21:40")) == 0
