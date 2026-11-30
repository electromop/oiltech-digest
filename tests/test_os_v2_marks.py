"""ОС v2, шов 1: HTTP API платформы на тестовой базе.

Поле формы ОС в отметке администратора задаёт действие, и оно ложится на эту карточку сразу, с отменой из журнала:
«Не релевантно» и «Низкая ценность / шум» убирают в «Убрано людьми», «Дубль» с номером склеивает с раньше поступившей
карточкой (с выбранной «в дайджест», если она одна из двух), поле «Атрибуты сигнала» меняет атрибут с отметкой «человек»,
смена стадии или даты события ставит пересчёт баллов. Отметка участника карточку не меняет. Карточку выпуска закрытого
месяца не меняет ни один путь, журнал называет причину.

Часы окна ленты заморожены на 29.09 12:00 МСК (фикстура issue): сентябрь открыт, август в архиве.
"""

from __future__ import annotations

import json

from oiltech_digest import cli, feed_window
from tests.digest_user_path_support import issue  # noqa: F401: фикстура
from tests.digest_user_path_support import msk, set_card
from tests.os_journal_support import business, cards, journal
from tests.os_v2_support import applied_entry, jobs, mark, marks_contour  # noqa: F401: фикстура
from tests.otbor_support import contour  # noqa: F401: фикстура


def _removed(person) -> dict[int, dict]:
    response = person.get("/api/signals", params={"limit": 200, "section": "all"})
    assert response.status_code == 200, response.text
    return {row["id"]: row for row in response.json()}


def _undo(person, action_id: int, change: int | None = None):
    return person.post(f"/api/feedback-journal/actions/{action_id}/undo",
                       json={} if change is None else {"change": change})


def test_admin_noise_removes_the_card_to_removed_by_people_with_its_reason_and_a_participant_noise_changes_nothing(
        issue, marks_contour):
    admin, colleague, a = issue["admin"], issue["colleague"], issue["a"]
    signal_id = business(a["hi"])

    by_colleague = mark(colleague, signal_id, verdict="reject", reason="Без новой ценности")
    assert ("removed" in by_colleague, signal_id in cards(admin)) == (False, True)

    saved = mark(admin, signal_id, verdict="reject", reason="Рядовой контракт")

    assert saved["removed"] is True
    assert signal_id not in cards(colleague)
    # Автор: почта сессии (у подставной сессии теста своя), за ней вид причины и обоснование.
    reason = _removed(admin)[signal_id]["section_reason"]
    assert (reason.startswith("Люди → Убрано людьми: "), reason.endswith(": шум: Рядовой контракт")) == (True, True)
    row = applied_entry(admin, signal_id)
    # Строка несёт всё, что рисует экран: путь у неё пустой (его заменяет строка итога), а не пропущен.
    assert (row["result"], row["path"], row["status_label"]) == ("Убрано (шум)", [], "применено")


def test_noise_and_not_relevant_do_not_remove_a_card_chosen_for_the_issue_and_say_why(issue, marks_contour):
    admin, analyst, a = issue["admin"], issue["analyst"], issue["a"]
    signal_id = business(a["hi"])
    analyst.mark(a["hi"])

    for verdict in ("reject", "wrong_domain"):
        saved = mark(admin, signal_id, verdict=verdict)
        assert saved["removed"] is False
        assert "выбрана «в дайджест»" in saved["remove_refused"]
    assert signal_id in cards(analyst)
    row = applied_entry(admin, signal_id)
    assert row["status"] == "refused"
    assert row["refused"][0]["reason"].startswith("карточка выбрана «в дайджест»")


def test_admin_duplicate_glues_the_later_card_into_the_one_that_arrived_earlier_whichever_carries_the_mark(
        issue, marks_contour):
    admin, analyst, a = issue["admin"], issue["analyst"], issue["a"]
    early, late, latest = business(a["hi"]), business(a["mid"]), business(a["low"])

    # Отметка на раньше поступившей, номер поздней: поздняя уходит в неё.
    saved = mark(admin, early, verdict="merge_duplicate", duplicate_of_signal_id=late)
    assert (saved["merged"], saved["merged_into"], saved["merged_signal"]) == (True, early, late)
    # Отметка на поздней, номер раньше поступившей: так же.
    saved = mark(admin, latest, verdict="merge_duplicate", duplicate_of_signal_id=early)
    assert (saved["merged_into"], saved["merged_signal"]) == (early, latest)

    shown = cards(analyst)
    assert (early in shown, late in shown, latest in shown, shown[early]["merged_count"]) == (True, False, False, 2)


def test_admin_duplicate_keeps_the_card_chosen_for_the_issue_as_the_main_one_and_refuses_when_both_are_chosen(
        issue, marks_contour):
    admin, analyst, a = issue["admin"], issue["analyst"], issue["a"]
    early, chosen, other = business(a["hi"]), business(a["mid"]), business(a["low"])
    analyst.mark(a["mid"])

    saved = mark(admin, early, verdict="merge_duplicate", duplicate_of_signal_id=chosen)
    assert (saved["merged_into"], saved["merged_signal"]) == (chosen, early)

    analyst.mark(a["low"])
    refused = mark(admin, other, verdict="merge_duplicate", duplicate_of_signal_id=chosen)
    assert refused["merged"] is False
    assert refused["merge_refused"].startswith("обе карточки выбраны «в дайджест»")
    assert {chosen, other} <= set(cards(analyst))


def test_undo_of_a_glue_to_the_earlier_card_brings_both_back_and_tells_dedup_they_are_different_events(
        issue, marks_contour):
    admin, analyst, a = issue["admin"], issue["analyst"], issue["a"]
    early, late = business(a["hi"]), business(a["mid"])
    action_id = mark(admin, early, verdict="merge_duplicate", duplicate_of_signal_id=late)["action_id"]

    row = applied_entry(admin, early)
    assert [one["label"] for one in row["undo"]] == ["Отменить склейку"]
    response = _undo(admin, action_id, row["undo"][0]["change"])

    assert response.status_code == 200, response.text
    assert {early, late} <= set(cards(analyst))
    assert "«Дедуп» запомнил, что это разные события" in response.json()["consequence"]


def test_admin_signal_attributes_lie_on_the_card_at_once_as_set_by_a_human_and_undo_brings_each_back(
        issue, marks_contour):
    admin, analyst, a = issue["admin"], issue["analyst"], issue["a"]
    signal_id = business(a["hi"], region="Россия", event_type="контракт")

    saved = mark(admin, signal_id, attributes={"region": "Ближний Восток", "event_date": "2025-03",
                                               "event_countries": "ОАЭ; Саудовская Аравия", "theme": ""})

    assert saved["attributes"] == 3
    shown = cards(analyst)[signal_id]
    assert (shown["region"], shown["event_date"], shown["event_date_precision"], shown["event_countries"]) == (
        "Ближний Восток", "2025-03-01", "month", ["ОАЭ", "Саудовская Аравия"])
    assert {key: shown["card_set_by"][key] for key in ("region", "event_date", "event_countries")} == {
        "region": "human", "event_date": "human", "event_countries": "human"}
    row = applied_entry(admin, signal_id)
    assert [one["text"] for one in row["changes"]] == [
        "Регион: Россия → Ближний Восток", "Дата события: не названа → 2025-03", "Страны события: нет → ОАЭ; Саудовская Аравия"]
    region = next(one for one in row["undo"] if one["label"] == "Вернуть: регион")

    assert _undo(admin, saved["action_id"], region["change"]).status_code == 200
    back = cards(analyst)[signal_id]
    assert (back["region"], back["event_date_precision"], "region" in back["card_set_by"]) == (
        "Россия", "month", False)
    assert applied_entry(admin, signal_id)["status"] == "applied"


def test_attribute_value_outside_the_dictionaries_is_refused_with_its_reason_and_the_card_keeps_its_value(
        issue, marks_contour):
    admin, a = issue["admin"], issue["a"]
    signal_id = business(a["hi"], region="Россия")

    saved = mark(admin, signal_id, attributes={"region": "Азия", "event_date": "2031-01-01"})

    assert "attributes" not in saved
    assert [one["field"] for one in saved["refused"]] == ["region", "event_date"]
    assert cards(admin)[signal_id]["region"] == "Россия"
    response = admin.post("/api/signals/feedback", json={"signal_id": signal_id, "comment": "",
                                                         "attributes": {"category": "технология"}})
    assert response.status_code == 400


def test_stage_or_event_date_change_puts_the_scores_on_recount(issue, marks_contour):
    admin, a = issue["admin"], issue["a"]
    signal_id = business(a["hi"], technology_maturity="прототип", score=81, score_band="strong",
                         scores_recipe={"agent": "signal_scores"})

    mark(admin, signal_id, attributes={"technology_maturity": "пилот/ОПИ"})

    shown = cards(admin)[signal_id]
    assert (shown["technology_maturity"], shown["scores_stale_since"] is not None) == ("пилот/ОПИ", True)
    assert [(job["payload"]["signal_ids"], job["payload"]["trigger"]) for job in jobs("signal_scores")] == [
        ([signal_id], "attributes")]


def test_no_path_changes_a_card_of_a_closed_issue_and_the_journal_says_why(issue, marks_contour, monkeypatch):
    admin, analyst, a = issue["admin"], issue["analyst"], issue["a"]
    signal_id, other = business(a["hi"], region="Россия"), business(a["mid"])
    analyst.mark(a["hi"])
    # Сентябрь закрыт: выпуск сентября только на просмотр.
    monkeypatch.setattr(feed_window, "_now", lambda: msk(2026, 10, 12, 12, 0))

    saved = mark(admin, signal_id, verdict="wrong_block", corrected_title="Новый заголовок эксперта",
                 attributes={"region": "Европа"}, comment="Регион: Европа")
    merged = mark(admin, other, verdict="merge_duplicate", duplicate_of_signal_id=signal_id)

    closed = "карточка в выпуске закрытого месяца: закрытый выпуск только на просмотр"
    assert saved["recategorize_refused"] == closed
    assert {one["field"]: one["reason"] for one in saved["refused"]} == {
        "signal_category": closed, "region": closed, "fit": closed, "agent": closed}
    assert "pending" not in saved
    assert merged["merge_refused"] == closed
    # Карточку не меняет ни один путь; разметка сигнала для правил агентам идёт (карточку она не трогает).
    assert jobs("signal_summary") == []
    assert [job["payload"]["signal_ids"] for job in jobs("feedback_mark")] == [[signal_id], [other]]
    set_card(signal_id, region="Россия")
    assert cards(analyst)[signal_id]["region"] == "Россия"


def test_participant_attributes_are_kept_in_their_block_and_change_nothing_on_the_card(issue, marks_contour):
    admin, colleague, a = issue["admin"], issue["colleague"], issue["a"]
    signal_id = business(a["hi"], region="Россия")

    saved = mark(colleague, signal_id, attributes={"region": "Европа"})

    assert saved["applied"] is False
    shown = cards(admin)[signal_id]
    assert shown["region"] == "Россия"
    assert shown["feedback_blocks"][-1]["proposed_attributes"] == {"region": "Европа"}
    assert saved["block"]["proposed_attributes"] == {"region": "Европа"}


def _past_noise(admin, signal_id: int, reason: str) -> int:
    """«Шум» администратора до ОС v2: отметка записана, карточку она не меняла."""
    from oiltech_digest.db import repository

    return repository.record_signal_feedback_event(None, "comment_added", signal_id=signal_id, user_id=admin.id,
                                                   verdict="reject", reason=reason, comment="")


def test_one_off_cleanup_of_past_admin_noise_lists_cards_by_name_and_removes_them_only_with_apply(
        issue, marks_contour, tmp_path, capsys):
    admin, analyst, colleague, a = issue["admin"], issue["analyst"], issue["colleague"], issue["a"]
    noise, chosen, changed_mind, participant = (business(a[key]) for key in ("hi", "mid", "low", "nodate"))
    event_id = _past_noise(admin, noise, "Рядовой контракт")
    _past_noise(admin, chosen, "Шум")
    analyst.mark(a["mid"])
    _past_noise(admin, changed_mind, "Шум")
    mark(admin, changed_mind, verdict="approved")
    mark(colleague, participant, verdict="reject")
    listed = tmp_path / "noise.json"

    cli.main(["noise-cleanup", "--json", str(listed)])

    assert [one["signal_id"] for one in json.loads(listed.read_text())] == [noise]
    assert "сухой прогон, ничего не изменено): карточек 1" in capsys.readouterr().out
    assert noise in cards(analyst)

    cli.main(["noise-cleanup", "--json", str(listed), "--apply"])

    assert noise not in cards(analyst) and {chosen, changed_mind, participant} <= set(cards(analyst))
    assert listed.with_suffix(".before.json").exists() and listed.with_suffix(".after.json").exists()
    row = applied_entry(admin, noise)
    assert (row["event_id"], row["result"], row["undo"][0]["label"]) == (event_id, "Убрано (шум)", "Вернуть в витрину")
    assert _undo(admin, row["id"], 0).status_code == 200
    assert noise in cards(analyst)


def test_history_is_not_crowded_out_by_marks_with_an_action_and_shows_the_role(issue, marks_contour):
    """«История» берёт отметки без действия запросом, а не отсевом после выборки: пачка отметок администратора с
    действием не выталкивает отметку участника; у отметки в строке мета роль автора."""
    admin, colleague, a = issue["admin"], issue["colleague"], issue["a"]
    signal_id = business(a["hi"], region="Россия")
    by_colleague = mark(colleague, signal_id, comment="Похоже на рекламу")
    for region in ("Европа", "Африка", "Россия"):
        mark(admin, signal_id, attributes={"region": region})

    [row] = journal(admin, tab="history", week="all", limit=1)

    assert (row["id"], row["role_label"]) == (by_colleague["event_id"], "участник")


def test_undo_of_a_glue_is_refused_once_the_issue_of_its_card_is_closed(issue, marks_contour, monkeypatch):
    """Склейку, сделанную при открытом месяце, после закрытия выпуска не отменить: главная карточка в выпуске, а
    закрытый выпуск только на просмотр."""
    admin, analyst, a = issue["admin"], issue["analyst"], issue["a"]
    chosen, other = business(a["hi"]), business(a["mid"])
    analyst.mark(a["hi"])
    saved = mark(admin, other, verdict="merge_duplicate", duplicate_of_signal_id=chosen)
    assert (saved["merged"], saved["merged_into"]) == (True, chosen)
    monkeypatch.setattr(feed_window, "_now", lambda: msk(2026, 10, 12, 12, 0))

    response = _undo(admin, saved["action_id"], 0)

    assert response.status_code == 409, response.text
    assert "закрытого месяца" in response.json()["detail"]
    assert other not in cards(analyst)
