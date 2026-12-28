"""Боковая панель экрана «Обратная связь»: HTTP API платформы на тестовой базе.

Номер карточки в любом разделе открывает саму карточку и отметку эксперта целиком: видно, есть ли за правилом обратная
связь, даже если карточку уже убрали из лент.
"""

from __future__ import annotations

from tests.digest_user_path_support import issue  # noqa: F401: фикстура
from tests.os_journal_support import business, mark


def opened(person, **params) -> dict:
    response = person.get("/api/feedback-journal/cards", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_a_mark_opens_with_its_card_even_when_the_card_has_left_the_feed(issue):
    admin, colleague = issue["admin"], issue["colleague"]
    shown, gone, copy = (business(issue["a"][key]) for key in ("hi", "mid", "low"))
    first = mark(admin, shown, verdict="strong_signal", reason="Подтверждено испытанием.",
                 comment="В заголовке уточнить коллектор и стадию.")
    second = mark(admin, gone, verdict="reject", reason="Повтор октябрьской новости.")
    mark(admin, copy, verdict="merge_duplicate", duplicate_of_signal_id=shown)
    numbers = [int(one["event_id"]) for one in (first, second)]

    found = opened(admin, marks=",".join(map(str, numbers)), signals=str(copy))

    marks = {one["id"]: one for one in found["marks"]}
    assert [marks[one]["signal_id"] for one in numbers] == [shown, gone]
    assert (marks[numbers[0]]["verdict_label"], marks[numbers[0]]["comment"]) == (
        "Сильный сигнал", "В заголовке уточнить коллектор и стадию.")
    assert marks[numbers[0]]["author"] == "admin@example.test"
    cards = {one["id"]: one for one in found["cards"]}
    assert {number: (card["place"], card["showcase"]) for number, card in cards.items()} == {
        shown: ("shown", "business"), gone: ("removed", "business"), copy: ("merged", "business")}
    assert cards[copy]["merged_into"] == shown and cards[shown]["title"]
    # Участнику почта автора не отдаётся.
    assert {one["author"] for one in opened(colleague, marks=str(numbers[0]))["marks"]} == {None}


def test_the_panel_asks_for_numbers_and_no_more_than_sixty(issue):
    admin = issue["admin"]
    assert opened(admin, marks="999999") == {"marks": [], "cards": []}
    for wrong in ("абв", "1;2", ",".join(["1"] * 61)):
        assert admin.get("/api/feedback-journal/cards", params={"marks": wrong}).status_code == 422
