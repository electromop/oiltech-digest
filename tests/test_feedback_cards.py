"""Боковая панель экрана «Обратная связь»: HTTP API платформы на тестовой базе.

Номер карточки в любом разделе открывает саму карточку и отметку эксперта целиком: видно, есть ли за правилом обратная
связь, даже если карточку уже убрали из лент.
"""

from __future__ import annotations

from tests.digest_user_path_support import issue  # noqa: F401: фикстура
from tests.digest_user_path_support import set_card
from tests.expert_rules_support import checked, proposal
from tests.os_journal_support import business, decision, mark, settings, waiting


def opened(person, **params) -> dict:
    response = person.get("/api/feedback-journal/cards", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_a_mark_opens_with_its_card_even_when_the_card_has_left_the_feed(issue):
    admin, colleague = issue["admin"], issue["colleague"]
    settings(admin, tab_visible_to="all")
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


def test_a_participant_opens_only_what_the_feeds_show(issue):
    """Раздел может быть открыт участникам: убранная и отклонённая карточка и отметка на ней остаются у администратора."""
    admin, colleague = issue["admin"], issue["colleague"]
    settings(admin, tab_visible_to="all")
    shown, gone, rejected = (business(issue["a"][key]) for key in ("hi", "mid", "low"))
    kept = mark(admin, shown, verdict="strong_signal", reason="Подтверждено испытанием.")["event_id"]
    lost = mark(admin, gone, verdict="reject", reason="Повтор октябрьской новости.")["event_id"]
    set_card(rejected, otbor_decision="reject", reject_reason="oil_gas_no_link")
    rule = proposal("otbor", "decision", "Повторы не брать.", event_ids=(int(kept), int(lost)), quote="Повтор")
    checked(rule, "otbor", flow={"total": 50, "changed": 1, "sample_pct": 2.0, "pct": 2.0, "moves": [], "discrepancies": [
        {"key": f"flow:{gone}", "signal_id": gone, "label": "Повтор новости", "before": "брать", "after": "не брать"}]})
    everything = {"marks": f"{kept},{lost}", "signals": f"{shown},{gone},{rejected}"}
    assert len(opened(admin, **everything)["marks"]) == 2 and len(opened(admin, **everything)["cards"]) == 3

    found = opened(colleague, **everything)

    assert ([one["id"] for one in found["marks"]], [one["id"] for one in found["cards"]]) == ([kept], [shown])
    of_admin, of_colleague = waiting(admin), waiting(colleague)
    assert [one["signal_id"] for one in decision(admin, f"rule:{rule}")["basis"]] == [gone, shown]
    assert [one["signal_id"] for one in decision(colleague, f"rule:{rule}")["basis"]] == [shown]
    [seen], [hidden] = of_admin["checks"].values(), of_colleague["checks"].values()
    assert len(seen["flow"]["discrepancies"]) == 1 and hidden["flow"]["discrepancies"] == []
    assert hidden["flow"]["changed"] == 1
