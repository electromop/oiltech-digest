"""«Журнал обмена» открыт только учёткам из настройки EXCHANGE_JOURNAL_USER_IDS. Любой другой администратор получает
отказ на каждой точке журнала, каким бы входом и адресом он ни пришёл."""

from __future__ import annotations

from fastapi.testclient import TestClient
import pytest

from oiltech_digest import api, config
from oiltech_digest.db import connection, repository

PASSWORD = "correct-horse-battery"
JOURNAL = "/api/exchange-journal"
# Слова, которые есть только в ответе журнала: в отказе им взяться неоткуда.
JOURNAL_WORDS = ("signing_keys", "packages", "sent_states", "refusals", "not_ready")


def _account(email: str, role: str) -> int:
    user_id = int(repository.create_user(email, PASSWORD, role)["id"])
    with connection.get_connection() as conn:
        conn.execute("UPDATE users SET admitted_at = now() WHERE id = %s", (user_id,))
        conn.commit()
    return user_id


def _site(user_id: int) -> TestClient:
    client = TestClient(api.app, base_url="https://testserver")
    client.cookies.set(config.AUTH_COOKIE_NAME, repository.create_user_session(user_id))
    return client


def _cabinet(user_id: int) -> TestClient:
    token = repository.create_user_session(user_id, kind="cabinet")
    return TestClient(api.app, base_url="https://testserver", headers={"Authorization": f"Bearer {token}"})


def _journal_routes() -> list[tuple[str, str]]:
    return sorted((method, route.path) for route in api.app.routes if route.path.startswith(JOURNAL)
                  for method in route.methods - {"HEAD", "OPTIONS"})


@pytest.fixture()
def people(isolated_db, monkeypatch):
    owner = _account("owner@example.test", "admin")
    other = _account("other@example.test", "admin")
    participant = _account("participant@example.test", "user")
    monkeypatch.setattr(config, "EXCHANGE_JOURNAL_USER_IDS", frozenset({owner}))
    return {"owner": owner, "other": other, "participant": participant}


def test_every_journal_route_refuses_everyone_but_the_listed_account(people):
    routes = _journal_routes()
    assert len(routes) >= 5, routes
    strangers = {"другой администратор": _site(people["other"]), "он же из Telegram": _cabinet(people["other"]),
                 "участник": _site(people["participant"]), "участник из Telegram": _cabinet(people["participant"])}
    owner, guest = _site(people["owner"]), TestClient(api.app, base_url="https://testserver")

    for method, path in routes:
        for who, client in strangers.items():
            response = client.request(method, path, json={} if method == "POST" else None)
            assert response.status_code == 403, (who, method, path, response.text)
            assert not any(word in response.text for word in JOURNAL_WORDS), (who, method, path)
        assert guest.request(method, path).status_code == 401, (method, path)
        assert owner.request(method, path, json={} if method == "POST" else None).status_code not in (401, 403), path

    assert owner.get(JOURNAL).status_code == 200


def test_no_spelling_of_the_address_opens_the_journal(people):
    other = _site(people["other"])
    for address in (f"{JOURNAL}/", f"{JOURNAL}?limit=1", "/api/exchange%2Djournal", "/api/%65xchange-journal",
                    "//api/exchange-journal", "/api//exchange-journal", "/API/exchange-journal", f"{JOURNAL}.json",
                    f"{JOURNAL}/readiness/", f"{JOURNAL};x=1", "/exchange-journal", "/?screen=exchange-journal"):
        for method in ("GET", "HEAD", "OPTIONS", "PUT", "PATCH", "DELETE"):
            response = other.request(method, address)
            assert not any(word in response.text for word in JOURNAL_WORDS), (method, address)
            if "/?screen" not in address:
                assert response.status_code in (403, 404, 405), (method, address, response.status_code)


def test_empty_setting_closes_the_journal_to_everyone(people, monkeypatch):
    monkeypatch.setattr(config, "EXCHANGE_JOURNAL_USER_IDS", frozenset())
    assert _site(people["owner"]).get(JOURNAL).status_code == 403


def test_listed_account_without_admin_role_is_refused(people, monkeypatch):
    monkeypatch.setattr(config, "EXCHANGE_JOURNAL_USER_IDS", frozenset({people["participant"]}))
    assert _site(people["participant"]).get(JOURNAL).status_code == 403


def test_session_tells_the_screen_who_may_open_the_journal(people):
    def told(user_id: int) -> bool:
        return _site(user_id).get("/api/auth/me").json()["user"]["exchange_journal"]

    assert {name: told(user_id) for name, user_id in people.items()} == {
        "owner": True, "other": False, "participant": False}


def test_api_description_is_not_published(people):
    owner = _site(people["owner"])
    for address in ("/openapi.json", "/docs", "/redoc", "/docs/oauth2-redirect"):
        assert owner.get(address).status_code == 404, address


def test_another_admin_cannot_enter_as_the_listed_account(people):
    """Сменить чужой пароль значит войти под чужой учёткой: у учётки из списка это может только она сама."""
    other, owner = _site(people["other"]), _site(people["owner"])
    new = {"password": "another-horse-battery"}

    refused = other.patch(f"/api/users/{people['owner']}", json={**new, "role": "user"})
    assert (refused.status_code, refused.json()["detail"]) == (403, "Пароль этой учётки меняет только её владелец")
    assert repository.get_user_by_id(people["owner"])["role"] == "admin", "отказ не должен менять роль"
    assert owner.get(JOURNAL).status_code == 200, "сессия владельца жива"
    login = TestClient(api.app, base_url="https://testserver").post(
        "/api/auth/login", json={"email": "owner@example.test", "password": new["password"]})
    assert login.status_code == 401

    assert owner.patch(f"/api/users/{people['owner']}", json=new).status_code == 200
    assert other.patch(f"/api/users/{people['participant']}", json=new).status_code == 200
