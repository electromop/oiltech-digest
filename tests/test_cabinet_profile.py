"""Учётка: имя, общество из списка администратора, тема; автор на сайте именем, без имени почтой."""

import pytest
from fastapi.testclient import TestClient

from oiltech_digest import admission, api
from oiltech_digest.db import profile_store, repository
from tests.digest_user_path_support import issue  # noqa: F401: фикстура
from tests.os_journal_support import business, cards, mark
from tests.test_admission import _sql

PASSWORD = "Kx7#pLm2qRt9"


def _signed_in(email, role="user"):
    user = repository.create_user(email, PASSWORD, role)
    admission.admit(int(user["id"]))
    client = TestClient(api.app)
    assert client.post("/api/auth/login", json={"email": email, "password": PASSWORD}).status_code == 200
    return client, user


@pytest.fixture()
def member(isolated_db):
    return _signed_in("member@example.test")


@pytest.fixture()
def admin(isolated_db):
    return _signed_in("chief@example.test", "admin")


def test_name_society_and_theme_are_saved_and_returned_by_the_session(member, admin):
    admin_client, _ = admin
    society = admin_client.post("/api/societies", json={"name": "  Сервисное   общество  "}).json()["society"]
    assert society["name"] == "Сервисное общество"
    client, _ = member
    saved = client.put("/api/profile", json={"display_name": " Анна  Котова ", "society_id": society["id"],
                                             "theme": "dark"}).json()["profile"]
    assert (saved["display_name"], saved["society"], saved["theme"]) == ("Анна Котова", "Сервисное общество", "dark")
    me = client.get("/api/auth/me").json()["user"]
    assert (me["display_name"], me["society_id"], me["theme"]) == ("Анна Котова", society["id"], "dark")
    assert client.get("/api/profile").json()["societies"] == [{"id": society["id"], "name": "Сервисное общество"}]


@pytest.mark.parametrize("patch, word", [
    ({"theme": "neon"}, "Тема"),
    ({"society_id": 999999}, "не из списка"),
    ({"display_name": "x" * 81}, "не длиннее 80"),
    ({"display_name": "<b>Иван</b>"}, "< и >"),
    ({"display_name": "Иван‮навИ"}, "видимые"),
    ({"display_name": "expert@example.test"}, "без знака @"),
])
def test_wrong_profile_values_are_refused(member, patch, word):
    client, _ = member
    response = client.put("/api/profile", json=patch)
    assert response.status_code == 422 and word in response.json()["detail"]


def test_device_time_zone_is_saved_and_returned_by_the_session(member):
    client, _ = member
    assert client.get("/api/auth/me").json()["user"]["timezone"] == "Europe/Moscow"
    saved = client.put("/api/profile", json={"timezone": "Asia/Novosibirsk"}).json()["profile"]
    assert saved["timezone"] == "Asia/Novosibirsk"
    assert client.get("/api/auth/me").json()["user"]["timezone"] == "Asia/Novosibirsk"


@pytest.mark.parametrize("zone", ["Mars/Olympus", "../../etc/passwd", "/etc/localtime", "Europe/" + "x" * 70, ""])
def test_unknown_time_zone_is_refused(member, zone):
    client, _ = member
    response = client.put("/api/profile", json={"timezone": zone})
    assert response.status_code == 422 and "часовой пояс" in response.json()["detail"].lower()
    assert client.get("/api/auth/me").json()["user"]["timezone"] == "Europe/Moscow"


def test_session_gives_the_signal_channel_link_only_when_it_is_set(member, monkeypatch):
    from oiltech_digest import cabinet_config

    client, _ = member
    monkeypatch.setattr(cabinet_config, "SIGNAL_CHANNEL_URL", "")
    assert client.get("/api/auth/me").json()["user"]["signal_channel_url"] is None
    monkeypatch.setattr(cabinet_config, "SIGNAL_CHANNEL_URL", "https://t.me/+AbCdEf123")
    assert client.get("/api/auth/me").json()["user"]["signal_channel_url"] == "https://t.me/+AbCdEf123"
    monkeypatch.setattr(cabinet_config, "SIGNAL_CHANNEL_URL", "javascript:alert(1)")
    assert client.get("/api/auth/me").json()["user"]["signal_channel_url"] is None


def test_empty_name_clears_it_and_society_can_be_removed(member, admin):
    admin_client, _ = admin
    society = admin_client.post("/api/societies", json={"name": "Общество Север"}).json()["society"]
    client, _ = member
    client.put("/api/profile", json={"display_name": "Иван", "society_id": society["id"]})
    cleared = client.put("/api/profile", json={"display_name": "   ", "society_id": None}).json()["profile"]
    assert cleared["display_name"] is None and cleared["society_id"] is None


def test_name_cannot_copy_another_accounts_name_or_email(member, admin):
    admin_client, _ = admin
    assert admin_client.put("/api/profile", json={"display_name": "Мария Эксперт"}).status_code == 200
    client, _ = member
    for name in ("мария  эксперт", "Мария Эксперт"):
        refused = client.put("/api/profile", json={"display_name": name})
        assert refused.status_code == 422 and "другой учётки" in refused.json()["detail"]
    # Своё же имя можно сохранить снова.
    assert admin_client.put("/api/profile", json={"display_name": "Мария Эксперт"}).status_code == 200


def test_name_with_lookalike_letters_or_another_case_is_still_taken(member, admin):
    # Латинские буквы, похожие на русские, и регистр правило не обходят; сравнение не зависит от локали базы.
    admin_client, _ = admin
    assert admin_client.put("/api/profile", json={"display_name": "Мария Эксперт"}).status_code == 200
    client, _ = member
    for name in ("М\u0061рия Эксперт", "МАРИЯ ЭКСПЕРТ", "\u004d\u0061\u0070ия Э\u006bсперт"):
        refused = client.put("/api/profile", json={"display_name": name})
        assert refused.status_code == 422 and "другой учётки" in refused.json()["detail"], name
    assert client.put("/api/profile", json={"display_name": "Мария Экспертова"}).status_code == 200


def test_participant_cannot_edit_or_read_the_societies_list(member):
    client, _ = member
    assert client.post("/api/societies", json={"name": "Своё общество"}).status_code == 403
    # Число людей в обществах видит только администратор; список для выбора приходит в /api/profile.
    assert client.get("/api/societies").status_code == 403
    assert "societies" in client.get("/api/profile").json()


def test_admin_keeps_the_list_one_name_once_and_removal_clears_members(member, admin):
    admin_client, _ = admin
    first = admin_client.post("/api/societies", json={"name": "Общество Юг"}).json()["society"]
    assert admin_client.post("/api/societies", json={"name": "Общество Юг"}).status_code == 409
    renamed = admin_client.patch(f"/api/societies/{first['id']}", json={"name": "Общество Юго-Запад"}).json()
    assert renamed["society"]["name"] == "Общество Юго-Запад"
    client, user = member
    client.put("/api/profile", json={"society_id": first["id"]})
    assert admin_client.delete(f"/api/societies/{first['id']}").status_code == 200
    assert _sql("SELECT society_id FROM users WHERE id = %s", (user["id"],)) == [(None,)]
    assert admin_client.delete(f"/api/societies/{first['id']}").status_code == 404


def test_users_screen_shows_name_society_and_telegram_link(member, admin):
    admin_client, _ = admin
    client, user = member
    society = admin_client.post("/api/societies", json={"name": "Общество Восток"}).json()["society"]
    client.put("/api/profile", json={"display_name": "Пётр", "society_id": society["id"]})
    _sql("INSERT INTO telegram_links (user_id, tg_user_id) VALUES (%s, 555)", (user["id"],))
    row = next(item for item in admin_client.get("/api/users").json()["users"] if item["id"] == user["id"])
    assert (row["display_name"], row["society"], row["telegram_linked"]) == ("Пётр", "Общество Восток", True)


def test_feedback_author_is_the_name_and_the_email_without_a_name(issue):
    colleague = issue["colleague"]
    feed = business(issue["a"]["hi"])
    mark(colleague, feed, verdict="approved")

    def author():
        return cards(colleague)[feed]["feedback_blocks"][0]["author"]

    assert author() == "colleague@example.test"
    assert colleague.put("/api/profile", json={"display_name": "Мария"}).status_code == 200
    assert author() == "Мария"
    # Почта рядом с именем только администратору: участнику её не отдают.
    assert "author_email" not in cards(colleague)[feed]["feedback_blocks"][0]
    assert cards(issue["admin"])[feed]["feedback_blocks"][0]["author_email"] == "colleague@example.test"


def test_admin_screens_sign_with_the_name_and_the_email(member, admin):
    _, chief = admin
    _sql("UPDATE users SET display_name = 'Мария' WHERE id = %s", (chief["id"],))
    rows = _sql(f"SELECT u.email, {profile_store.admin_author_sql('u')} FROM users u ORDER BY u.id")
    assert dict(rows) == {"member@example.test": "member@example.test", "chief@example.test": "Мария (chief@example.test)"}


def test_the_mark_in_the_feedback_panel_is_signed_with_the_name_and_the_email(issue):
    colleague = issue["colleague"]
    feed = business(issue["a"]["hi"])
    assert colleague.put("/api/profile", json={"display_name": "Мария"}).status_code == 200
    event_id = mark(colleague, feed, verdict="approved")["event_id"]
    panel = issue["admin"].get("/api/feedback-journal/cards", params={"marks": str(event_id)}).json()
    assert [one["author"] for one in panel["marks"]] == ["Мария (colleague@example.test)"]


def test_public_name_never_gives_an_email():
    assert profile_store.public_name("  Анна  ") == "Анна"
    assert profile_store.public_name(None) == "коллега"
    assert profile_store.public_name("") == "коллега"
