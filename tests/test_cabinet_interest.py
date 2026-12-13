"""События интереса: пачка от клиента с лимитом, место (кабинет, сайт), действия пишет сервер; раздел «Интерес» только
администратору; хранение 12 месяцев."""

from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from oiltech_digest import admission, api, cabinet_config, interest
from oiltech_digest.db import repository
from oiltech_digest.feed_window import MSK
from tests.digest_user_path_support import issue  # noqa: F401: фикстура
from tests.os_journal_support import business, mark
from tests.telegram_support import init_data, telegram_bot  # noqa: F401: фикстура
from tests.test_admission import _sql

PASSWORD = "Kx7#pLm2qRt9"


def _person(email, role="user"):
    user = repository.create_user(email, PASSWORD, role)
    admission.admit(int(user["id"]))
    client = TestClient(api.app)
    assert client.post("/api/auth/login", json={"email": email, "password": PASSWORD}).status_code == 200
    return client, user


def _events():
    return _sql("SELECT kind, place, signal_id FROM interest_events ORDER BY id")


@pytest.fixture()
def member(isolated_db):
    return _person("member@example.test")


def test_client_batch_keeps_only_views_and_shares(member):
    client, _ = member
    response = client.post("/api/interest/events", json={"events": [
        {"kind": "open_cabinet"}, {"kind": "open_card", "signal_id": 15}, {"kind": "share_card", "signal_id": 15},
        {"kind": "feedback_saved", "signal_id": 15}, {"kind": "made_up"}]})
    assert response.json() == {"ok": True, "written": 3}
    assert _events() == [("open_cabinet", "site", None), ("open_card", "site", 15), ("share_card", "site", 15)]


def test_phone_layout_header_marks_the_cabinet_place(member):
    client, _ = member
    client.post("/api/interest/events", json={"events": [{"kind": "open_cabinet"}]},
                headers={"X-Oiltech-Place": "cabinet"})
    client.post("/api/interest/events", json={"events": [{"kind": "open_cabinet"}]},
                headers={"X-Oiltech-Place": "anything"})
    assert [row[1] for row in _events()] == ["cabinet", "site"]


def test_cabinet_token_is_always_the_cabinet_place(member, telegram_bot):
    _sql("INSERT INTO telegram_links (user_id, tg_user_id) SELECT id, 4242001 FROM users")
    token = TestClient(api.app).post("/api/auth/telegram", json={"init_data": init_data()}).json()["token"]
    TestClient(api.app).post("/api/interest/events", json={"events": [{"kind": "open_card"}]},
                             headers={"Authorization": f"Bearer {token}", "X-Oiltech-Place": "site"})
    assert _events() == [("open_card", "cabinet", None)]


def test_repeated_opening_of_the_same_card_within_a_minute_is_one_event(member):
    client, _ = member
    events = [{"kind": "open_card", "signal_id": 15}, {"kind": "open_card", "signal_id": 15},
              {"kind": "open_card", "signal_id": 16}]
    assert client.post("/api/interest/events", json={"events": events}).json()["written"] == 2
    assert client.post("/api/interest/events", json={"events": events[:1]}).json()["written"] == 0
    assert [row[2] for row in _events()] == [15, 16]


def test_batch_rate_is_limited_per_day(member, monkeypatch):
    monkeypatch.setattr(cabinet_config, "INTEREST_EVENTS_PER_DAY", 3)
    client, _ = member
    _sql("INSERT INTO interest_events (user_id, kind, place, created_at)"
         " SELECT id, 'open_cabinet', 'site', now() - interval '2 hours' FROM users")
    assert client.post("/api/interest/events", json={"events": [{"kind": "share_card"}] * 2}).status_code == 200
    refused = client.post("/api/interest/events", json={"events": [{"kind": "share_card"}]})
    assert refused.status_code == 429 and refused.headers["Retry-After"] == "3600"


def test_batch_rate_is_limited_per_minute(member, monkeypatch):
    monkeypatch.setattr(cabinet_config, "INTEREST_EVENTS_PER_MINUTE", 3)
    client, _ = member
    assert client.post("/api/interest/events", json={"events": [{"kind": "open_card"}] * 3}).status_code == 200
    refused = client.post("/api/interest/events", json={"events": [{"kind": "open_card"}]})
    assert refused.status_code == 429 and refused.headers["Retry-After"] == "60"


def test_feedback_and_digest_are_recorded_by_the_server_with_the_place(issue):
    colleague = issue["colleague"]
    feed = business(issue["a"]["hi"])
    mark(colleague, feed, verdict="approved")
    response = colleague.patch(f"/api/signals/{feed}", json={"selected_for_digest": True},
                               headers={"X-Oiltech-Place": "cabinet"})
    assert response.status_code == 200, response.text
    assert _events() == [("feedback_saved", "site", feed), ("digest_mark", "cabinet", feed)]


def test_events_older_than_a_year_are_pruned(member):
    _, user = member
    _sql("INSERT INTO interest_events (user_id, kind, place, created_at) VALUES (%s, 'open_card', 'site',"
         " now() - interval '366 days'), (%s, 'open_card', 'site', now() - interval '10 days')",
         (user["id"], user["id"]))
    assert interest.count_prunable() == 1
    assert interest.prune() == 1
    assert len(_events()) == 1
