"""Кабинет: вход по подписи Telegram, связка номера с учёткой кодом от вошедшей сессии, токен в заголовке, закрытие
сессий.

Шов: API ядра на изолированной базе. Подпись данных запуска своей парой Ed25519 (tests/telegram_support.py), адрес
клиента задаёт TestClient(client=...), как в тестах лимитов входа."""

import re
import time

import pytest
from fastapi.testclient import TestClient

from oiltech_digest import admission, api, cabinet_config, config
from oiltech_digest.db import repository
from tests.telegram_support import OTHER_KEY, TG_USER, init_data, telegram_bot  # noqa: F401
from tests.test_admission import _sql

PASSWORD = "Kx7#pLm2qRt9"
EMAIL = "member@example.test"
OTHER_EMAIL = "other@example.test"
HOME = "198.51.100.7"


def _client(ip=HOME):
    return TestClient(api.app, client=(ip, 50000))


def _login(raw, ip=HOME):
    return _client(ip).post("/api/auth/telegram", json={"init_data": raw})


def _site(email=EMAIL):
    """Вошедшая сессия сайта (кука)."""
    client = _client()
    assert client.post("/api/auth/login", json={"email": email, "password": PASSWORD}).status_code == 200
    return client


def _code(email=EMAIL):
    """Код связки из «Профиля» вошедшей учётки."""
    response = _site(email).post("/api/auth/telegram/link-code")
    assert response.status_code == 200, response.text
    return response.json()["code"]


def _start(code):
    return "link_" + code.replace("-", "")


def _link(raw, code, ip=HOME, *, confirm=True):
    """Код в кабинете Telegram: без confirm сервер только называет учётку, с confirm связывает."""
    return _client(ip).post("/api/auth/telegram/link", json={"init_data": raw, "code": code, "confirm": confirm})


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def member(isolated_db, telegram_bot):
    user = repository.create_user(EMAIL, PASSWORD, "user")
    admission.admit(int(user["id"]))
    return user


@pytest.fixture()
def linked(member):
    code = _code()
    raw = init_data(start_param=_start(code))
    assert "confirm" in _login(raw).json()
    response = _link(raw, code)
    assert response.status_code == 200, response.text
    return response.json()["token"]


# --- вход по подписи ---------------------------------------------------------------------------------------------------


def test_valid_signature_of_a_linked_number_gives_a_cabinet_token_without_cookie(linked):
    response = _login(init_data(start_param="s15"))
    assert response.status_code == 200
    body = response.json()
    assert body["token"] and body["token"] != linked
    assert body["start_param"] == "s15"
    assert cabinet_config.CABINET_SESSION_HOURS * 3600 - 5 <= body["expires_in"] <= cabinet_config.CABINET_SESSION_HOURS * 3600
    assert body["user"]["email"] == EMAIL and body["user"]["session_kind"] == "cabinet"
    assert config.AUTH_COOKIE_NAME not in response.cookies
    me = _client().get("/api/auth/me", headers=_bearer(body["token"]))
    assert me.status_code == 200 and me.json()["user"]["email"] == EMAIL


def test_unlinked_number_is_refused_without_a_session(member):
    body = _login(init_data()).json()
    assert body == {"ok": False, "link_required": True, "start_param": None,
                    "detail": body["detail"]} and "только участникам платформы" in body["detail"]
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


def test_stale_and_empty_signatures_do_not_close_the_address(member, monkeypatch):
    # Свои клиенты после долгой паузы шлют устаревшую подпись: это не подбор, офис за общим адресом не закрывается.
    monkeypatch.setattr(cabinet_config, "TELEGRAM_LOGIN_FAILURES_PER_IP_HOUR", 2)
    for raw in ("", init_data(auth_date=time.time() - 4000), init_data(auth_date=time.time() + 3600)):
        assert _login(raw).status_code == 401
    assert _login(init_data()).status_code == 200


def test_refusals_outside_the_limit_leave_no_rows(member):
    # Пустые, устаревшие и «из будущего» данные запуска не идут в лимит адреса и в базу не пишутся: иначе запросы без
    # входа растили бы таблицу попыток без предела.
    for raw in [""] * 30 + [init_data(auth_date=time.time() - 4000), init_data(auth_date=time.time() + 3600)]:
        assert _login(raw).status_code == 401
    assert _sql("SELECT count(*) FROM telegram_login_attempts")[0][0] == 0


def test_logins_of_one_number_are_capped_per_hour(linked, monkeypatch):
    monkeypatch.setattr(cabinet_config, "TELEGRAM_LOGINS_PER_USER_HOUR", 2)
    assert _login(init_data()).status_code == 200
    assert _login(init_data()).status_code == 429


def test_unconfigured_bot_answers_503(member, monkeypatch):
    monkeypatch.setattr(cabinet_config, "TELEGRAM_BOT_ID", 0)
    assert _login(init_data()).status_code == 503


# --- связка ---------------------------------------------------------------------------------------------------------


def test_launch_link_names_the_account_and_links_only_after_yes(member):
    # Ссылку с кодом мог прислать кто угодно: касание только называет учётку и Telegram, связывает «Да».
    _sql("INSERT INTO colleague_materials (kind, title, description, verdict, tg_chat_id, tg_message_id, tg_user_id,"
         " tg_author) VALUES ('event', 'Заголовок материала', 'Описание материала коллеги', 'approved', -100, 1, %s,"
         " 'Иван')", (TG_USER,))
    code = _code()
    assert re.fullmatch(r"[A-Z2-9]{4}-[A-Z2-9]{4}", code)
    raw = init_data(start_param=_start(code))
    asked = _login(raw)
    assert asked.status_code == 200 and "token" not in asked.json()
    assert asked.json()["confirm"] == {"account": "m***@example.test", "telegram": "Иван (@ivan_test)", "materials": 1}
    assert _sql("SELECT count(*) FROM telegram_links")[0][0] == 0
    linked = _link(raw, code)
    assert linked.status_code == 200 and linked.json()["token"]
    assert _sql("SELECT user_id, tg_user_id FROM telegram_links") == [(member["id"], TG_USER)]
    # Код одноразовый: второй раз (другой номер) не подходит.
    again = _login(init_data(user_id=TG_USER + 3, start_param=_start(code)))
    assert again.status_code == 400 and "одноразовый" in again.json()["detail"]


def test_code_typed_in_telegram_is_shown_first_then_linked(member):
    code = _code()
    asked = _link(init_data(), code.lower(), confirm=False)
    assert asked.status_code == 200 and asked.json()["confirm"]["account"] == "m***@example.test"
    assert _sql("SELECT count(*) FROM telegram_links")[0][0] == 0
    response = _link(init_data(), code.lower())
    assert response.status_code == 200 and response.json()["token"]


def test_account_name_is_shown_with_the_masked_email(member):
    _sql("UPDATE users SET display_name = 'Мария Эксперт' WHERE id = %s", (member["id"],))
    asked = _link(init_data(username=None), _code(), confirm=False)
    assert asked.json()["confirm"]["account"] == "Мария Эксперт (m***@example.test)"
    assert asked.json()["confirm"]["telegram"] == "Иван"


def test_wrong_code_on_the_preview_counts_against_the_number(member, monkeypatch):
    monkeypatch.setattr(cabinet_config, "TELEGRAM_LINK_FAILURES_PER_HOUR", 2)
    for _ in range(2):
        assert _link(init_data(), "ABCD-EFGH", confirm=False).status_code == 400
    assert _link(init_data(), _code(), confirm=False).status_code == 429


def test_number_linked_elsewhere_is_refused_for_another_accounts_code(linked):
    other = repository.create_user(OTHER_EMAIL, PASSWORD, "user")
    admission.admit(int(other["id"]))
    refused = _login(init_data(start_param=_start(_code(OTHER_EMAIL))))
    assert refused.status_code == 409 and "уже связан" in refused.json()["detail"]
    assert "token" not in refused.json()
    # Старая ссылка своей учётки (её код уже погашен) просто открывает кабинет.
    assert _login(init_data(start_param="link_ABCDEFGH")).status_code == 200


def test_code_after_a_long_site_session_needs_the_password_again(member):
    # Чужой открытый браузер не должен давать бессрочный вход из Telegram: вход на сайт давнее 15 минут, пароль ещё раз.
    site = _site()
    _sql("UPDATE user_sessions SET created_at = now() - interval '20 minutes'")
    asked = site.post("/api/auth/telegram/link-code")
    assert asked.status_code == 428 and "пароль" in asked.json()["detail"]
    wrong = site.post("/api/auth/telegram/link-code", json={"password": "Wrong#pass42x"})
    assert wrong.status_code == 401
    right = site.post("/api/auth/telegram/link-code", json={"password": PASSWORD})
    assert right.status_code == 200 and right.json()["code"]
    # Неверный пароль считается, как неудачный вход: те же лимиты.
    assert _sql("SELECT count(*) FROM auth_attempts WHERE outcome = 'bad_password'")[0][0] == 1


def test_code_answer_has_the_launch_link_and_the_term(member):
    body = _site().post("/api/auth/telegram/link-code").json()
    assert body["start_param"] == _start(body["code"])
    assert body["link"] == f"https://t.me/oiltech_test_bot?startapp={body['start_param']}"
    assert body["expires_in"] == cabinet_config.TELEGRAM_LINK_CODE_SECONDS
    # В базе отпечаток, а не сам код.
    stored = _sql("SELECT code_hash FROM telegram_link_codes")[0][0]
    assert len(stored) == 64 and body["code"].replace("-", "") not in stored


def test_code_needs_a_signed_in_platform_session(isolated_db, telegram_bot):
    assert _client().post("/api/auth/telegram/link-code").status_code == 401


def test_launch_link_with_foreign_launch_data_cannot_bind_a_telegram_without_the_owners_code(member):
    # Ссылка на платформу с чужими данными запуска в адресе: что бы человек ни ввёл, пароль Telegram не связывает.
    attacker = init_data(user_id=TG_USER + 7)
    assert _login(attacker).json()["link_required"] is True
    refused = _client().post("/api/auth/telegram/link",
                             json={"init_data": attacker, "email": EMAIL, "password": PASSWORD})
    assert refused.status_code == 400
    assert _sql("SELECT count(*) FROM telegram_links")[0][0] == 0
    assert _sql("SELECT count(*) FROM auth_attempts")[0][0] == 0


def test_code_expires_and_a_new_code_replaces_the_old(member):
    first = _code()
    second = _code()
    assert _link(init_data(), first).status_code == 400
    _sql("UPDATE telegram_link_codes SET expires_at = now() - interval '1 second'")
    assert _link(init_data(), second).status_code == 400
    assert _sql("SELECT count(*) FROM telegram_links")[0][0] == 0


def test_link_needs_a_fresh_signature_and_keeps_the_code_until_then(member):
    code = _code()
    stale = _link(init_data(auth_date=time.time() - cabinet_config.TELEGRAM_LINK_MAX_AGE - 5), code)
    assert stale.status_code == 401 and "устарели" in stale.json()["detail"]
    assert _link(init_data(), code).status_code == 200


def test_link_needs_a_valid_signature_before_the_code(member):
    code = _code()
    assert _link(init_data(key=OTHER_KEY), code).status_code == 401
    assert _link(init_data(), code).status_code == 200


def test_wrong_codes_from_one_number_stop_at_the_limit(member, monkeypatch):
    monkeypatch.setattr(cabinet_config, "TELEGRAM_LINK_FAILURES_PER_HOUR", 2)
    for _ in range(2):
        assert _link(init_data(), "ABCD-EFGH").status_code == 400
    refused = _link(init_data(), _code())
    assert refused.status_code == 429 and refused.headers.get("Retry-After")


def test_wrong_codes_from_different_numbers_close_the_address(member, monkeypatch):
    # Подбор кода с разных номеров Telegram за одним адресом упирается в лимит адреса.
    monkeypatch.setattr(cabinet_config, "TELEGRAM_LOGIN_FAILURES_PER_IP_HOUR", 3)
    for number in range(3):
        assert _link(init_data(user_id=TG_USER + 10 + number), "ABCD-EFGH", confirm=False).status_code == 400
    refused = _link(init_data(user_id=TG_USER + 20), _code(), confirm=False)
    assert refused.status_code == 429 and refused.headers.get("Retry-After")


def test_link_binds_one_to_one_in_both_directions(member):
    other = repository.create_user(OTHER_EMAIL, PASSWORD, "user")
    admission.admit(int(other["id"]))
    assert _link(init_data(), _code()).status_code == 200
    # Номер уже связан с первой учёткой: вторую к нему не привязать.
    taken = _link(init_data(), _code(OTHER_EMAIL))
    assert taken.status_code == 409 and "другой учёткой" in taken.json()["detail"]
    # Учётка уже связана: новый код ей не выдаётся.
    busy = _site().post("/api/auth/telegram/link-code")
    assert busy.status_code == 409 and "другим Telegram" in busy.json()["detail"]
    assert _sql("SELECT user_id, tg_user_id FROM telegram_links") == [(member["id"], TG_USER)]


def test_revoked_admission_drops_the_pending_code(member):
    code = _code()
    admission.revoke(int(member["id"]))
    assert _link(init_data(), code).status_code == 400
    assert _sql("SELECT count(*) FROM telegram_links")[0][0] == 0


def test_bot_materials_of_the_number_move_to_the_account_on_link(member):
    for message, tg_user in ((1, TG_USER), (2, TG_USER + 5)):
        _sql("INSERT INTO colleague_materials (kind, title, description, verdict, tg_chat_id, tg_message_id,"
             " tg_user_id, tg_author) VALUES ('event', 'Заголовок материала', 'Описание материала коллеги',"
             " 'approved', -100, %s, %s, 'Иван')", (message, tg_user))
    _link(init_data(), _code())
    assert _sql("SELECT tg_message_id, user_id FROM colleague_materials ORDER BY tg_message_id") == [
        (1, member["id"]), (2, None)]


# --- токен в заголовке и закрытие сессий -------------------------------------------------------------------------------


def test_cabinet_token_works_on_any_endpoint_like_the_site_cookie(linked):
    for path in ("/api/signals/summary", "/api/materials/mine", "/api/feed-window", "/api/notifications"):
        assert _client().get(path, headers=_bearer(linked)).status_code == 200, path
        assert _client().get(path).status_code == 401, path


# Обычная точка и та, которую открытая вкладка опрашивает сама: вход у них один.
@pytest.mark.parametrize("path", ["/api/auth/me", "/api/notifications"])
def test_token_kinds_do_not_cross(linked, path):
    site = _client()
    assert site.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD}).status_code == 200
    site_token = site.cookies.get(config.AUTH_COOKIE_NAME)
    assert site.get(path).status_code == 200
    assert _client().get(path, headers=_bearer(site_token)).status_code == 401
    cookie_client = _client()
    cookie_client.cookies.set(config.AUTH_COOKIE_NAME, linked)
    assert cookie_client.get(path).status_code == 401


@pytest.mark.parametrize("path", ["/api/auth/me", "/api/notifications"])
def test_expired_cabinet_token_is_refused(linked, path):
    _sql("UPDATE user_sessions SET expires_at = now() - interval '1 second' WHERE kind = 'cabinet'")
    assert _client().get(path, headers=_bearer(linked)).status_code == 401


def test_revoked_admission_closes_cabinet_sessions(linked, member):
    admission.revoke(int(member["id"]))
    assert _client().get("/api/auth/me", headers=_bearer(linked)).status_code == 401
    assert _login(init_data()).json()["link_required"] is True


def test_admin_password_change_closes_cabinet_sessions_and_unlinks_telegram(linked, member):
    admin = repository.create_user("admin@example.test", PASSWORD, "admin")
    admission.admit(int(admin["id"]))
    client = _client()
    assert client.post("/api/auth/login", json={"email": "admin@example.test", "password": PASSWORD}).status_code == 200
    assert client.patch(f"/api/users/{member['id']}", json={"password": "Zq8!vNb3wLe5"}).status_code == 200
    assert _client().get("/api/auth/me", headers=_bearer(linked)).status_code == 401
    # Номер, связанный до смены пароля, после нового допуска без новой связки не входит.
    admission.admit(int(member["id"]))
    assert _sql("SELECT count(*) FROM telegram_links")[0][0] == 0
    assert _login(init_data()).json()["link_required"] is True


def test_own_password_change_closes_other_sessions_and_unlinks_telegram(isolated_db, telegram_bot):
    # Администратор меняет свой пароль: остальные его сессии закрываются, связанный Telegram отвязывается (к учётке
    # могли привязать чужой Telegram), допуск остаётся; сессия, из которой меняли, работает дальше.
    chief = "chief@example.test"
    admin = repository.create_user(chief, PASSWORD, "admin")
    admission.admit(int(admin["id"]))
    code = _code(chief)
    token = _link(init_data(start_param=_start(code)), code).json()["token"]
    here, elsewhere = _site(chief), _site(chief)
    assert here.patch(f"/api/users/{admin['id']}", json={"password": "Zq8!vNb3wLe5"}).status_code == 200
    assert here.get("/api/auth/me").status_code == 200
    assert elsewhere.get("/api/auth/me").status_code == 401
    assert _client().get("/api/auth/me", headers=_bearer(token)).status_code == 401
    assert _sql("SELECT count(*) FROM telegram_links")[0][0] == 0
    assert admission.is_admitted(int(admin["id"]))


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


def test_cabinet_session_counts_from_the_signature_time(linked):
    # Повтор той же подписи токен не продлевает: срок от времени подписи, а не от входа.
    signed = time.time() - 3000
    body = _login(init_data(auth_date=signed)).json()
    assert body["expires_in"] <= cabinet_config.CABINET_SESSION_HOURS * 3600 - 2990
    left = _sql("SELECT extract(epoch FROM expires_at) FROM user_sessions WHERE session_token = %s", (body["token"],))
    assert abs(float(left[0][0]) - (signed + cabinet_config.CABINET_SESSION_HOURS * 3600)) < 5


def test_answers_never_carry_the_token_in_text_errors(member):
    response = _link(init_data(), "nope-nope")
    assert not re.search(r"[A-Za-z0-9_-]{40,}", response.text)
