"""Кабинет: вход по подписи Telegram, связка номера с учёткой, токен в заголовке, закрытие сессий.

Шов: API ядра на изолированной базе. Подпись данных запуска своей парой Ed25519 (tests/telegram_support.py), адрес
клиента задаёт TestClient(client=...), как в тестах лимитов входа."""

import re
import time

import pytest
from fastapi.testclient import TestClient

from oiltech_digest import admission, api, cabinet_config, config
from oiltech_digest.db import repository
from tests.telegram_support import OTHER_KEY, TG_USER, init_data, telegram_bot  # noqa: F401
from tests.test_admission import _code_from, _notify_jobs, _sql

PASSWORD = "Kx7#pLm2qRt9"
EMAIL = "member@example.test"
OTHER_EMAIL = "other@example.test"
HOME = "198.51.100.7"


def _client(ip=HOME):
    return TestClient(api.app, client=(ip, 50000))


def _login(raw, ip=HOME):
    return _client(ip).post("/api/auth/telegram", json={"init_data": raw})


def _link(raw, email=EMAIL, password=PASSWORD, ip=HOME):
    return _client(ip).post("/api/auth/telegram/link", json={"init_data": raw, "email": email, "password": password})


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def member(isolated_db, telegram_bot):
    user = repository.create_user(EMAIL, PASSWORD, "user")
    admission.admit(int(user["id"]))
    return user


@pytest.fixture()
def linked(member):
    response = _link(init_data())
    assert response.status_code == 200, response.text
    return response.json()["token"]


# --- вход по подписи ---------------------------------------------------------------------------------------------------


def test_valid_signature_of_a_linked_number_gives_a_cabinet_token_without_cookie(linked):
    response = _login(init_data(start_param="s15"))
    assert response.status_code == 200
    body = response.json()
    assert body["token"] and body["token"] != linked
    assert body["start_param"] == "s15"
    assert body["expires_in"] == cabinet_config.CABINET_SESSION_HOURS * 3600
    assert body["user"]["email"] == EMAIL and body["user"]["session_kind"] == "cabinet"
    assert config.AUTH_COOKIE_NAME not in response.cookies
    me = _client().get("/api/auth/me", headers=_bearer(body["token"]))
    assert me.status_code == 200 and me.json()["user"]["email"] == EMAIL


def test_unlinked_number_is_sent_to_link_without_a_session(member):
    body = _login(init_data()).json()
    assert body == {"ok": False, "link_required": True, "start_param": None,
                    "detail": body["detail"]} and "Свяжите Telegram" in body["detail"]
    assert _sql("SELECT count(*) FROM user_sessions")[0][0] == 0


@pytest.mark.parametrize("raw", [
    pytest.param(lambda: init_data(key=OTHER_KEY), id="подделка"),
    pytest.param(lambda: init_data(auth_date=time.time() - 3601), id="старше часа"),
    pytest.param(lambda: "", id="пустая"),
])
def test_forged_expired_and_empty_signatures_do_not_enter(linked, raw):
    response = _login(raw())
    assert response.status_code == 401
    assert "token" not in response.text


def test_repeat_of_a_fresh_signature_enters_the_same_person_until_unlinked(linked):
    raw = init_data()
    first, second = _login(raw).json(), _login(raw).json()
    assert first["user"]["email"] == second["user"]["email"] == EMAIL
    assert _client().delete("/api/auth/telegram", headers=_bearer(first["token"])).status_code == 200
    assert _login(raw).json()["link_required"] is True


def test_bad_signatures_from_one_address_stop_at_the_limit(member, monkeypatch):
    monkeypatch.setattr(cabinet_config, "TELEGRAM_LOGIN_FAILURES_PER_IP_HOUR", 3)
    for _ in range(3):
        assert _login(init_data(key=OTHER_KEY)).status_code == 401
    refused = _login(init_data())
    assert refused.status_code == 429 and refused.headers.get("Retry-After")
    assert _login(init_data(), ip="198.51.100.9").status_code == 200


def test_logins_of_one_number_are_capped_per_hour(linked, monkeypatch):
    monkeypatch.setattr(cabinet_config, "TELEGRAM_LOGINS_PER_USER_HOUR", 2)
    assert _login(init_data()).status_code == 200
    assert _login(init_data()).status_code == 429


def test_unconfigured_bot_answers_503(member, monkeypatch):
    monkeypatch.setattr(cabinet_config, "TELEGRAM_BOT_ID", 0)
    assert _login(init_data()).status_code == 503


# --- связка ------------------------------------------------------------------------------------------------------------


def test_link_binds_one_to_one_in_both_directions(member):
    other = repository.create_user(OTHER_EMAIL, PASSWORD, "user")
    admission.admit(int(other["id"]))
    assert _link(init_data()).status_code == 200
    # Номер уже связан с первой учёткой: вторую к нему не привязать.
    taken = _link(init_data(), email=OTHER_EMAIL)
    assert taken.status_code == 409 and "другой учёткой" in taken.json()["detail"]
    # Учётка уже связана: другой номер к ней не привязать.
    busy = _link(init_data(user_id=TG_USER + 1))
    assert busy.status_code == 409 and "другим Telegram" in busy.json()["detail"]
    assert _sql("SELECT user_id, tg_user_id FROM telegram_links") == [(member["id"], TG_USER)]


def test_link_with_a_wrong_password_is_refused_and_counted_like_a_site_login(member, monkeypatch):
    monkeypatch.setattr(config, "AUTH_FAILURES_PER_EMAIL", 2)
    assert _link(init_data(), password="wrong-password-1").status_code == 401
    assert _link(init_data(), password="wrong-password-2").status_code == 401
    assert _link(init_data()).status_code == 429
    # Тот же счёт, что у входа на сайт: почта на паузе и там.
    assert _client().post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD}).status_code == 429


def test_link_needs_a_valid_signature_before_the_password(member):
    assert _link(init_data(key=OTHER_KEY)).status_code == 401
    assert _sql("SELECT count(*) FROM auth_attempts")[0][0] == 0


def test_account_without_admission_gets_the_code_step_then_links(isolated_db, telegram_bot, monkeypatch):
    monkeypatch.setattr(config, "ADMISSION_NOTIFY_ENABLED", True)
    user = repository.create_user(EMAIL, PASSWORD, "user")
    first = _link(init_data()).json()
    assert first["admission_required"] is True and "код" in first["detail"].lower()
    assert _sql("SELECT count(*) FROM telegram_links")[0][0] == 0
    code = _code_from(_notify_jobs()[-1])
    response = _client().post("/api/auth/telegram/admit",
                              json={"init_data": init_data(), "email": EMAIL, "password": PASSWORD, "code": code})
    assert response.status_code == 200 and response.json()["token"]
    assert _sql("SELECT user_id FROM telegram_links") == [(user["id"],)]


def test_bot_materials_of_the_number_move_to_the_account_on_link(member):
    for message, tg_user in ((1, TG_USER), (2, TG_USER + 5)):
        _sql("INSERT INTO colleague_materials (kind, title, description, verdict, tg_chat_id, tg_message_id,"
             " tg_user_id, tg_author) VALUES ('event', 'Заголовок материала', 'Описание материала коллеги',"
             " 'approved', -100, %s, %s, 'Иван')", (message, tg_user))
    _link(init_data())
    assert _sql("SELECT tg_message_id, user_id FROM colleague_materials ORDER BY tg_message_id") == [
        (1, member["id"]), (2, None)]


# --- токен в заголовке и закрытие сессий -------------------------------------------------------------------------------


def test_cabinet_token_works_on_any_endpoint_like_the_site_cookie(linked):
    for path in ("/api/signals/summary", "/api/materials", "/api/feed-window"):
        assert _client().get(path, headers=_bearer(linked)).status_code == 200, path
        assert _client().get(path).status_code == 401, path


def test_token_kinds_do_not_cross(linked):
    site = _client()
    assert site.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD}).status_code == 200
    site_token = site.cookies.get(config.AUTH_COOKIE_NAME)
    assert _client().get("/api/auth/me", headers=_bearer(site_token)).status_code == 401
    cookie_client = _client()
    cookie_client.cookies.set(config.AUTH_COOKIE_NAME, linked)
    assert cookie_client.get("/api/auth/me").status_code == 401


def test_expired_cabinet_token_is_refused(linked):
    _sql("UPDATE user_sessions SET expires_at = now() - interval '1 second' WHERE kind = 'cabinet'")
    assert _client().get("/api/auth/me", headers=_bearer(linked)).status_code == 401


def test_revoked_admission_closes_cabinet_sessions(linked, member):
    admission.revoke(int(member["id"]))
    assert _client().get("/api/auth/me", headers=_bearer(linked)).status_code == 401
    assert _login(init_data()).json()["link_required"] is True


def test_admin_password_change_closes_cabinet_sessions(linked, member):
    admin = repository.create_user("admin@example.test", PASSWORD, "admin")
    admission.admit(int(admin["id"]))
    client = _client()
    assert client.post("/api/auth/login", json={"email": "admin@example.test", "password": PASSWORD}).status_code == 200
    assert client.patch(f"/api/users/{member['id']}", json={"password": "Zq8!vNb3wLe5"}).status_code == 200
    assert _client().get("/api/auth/me", headers=_bearer(linked)).status_code == 401


def test_self_unlink_closes_cabinet_sessions_and_keeps_the_site_session(linked):
    site = _client()
    site.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD})
    assert site.delete("/api/auth/telegram").json() == {"ok": True, "unlinked": True}
    assert _client().get("/api/auth/me", headers=_bearer(linked)).status_code == 401
    assert site.get("/api/auth/me").status_code == 200


def test_admin_unlinks_any_account_and_a_participant_cannot(linked, member):
    participant = _client()
    assert participant.delete(f"/api/users/{member['id']}/telegram", headers=_bearer(linked)).status_code == 403
    admin = repository.create_user("admin@example.test", PASSWORD, "admin")
    admission.admit(int(admin["id"]))
    client = _client()
    client.post("/api/auth/login", json={"email": "admin@example.test", "password": PASSWORD})
    assert client.delete(f"/api/users/{member['id']}/telegram").json()["unlinked"] is True
    assert _client().get("/api/auth/me", headers=_bearer(linked)).status_code == 401
    assert client.delete("/api/users/999999/telegram").status_code == 404


def test_logout_closes_only_this_cabinet_session(linked):
    other = _login(init_data()).json()["token"]
    assert _client().post("/api/auth/telegram/logout", headers=_bearer(linked)).status_code == 200
    assert _client().get("/api/auth/me", headers=_bearer(linked)).status_code == 401
    assert _client().get("/api/auth/me", headers=_bearer(other)).status_code == 200


def test_cabinet_session_lasts_twelve_hours(linked):
    hours = _sql("SELECT extract(epoch FROM expires_at - created_at) / 3600 FROM user_sessions WHERE kind = 'cabinet'")
    assert [round(float(row[0])) for row in hours] == [12]


def test_answers_never_carry_the_token_in_text_errors(member):
    response = _link(init_data(), password="nope-nope-nope")
    assert not re.search(r"[A-Za-z0-9_-]{40,}", response.text)
