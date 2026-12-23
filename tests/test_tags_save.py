"""Экран «Теги»: повтор имени не стирает ключевые слова. Удаление направления его только выключает, и новое направление
с тем же именем ложилось поверх прежнего с пустыми словами; так же терялись слова действующего, если рядом добавить
второе с его именем."""

from __future__ import annotations

from fastapi.testclient import TestClient
import pytest

from oiltech_digest import api
from oiltech_digest.db import connection, repository

DRILLING = {"name": "Бурение", "name_en": "Drilling", "description": "Проводка скважин",
            "keywords_json": ["бурение", "долото"], "keywords_en_json": ["drilling"],
            "negative_keywords_json": ["вакансия"], "enabled": True, "sort_order": 10}
WATER = {"name": "Вода", "keywords_json": ["водоподготовка"], "enabled": True, "sort_order": 20}


def _blank(name: str, parent: str | None = None) -> dict:
    """Строка, как её шлёт экран для только что добавленного тега: номера нет, поля пустые."""
    return {"id": None, "parent_name": parent, "name": name, "name_en": "", "description": "", "keywords_json": [],
            "keywords_en_json": [], "negative_keywords_json": [], "enabled": True, "sort_order": 30}


def _screen() -> list[dict]:
    """Что лежит на экране после загрузки: действующие теги с номерами."""
    keys = ("id", "parent_name", "parent_id", "name", "name_en", "description", "keywords_json", "keywords_en_json",
            "negative_keywords_json", "enabled", "sort_order", "updated_at")
    return [{key: tag[key] for key in keys} for tag in repository.list_enabled_tags()]


def _tag(name: str) -> dict:
    with connection.get_connection() as conn:
        row = conn.execute("SELECT id, enabled, name_en, description, keywords_json, keywords_en_json,"
                           " negative_keywords_json FROM tags WHERE name = %s", (name,)).fetchone()
    return dict(zip(("id", "enabled", "name_en", "description", "ru", "en", "stop"), row))


def test_deleted_direction_added_again_comes_back_with_its_words(isolated_db):
    repository.save_tags([DRILLING, WATER])
    before = _tag("Бурение")
    repository.delete_tag(before["id"])

    repository.save_tags([*_screen(), _blank("Бурение")])

    assert _tag("Бурение") == before


def test_words_typed_into_the_returned_direction_are_added_to_the_stored_ones(isolated_db):
    repository.save_tags([DRILLING, WATER])
    repository.delete_tag(_tag("Бурение")["id"])

    repository.save_tags([*_screen(), {**_blank("Бурение"), "description": "Новое описание",
                                       "keywords_json": ["турбобур", "долото"]}])

    tag = _tag("Бурение")
    assert tag["ru"] == ["бурение", "долото", "турбобур"]
    assert (tag["en"], tag["stop"], tag["name_en"]) == (["drilling"], ["вакансия"], "Drilling")
    assert tag["description"] == "Новое описание"


@pytest.fixture()
def admin(isolated_db):
    api.app.dependency_overrides[api.require_admin] = lambda: {"id": 1, "email": "a@example.com", "role": "admin"}
    api.app.dependency_overrides[api.require_user] = lambda: {"id": 1, "email": "a@example.com", "role": "admin"}
    yield TestClient(api.app)
    api.app.dependency_overrides.clear()


@pytest.mark.parametrize("typed", ["бурение", " Бурение  "])
def test_deleted_direction_is_found_whatever_the_case_and_spaces_and_keeps_its_name(isolated_db, typed):
    """Карточки подписаны прежним именем: вернулось бы другое написание, тема к ним не вернулась бы."""
    repository.save_tags([DRILLING, WATER])
    before = _tag("Бурение")
    repository.delete_tag(before["id"])

    repository.save_tags([*_screen(), _blank(typed), _blank("Долота", typed)])

    assert _tag("Бурение") == before
    with connection.get_connection() as conn:
        assert conn.execute("SELECT parent_id FROM tags WHERE name = 'Долота'").fetchone() == (before["id"],)


def test_deleted_subtag_added_again_comes_back_with_its_words(isolated_db):
    repository.save_tags([DRILLING, WATER, {**_blank("Реагенты", "Бурение"), "keywords_json": ["барит"]}])
    before = _tag("Реагенты")
    repository.delete_tag(before["id"])

    repository.save_tags([*_screen(), _blank("Реагенты", "Бурение")])

    assert _tag("Реагенты") == before


def test_renaming_into_the_name_of_a_deleted_direction_is_refused_in_words(admin):
    """Имя держит и выключенная строка: раньше человек видел ошибку сервера."""
    repository.save_tags([DRILLING, WATER, {**WATER, "name": "Новое направление"}])
    repository.delete_tag(_tag("Бурение")["id"])
    screen = admin.get("/api/tags").json()
    next(tag for tag in screen if tag["name"] == "Новое направление")["name"] = "Бурение"
    next(tag for tag in screen if tag["name"] == "Вода")["keywords_json"] = ["очистка"]

    response = admin.put("/api/tags", json=screen)

    assert response.status_code == 400
    assert "Имя «Бурение» уже занято" in response.json()["detail"]
    assert _tag("Вода")["ru"] == ["водоподготовка"], "отказ отменяет и остальные правки экрана"


def test_stale_page_neither_returns_the_deleted_nor_wipes_new_words(admin):
    """Две вкладки: в первой направление удалили, а другому вписали слова. «Сохранить» во второй отменило бы и то и другое."""
    repository.save_tags([DRILLING, WATER])
    stale = admin.get("/api/tags").json()
    drilling = next(tag for tag in stale if tag["name"] == "Бурение")
    assert admin.delete(f"/api/tags/{drilling['id']}", params={"seen": drilling["updated_at"]}).status_code == 200
    fresh = admin.get("/api/tags").json()
    fresh[0]["keywords_json"] = ["водоподготовка", "опреснение"]
    assert admin.put("/api/tags", json=fresh).status_code == 200

    only_water = [tag for tag in stale if tag["name"] == "Вода"]
    for page in (stale, only_water):
        response = admin.put("/api/tags", json=page)
        assert response.status_code == 400
        assert "Список тегов изменили" in response.json()["detail"]
    assert _tag("Бурение")["enabled"] is False
    assert _tag("Вода")["ru"] == ["водоподготовка", "опреснение"]


def test_direction_changed_while_the_question_was_open_is_not_deleted(admin):
    """Окно спросило об одном направлении, а другой администратор успел дать ему подтег: удалилось бы и то, чего в
    вопросе не было."""
    repository.save_tags([DRILLING, WATER])
    seen = next(tag for tag in admin.get("/api/tags").json() if tag["name"] == "Бурение")
    repository.save_tags([*_screen(), _blank("Долота", "Бурение")])

    response = admin.delete(f"/api/tags/{seen['id']}", params={"seen": seen["updated_at"]})

    assert response.status_code == 400
    assert "Список тегов изменили" in response.json()["detail"]
    assert (_tag("Бурение")["enabled"], _tag("Долота")["enabled"]) == (True, True)


@pytest.mark.parametrize("twin", ["Бурение", "  бурение "])
def test_second_direction_with_the_same_name_is_refused_and_nothing_changes(isolated_db, twin):
    repository.save_tags([DRILLING, WATER])
    before = _tag("Бурение")
    api.app.dependency_overrides[api.require_admin] = lambda: {"id": 1, "email": "a@example.com", "role": "admin"}
    try:
        response = TestClient(api.app).put("/api/tags", json=[*_screen(), _blank(twin)])
    finally:
        api.app.dependency_overrides.clear()

    assert response.status_code == 400
    assert "есть в списке дважды" in response.json()["detail"]
    assert _tag("Бурение") == before
    with connection.get_connection() as conn:
        assert conn.execute("SELECT count(*) FROM tags WHERE enabled").fetchone()[0] == 2


def test_words_removed_on_the_screen_are_removed(isolated_db):
    """Действующий тег экран шлёт с номером: снятое слово снимается, прежние слова сами не возвращаются."""
    repository.save_tags([DRILLING, WATER])
    screen = _screen()
    next(tag for tag in screen if tag["name"] == "Бурение")["keywords_json"] = ["долото"]

    repository.save_tags(screen)

    assert _tag("Бурение")["ru"] == ["долото"]


def test_same_subtag_name_under_two_directions_is_allowed(isolated_db):
    repository.save_tags([DRILLING, WATER, {**_blank("Реагенты", "Бурение"), "keywords_json": ["барит"]},
                          {**_blank("Реагенты", "Вода"), "keywords_json": ["коагулянт"]}])

    with connection.get_connection() as conn:
        rows = conn.execute("SELECT p.name, c.keywords_json FROM tags c JOIN tags p ON p.id = c.parent_id"
                            " WHERE c.name = 'Реагенты' ORDER BY p.name").fetchall()
    assert rows == [("Бурение", ["барит"]), ("Вода", ["коагулянт"])]
