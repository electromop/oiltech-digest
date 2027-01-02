"""Уведомление «Решение по вашему материалу»: команда шага и точка списка на тестовой базе."""

from __future__ import annotations

import json

import pytest

from oiltech_digest.db import otbor_store
from tests.notifications_support import bell, issue, sql  # noqa: F401: фикстуры


@pytest.fixture(autouse=True)
def launched(bell):  # noqa: F811: фикстура
    """Колокольчик запущен и уже прошёл первый шаг: прежние итоги запомнены."""
    bell.since("2026-09-20")
    bell.at(2026, 9, 21, 12)
    bell.step()


def send(person, title: str = "Буровой подрядчик сменил владельца") -> int:
    """Материал из формы кабинета; номер."""
    material = {"kind": "event", "title": title, "description": "Сделка закрыта, новый владелец расширит флот.",
                "companies": [], "verdict": "approved"}
    response = person.post("/api/materials", data={"material": json.dumps(material)})
    assert response.status_code == 200, response.text
    return int(response.json()["material"]["id"])


def decide(material: int, outcome: str, value: str | None = None) -> None:
    """Итог «Отбора» по материалу: accept с категорией, reject с причиной, failed."""
    columns = {"accept": ("accept", value, None, None), "reject": ("reject", "business", value, None),
               "failed": (None, None, None, otbor_store.FAILURE_INVALID)}[outcome]
    sql("UPDATE signals SET otbor_decision = %s, signal_category = %s, reject_reason = %s, otbor_failure = %s"
        " WHERE id = (SELECT signal_id FROM colleague_materials WHERE id = %s)", (*columns, material))


@pytest.mark.parametrize("outcome, title, text", ids=["radar", "business", "other", "reject", "failed"], argvalues=[
    (("accept", "technology"), "Ваш материал взят в технологический радар", "«Буровой подрядчик сменил владельца»."),
    (("accept", "business"), "Ваш материал взят в бизнес-ленту", "«Буровой подрядчик сменил владельца»."),
    (("accept", "other"), "Ваш материал взят на платформу",
     "«Буровой подрядчик сменил владельца». Он в разделе «Другое», в ленты такие не идут."),
    (("reject", "old_event"), "Ваш материал не взят",
     "«Буровой подрядчик сменил владельца». Причина отказа «Старое событие»."),
    (("failed",), "По вашему материалу решения нет",
     "«Буровой подрядчик сменил владельца». «Отбор» не ответил, материал сохранён на платформе."),
])
def test_the_author_learns_the_decision(bell, outcome, title, text):
    number = send(bell.colleague)
    assert "решения по материалам 0" in bell.step()
    decide(number, *outcome)
    bell.at(2026, 9, 22, 15, 5)
    assert "решения по материалам 1" in bell.step()

    row = bell.colleague.row("material")
    assert (row["title"], row["text"], row["state"]) == (title, text, "new")
    assert row["at"] == "2026-09-22T15:05:00+03:00"
    assert row["action"] == {"label": "Открыть материал", "url": f"?screen=colleague-materials&material={number}", "phone": True}
    assert bell.admin.bell()["items"] == [] and bell.analyst.bell()["items"] == []
    assert "решения по материалам 0" in bell.step()


def test_a_long_title_does_not_hide_the_reason(bell):
    """Название сокращается по целому слову, причина отказа видна вся."""
    decide(send(bell.colleague, "Испытание погружного насоса " * 6), "reject", "old_event")
    bell.step()
    assert bell.colleague.row("material")["text"] == (
        "«Испытание погружного насоса Испытание погружного насоса Испытание погружного…»."
        " Причина отказа «Старое событие».")


def test_each_material_has_its_own_row(bell):
    for title in ("Испытание насоса", "Контракт на бурение"):
        decide(send(bell.colleague, title), "accept", "technology")
    assert "решения по материалам 2" in bell.step()
    assert {row["text"] for row in bell.colleague.rows("material")} == {"«Испытание насоса».", "«Контракт на бурение»."}


def test_taken_rejected_and_taken_again_shows_the_last_decision(bell):
    number = send(bell.colleague)
    for day, outcome, title in ((22, ("accept", "business"), "Ваш материал взят в бизнес-ленту"),
                                (23, ("reject", "old_event"), "Ваш материал не взят"),
                                (24, ("accept", "business"), "Ваш материал взят в бизнес-ленту")):
        decide(number, *outcome)
        bell.at(2026, 9, day, 12)
        assert "решения по материалам 1" in bell.step()
        row = bell.colleague.row("material")
        assert (row["title"], row["at"][:10], row["state"]) == (title, f"2026-09-{day}", "new")
        bell.colleague.act("seen", [row["id"]])


def test_delivery_by_the_bot_does_not_matter(bell):
    number = send(bell.colleague)
    decide(number, "accept", "technology")
    sql("UPDATE colleague_materials SET notified_outcome = 'accept:technology', notified_at = now() WHERE id = %s", (number,))
    assert "решения по материалам 1" in bell.step()


def test_silent_material_gives_nothing(bell):
    number = send(bell.colleague)
    sql("UPDATE colleague_materials SET notified_outcome = 'silent' WHERE id = %s", (number,))
    decide(number, "accept", "technology")
    assert "решения по материалам 0" in bell.step()
    assert bell.colleague.bell()["items"] == []


def test_removed_by_people_gives_nothing_and_comes_back_with_the_card(bell):
    number = send(bell.colleague)
    decide(number, "accept", "technology")
    bell.step()
    of_signal = "WHERE id = (SELECT signal_id FROM colleague_materials WHERE id = %s)"
    sql(f"UPDATE signals SET human_removal = '{{\"reason\": \"шум\"}}' {of_signal}", (number,))
    assert "решения по материалам 0" in bell.step()
    assert bell.colleague.bell()["items"] == []
    sql(f"UPDATE signals SET human_removal = NULL {of_signal}", (number,))
    assert "решения по материалам 0" in bell.step()
    assert bell.colleague.row("material")["title"] == "Ваш материал взят в технологический радар"


@pytest.mark.parametrize("gone", ["human_removal = '{}'", "archived_at = now()"], ids=["removed", "archived"])
def test_the_card_taken_away_after_the_merge_gives_nothing(bell, gone):
    """Карточку материала склеили с более ранней, и её убрали люди или сняли с платформы: в «Материалах» он убран."""
    number, main = send(bell.colleague), bell.signals["sep"]
    decide(number, "accept", "technology")
    bell.step()
    sql("UPDATE signals SET merged_into_signal_id = %s WHERE id = (SELECT signal_id FROM colleague_materials WHERE id = %s)",
        (main, number))
    assert len(bell.colleague.rows("material")) == 1
    sql(f"UPDATE signals SET {gone} WHERE id = %s", (main,))
    assert bell.colleague.rows("material") == []


def test_deleted_material_leaves_no_row(bell):
    number = send(bell.colleague)
    decide(number, "accept", "technology")
    bell.step()
    assert bell.admin.client.delete(f"/api/materials/{number}").status_code == 200
    assert bell.colleague.bell()["items"] == []


def test_markup_in_the_title_is_plain_text(bell):
    decide(send(bell.colleague, "<img src=x onerror=alert(1)> новый буровой станок"), "accept", "technology")
    bell.step()
    assert bell.colleague.row("material")["text"] == "«<img src=x onerror=alert(1)> новый буровой станок»."


def test_author_without_admission_gets_nothing_even_later(bell):
    number = send(bell.colleague)
    sql("UPDATE users SET admitted_at = NULL WHERE id = %s", (bell.colleague.id,))
    decide(number, "accept", "technology")
    assert "решения по материалам 0" in bell.step()
    sql("UPDATE users SET admitted_at = now() WHERE id = %s", (bell.colleague.id,))
    assert "решения по материалам 0" in bell.step()


def test_decisions_before_the_launch_are_remembered_without_rows(bell):
    """Первый шаг после запуска запоминает итоги, которые уже были; новый итог по тому же материалу уже событие."""
    number = send(bell.colleague)
    decide(number, "accept", "technology")
    bell.since("2026-09-25")
    bell.at(2026, 9, 24, 12)
    bell.step()
    bell.at(2026, 9, 25, 12)
    assert "решения по материалам 0" in bell.step()
    decide(number, "reject", "old_event")
    assert "решения по материалам 1" in bell.step()
    assert bell.colleague.row("material")["title"] == "Ваш материал не взят"
