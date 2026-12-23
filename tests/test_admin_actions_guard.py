"""Опасные действия администратора закрыты на сервере, а не окном на экране: участник их не вызовет, последний
администратор остаётся и при двух запросах разом, чужая страница от имени вошедшего ничего не изменит."""

from __future__ import annotations

import threading

from fastapi.testclient import TestClient
import pytest

from oiltech_digest import api, auth, cli
from oiltech_digest.db import connection, repository

PASSWORD = "correct-horse-battery"

ADMIN_ONLY = (
    ("PUT", "/api/tags", [{"name": "Бурение"}]),
    ("DELETE", "/api/tags/1", None),
    ("PUT", "/api/scoring-criteria", [{"name": "Новизна", "weight": 100}]),
    ("DELETE", "/api/scoring-criteria/1", None),
    ("GET", "/api/users", None),
    ("POST", "/api/users", {"email": "new@example.test", "password": PASSWORD, "role": "admin"}),
    ("PATCH", "/api/users/1", {"role": "admin"}),
    ("DELETE", "/api/users/1", None),
    ("DELETE", "/api/users/1/telegram", None),
    ("POST", "/api/maintenance/cleanup", {"background_job_days": 1}),
)


def _login(email: str, role: str) -> TestClient:
    repository.create_user(email, PASSWORD, role)
    with connection.get_connection() as conn:
        conn.execute("UPDATE users SET admitted_at = now() WHERE email = %s", (email,))
        conn.commit()
    client = TestClient(api.app, base_url="https://testserver")
    response = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return client


def _roles() -> dict[str, str]:
    return {row["email"]: row["role"] for row in repository.list_users()}


def test_participant_cannot_call_admin_actions(isolated_db):
    participant = _login("participant@example.test", "user")
    anonymous = TestClient(api.app, base_url="https://testserver")
    known = {(method, route.path) for route in api.app.routes for method in getattr(route, "methods", None) or ()}

    for method, path, body in ADMIN_ONLY:
        template = path.replace("/users/1", "/users/{user_id}").replace("/tags/1", "/tags/{tag_id}").replace(
            "/scoring-criteria/1", "/scoring-criteria/{criterion_id}")
        assert (method, template) in known, f"маршрута {method} {template} нет: проверка ничего не доказывает"
        assert participant.request(method, path, json=body).status_code == 403, (method, path)
        assert anonymous.request(method, path, json=body).status_code == 401, (method, path)
    assert _roles() == {"participant@example.test": "user"}


def test_last_admin_can_be_neither_demoted_nor_deleted(isolated_db, capsys):
    admin = _login("chief@example.test", "admin")
    [chief] = [row["id"] for row in repository.list_users()]

    response = admin.patch(f"/api/users/{chief}", json={"role": "user"})
    assert (response.status_code, response.json()["detail"]) == (400, "Нельзя снять роль у последнего администратора")
    with pytest.raises(ValueError, match="Нельзя удалить последнего администратора"):
        repository.delete_user(chief)
    with pytest.raises(SystemExit):
        cli.main(["set-role", "--email", "chief@example.test", "--role", "user"])
    assert "Нельзя снять роль" in capsys.readouterr().out
    assert _roles() == {"chief@example.test": "admin"}


@pytest.mark.parametrize("second", [lambda number: repository.set_user_role(number, "user"), repository.delete_user])
def test_two_admins_cannot_drop_each_other_at_once(isolated_db, second):
    """Два запроса разом: оба видели двух администраторов, и не осталось бы ни одного. Второй ждёт первого и считает
    заново."""
    one, two = (int(repository.create_user(email, PASSWORD, "admin")["id"]) for email in ("a@example.test", "b@example.test"))
    outcome: list[str] = []

    def run() -> None:
        try:
            second(two)
            outcome.append("прошёл")
        except ValueError as exc:
            outcome.append(str(exc))

    with connection.get_connection() as conn:
        repository._keep_one_admin(conn, one, "")
        conn.execute("UPDATE users SET role = 'user' WHERE id = %s", (one,))
        other = threading.Thread(target=run)
        other.start()
        other.join(0.5)
        assert other.is_alive(), "второй запрос не дождался первого"
        conn.commit()
    other.join(10)

    assert "последнего администратора" in outcome[0]
    assert _roles() == {"a@example.test": "user", "b@example.test": "admin"}


def test_account_with_documents_is_not_deleted_and_the_reason_is_named(isolated_db):
    admin = _login("chief@example.test", "admin")
    owner = int(repository.create_user("owner@example.test", PASSWORD, "user")["id"])
    with connection.get_connection() as conn:
        columns = {row[0] for row in conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'documents'"
            " AND table_schema = current_schema() AND is_nullable = 'NO' AND column_default IS NULL"
            " AND is_identity = 'NO'").fetchall()}
        values = {column: "x" for column in columns} | {"owner_user_id": owner}
        for column, data_type in conn.execute(
                "SELECT column_name, data_type FROM information_schema.columns WHERE table_name = 'documents'"
                " AND table_schema = current_schema()").fetchall():
            if column in values and column != "owner_user_id" and data_type in ("bigint", "integer"):
                values[column] = 1
        conn.execute(f"INSERT INTO documents ({', '.join(values)}) VALUES ({', '.join(['%s'] * len(values))})",
                     tuple(values.values()))
        conn.commit()

    response = admin.delete(f"/api/users/{owner}")

    assert response.status_code == 400
    assert "загруженные документы" in response.json()["detail"]
    assert "owner@example.test" in _roles()


@pytest.mark.parametrize("days", [0, -1, 3651, 10**12])
def test_cleanup_refuses_a_term_the_database_cannot_count(isolated_db, days):
    admin = _login("chief@example.test", "admin")

    for field in ("background_job_days", "export_job_days"):
        response = admin.post("/api/maintenance/cleanup", json={field: days})
        assert response.status_code == 400
        assert response.json()["detail"] == "Срок хранения это целое число дней от 1 до 3650"


def test_page_of_another_site_changes_nothing_for_the_signed_in(isolated_db):
    """Второй слой к SameSite: браузер сам пишет в запросе, с какого сайта он пришёл."""
    admin = _login("chief@example.test", "admin")
    repository.save_tags([{"name": "Бурение", "keywords_json": ["долото"]}])
    [tag] = repository.list_enabled_tags()
    foreign = {"Sec-Fetch-Site": "cross-site"}

    assert admin.delete(f"/api/tags/{tag['id']}", headers=foreign).status_code == 403
    assert admin.post("/api/maintenance/cleanup", json={}, headers=foreign).status_code == 403
    assert [row["name"] for row in repository.list_enabled_tags()] == ["Бурение"]
    # Чтение и свои запросы сайта, в том числе без заголовка (бот, воркеры, старый браузер), проходят.
    assert admin.get("/api/tags", headers=foreign).status_code == 200
    for own in ({"Sec-Fetch-Site": "same-origin"}, {}):
        assert admin.post("/api/maintenance/cleanup", json={}, headers=own).status_code == 200


def test_password_rules_accept_the_test_password():
    assert auth.password_problem(PASSWORD, "chief@example.test") is None
