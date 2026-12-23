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
            "negative_keywords_json", "enabled", "sort_order")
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
