"""Точки ядра для бота кабинета: только с токеном воркера, только связанному номеру допущенной учётки, только открытые
поля видимой карточки, без почты.

Часы окна ленты заморожены на 29.09 12:00 МСК (фикстура issue)."""

import pytest
from fastapi.testclient import TestClient

from oiltech_digest import admission, api, config
from tests.digest_user_path_support import issue  # noqa: F401: фикстура
from tests.os_journal_support import business
from tests.test_admission import _sql

WORKER = {"Authorization": "Bearer worker-token"}


@pytest.fixture()
def linked(issue, monkeypatch):
    monkeypatch.setattr(config, "EXTERNAL_WORKER_TOKEN_HASH", api._sha256_hex("worker-token"))
    _sql("UPDATE users SET admitted_at = now(), display_name = 'Мария' WHERE id = %s", (issue["colleague"].id,))
    _sql("INSERT INTO telegram_links (user_id, tg_user_id) VALUES (%s, 4242)", (issue["colleague"].id,))
    return issue


def _get(path, **params):
    return TestClient(api.app).get(path, params=params, headers=WORKER)


def test_person_says_linked_with_a_name_and_no_email(linked):
    body = _get("/api/external-worker/cabinet/person", tg_user_id=4242).json()
    assert body["linked"] is True and body["person"]["name"] == "Мария"
    assert "@" not in str(body)
    assert _get("/api/external-worker/cabinet/person", tg_user_id=5555).json() == {
        "ok": True, "linked": False, "person": None}


def test_person_without_admission_is_not_linked(linked):
    admission.revoke(linked["colleague"].id)
    assert _get("/api/external-worker/cabinet/person", tg_user_id=4242).json()["linked"] is False


def test_card_gives_open_fields_of_a_visible_card_to_a_linked_number(linked):
    feed = business(linked["a"]["hi"], theme="Бурение", score=82, score_band="strong")
    card = _get("/api/external-worker/cabinet/card", tg_user_id=4242, signal_id=feed).json()["card"]
    assert card["id"] == feed and card["showcase"] == "business" and card["theme"] == "Бурение"
    assert card["score"] == 82 and card["score_step"]
    assert set(card) == {"id", "title", "theme", "score", "score_step", "showcase", "showcase_label"}


def test_card_is_refused_to_an_unlinked_number_and_for_a_hidden_card(linked):
    feed = business(linked["a"]["hi"])
    assert _get("/api/external-worker/cabinet/card", tg_user_id=5555, signal_id=feed).status_code == 404
    _sql("UPDATE signals SET otbor_decision = 'reject' WHERE id = %s", (feed,))
    assert _get("/api/external-worker/cabinet/card", tg_user_id=4242, signal_id=feed).status_code == 404


def test_bot_points_need_the_worker_token(linked):
    response = TestClient(api.app).get("/api/external-worker/cabinet/person", params={"tg_user_id": 4242})
    assert response.status_code == 401
