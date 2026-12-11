import pytest

from app.config import get_settings
from app.services import briefs

TOKEN = "brief-token-0123456789"
URL = "/api/ingest/brief"


@pytest.fixture
def token(monkeypatch):
    monkeypatch.setattr(get_settings(), "brief_token", TOKEN)
    return {"Authorization": f"Bearer {TOKEN}"}


def test_disabled_without_token(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "brief_token", "")
    assert client.post(URL, json={"kind": "tradebot", "body": "x"}).status_code == 503


def test_rejects_wrong_token(client, token):
    response = client.post(
        URL, json={"kind": "tradebot", "body": "x"}, headers={"Authorization": "Bearer no"}
    )
    assert response.status_code == 401


def test_saves_and_replaces_todays_brief(client, session, token):
    first = client.post(URL, json={"kind": "tradebot", "body": "old"}, headers=token)
    assert first.status_code == 200
    second = client.post(
        URL, json={"kind": "tradebot", "title": "Week", "body": "## R\n- 3 trades"}, headers=token
    )
    assert second.json()["id"] == first.json()["id"]
    assert second.json()["actor"] == "api"
    assert briefs.latest(session, "tradebot").body == "## R\n- 3 trades"


def test_bad_kind_is_422(client, token):
    response = client.post(URL, json={"kind": "Not OK!", "body": "x"}, headers=token)
    assert response.status_code == 422
