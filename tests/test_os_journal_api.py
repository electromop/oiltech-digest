"""Отмена действий по отметкам, возврат из «Отклонённых» и настройки контура ОС: HTTP API платформы на тестовой базе.

Любое явное действие администратора из формы ОС отменяется в «Уже применено» и возвращает прежнее состояние карточки;
отмена склейки пишет пару «не одно событие». Участнику решения, отмена и закрытие задач отказывают. Настройки контура
меняет команда на сервере, они действуют без выката.

Часы окна ленты заморожены на 29.09 12:00 МСК (фикстура issue): сентябрь открыт.
"""

from __future__ import annotations

import pytest

from oiltech_digest import cli, config
from oiltech_digest.db import connection
from tests.digest_user_path_support import issue  # noqa: F401: фикстура
from tests.os_journal_support import applied, applied_to, business, cards, mark, settings
from tests.os_v2_support import Models, fitted, marks_contour, run_marks  # noqa: F401: фикстура
from tests.otbor_support import contour  # noqa: F401: фикстура


def test_participant_gets_a_refusal_for_decisions_undo_and_closing_a_task(issue):
    admin, colleague = issue["admin"], issue["colleague"]
    feed = business(issue["a"]["hi"])
    action_id = mark(admin, feed, attributes={"region": "Европа"})["action_id"]

    refused = [
        colleague.post(f"/api/feedback-journal/actions/{action_id}/undo"),
        colleague.post(f"/api/feedback-journal/proposals/{action_id}/decision", json={"decision": "approve"}),
        colleague.post(f"/api/feedback-journal/tasks/{action_id}/close"),
        colleague.post("/api/feedback-journal/library/proposals/1/offer"),
    ]

    assert [response.status_code for response in refused] == [403] * 4
    assert cards(colleague)[feed]["region"] == "Европа"
    # Настроек контура и «собрать сейчас» в API нет ни у кого: настройки меняет команда на сервере.
    for person in (admin, colleague):
        assert person.get("/api/feedback-journal/settings").status_code in (404, 405)
        assert person.put("/api/feedback-journal/settings", json={"values": {}}).status_code in (404, 405)
        assert person.post("/api/feedback-journal/slices").status_code in (404, 405)


def _undo(person, action_id: int) -> dict:
    response = person.post(f"/api/feedback-journal/actions/{action_id}/undo")
    assert response.status_code == 200, response.text
    return response.json()


def _as_written(field: str):
    """Подгонка «Сути и перевода» на подставной модели: текст человека как есть."""
    label = "Заголовок эксперта: " if field == "title" else "Суть эксперта: "
    return lambda user_input: fitted(user_input.split(label, 1)[1].splitlines()[0])


def test_undo_of_an_admin_edit_brings_back_the_earlier_edit_and_then_the_model_text(issue, marks_contour,
                                                                                     monkeypatch):
    admin, analyst = issue["admin"], issue["analyst"]
    feed = business(issue["a"]["hi"])
    model_title = cards(analyst)[feed]["title_ru"]
    models = Models(fit={"title": _as_written("title"), "summary": _as_written("summary")})
    first = mark(admin, feed, corrected_title="Первая правка", corrected_thesis="Суть эксперта.")
    run_marks(monkeypatch, models)
    second = mark(admin, feed, corrected_title="Вторая правка")
    run_marks(monkeypatch, models)
    assert cards(analyst)[feed]["title_ru"] == "Вторая правка"

    _undo(admin, second["action_id"])
    assert (cards(analyst)[feed]["title_ru"], cards(analyst)[feed]["summary"]) == ("Первая правка", "Суть эксперта.")
    _undo(admin, first["action_id"])
    assert cards(analyst)[feed]["title_ru"] == model_title
    assert {row["mark"]: [one["undone"] for one in row["changes"]] for row in applied(admin)} == {
        first["event_id"]: [True], second["event_id"]: [True]}
    again = admin.post(f"/api/feedback-journal/actions/{first['action_id']}/undo")
    assert again.status_code == 409


def test_undo_of_wrong_block_brings_back_the_category_and_the_scores_of_this_card(issue):
    admin, analyst = issue["admin"], issue["analyst"]
    feed = business(issue["a"]["hi"], score=71, score_band="useful", score_profile="business",
                    scores_recipe={"agent": "signal_scores"})

    saved = mark(admin, feed, verdict="wrong_block", reason="Это технология")
    assert saved["recategorized"] == "technology"
    assert cards(analyst, "technology")[feed]["scores_pending"] is True

    _undo(admin, saved["action_id"])

    back = cards(analyst)[feed]
    assert (back["signal_category"], back["score"], back["score_band"], back["scores_pending"]) == (
        "business", 71, "useful", False)
    assert feed not in cards(analyst, "technology")


def test_undo_of_a_merge_splits_the_cards_and_writes_a_pair_not_the_same_event(issue):
    admin, analyst, a = issue["admin"], issue["analyst"], issue["a"]
    root, duplicate, child = business(a["hi"]), business(a["mid"]), business(a["low"])
    assert mark(admin, child, verdict="merge_duplicate", duplicate_of_signal_id=duplicate)["merged"] is True
    saved = mark(admin, duplicate, verdict="merge_duplicate", duplicate_of_signal_id=root)
    assert saved["merged"] is True
    assert cards(analyst)[root]["merged_count"] == 2

    _undo(admin, saved["action_id"])

    shown = cards(analyst)
    assert (duplicate in shown, shown[root]["merged_count"], shown[duplicate]["merged_count"]) == (True, 0, 1)
    with connection.get_connection() as conn:
        pairs = conn.execute("SELECT signal_id, other_signal_id, same_event FROM signal_event_pairs ORDER BY id DESC LIMIT 1").fetchone()
    assert pairs == (duplicate, root, False)


def test_undo_of_not_relevant_brings_back_the_previous_otbor_decision_and_return_closes_it_too(issue):
    admin, analyst, a = issue["admin"], issue["analyst"], issue["a"]
    first, second = business(a["hi"]), business(a["mid"])
    removed = [mark(admin, signal_id, verdict="wrong_domain", reason="Вне интересов") for signal_id in (first, second)]
    assert all(one["removed"] for one in removed)
    assert first not in cards(analyst) and second not in cards(analyst)

    _undo(admin, removed[0]["action_id"])
    # «Вернуть» в разделе «Убрано людьми» мимо журнала: в журнале действие тоже отменено.
    assert admin.post(f"/api/signals/{second}/restore").status_code == 200

    shown = cards(analyst)
    assert (first in shown, second in shown) == (True, True)
    assert shown[first]["otbor_decision"] == "accept"
    assert [applied_to(admin, one)["changes"][0]["undone"] for one in (first, second)] == [True, True]


def test_contour_settings_are_shown_and_changed_by_the_server_command_and_act_without_a_deploy(issue, capsys):
    admin, colleague = issue["admin"], issue["colleague"]
    feed = business(issue["a"]["hi"])
    mark(colleague, feed, verdict="approved")

    cli.main(["feedback-settings", "--set", "tab_visible_to=admin", "--set", "review_model=gpt-6-luna",
              "--set", "rule_threshold_cards=4", "--author", "владелец: проверка"])

    shown = capsys.readouterr().out
    assert "review_model = 'gpt-6-luna'" in shown and "rule_threshold_cards = 4" in shown
    assert "monthly_ceiling_usd = 80" in shown and "manual_slice" not in shown
    for section in ("waiting", "applied", "library", "cards"):
        assert colleague.get(f"/api/feedback-journal/{section}").status_code == 403
        assert admin.get(f"/api/feedback-journal/{section}").status_code == 200
    for wrong in ("review_model=gpt-5.4-mini", "slice_time=25:00", "monthly_ceiling_usd=-1", "no_such_setting=1",
                  "без знака равно"):
        with pytest.raises(SystemExit):
            cli.main(["feedback-settings", "--set", wrong])
    with connection.get_connection() as conn:
        [author, values] = conn.execute("SELECT author, values_json FROM feedback_settings ORDER BY id DESC LIMIT 1"
                                        ).fetchone()
    assert (author, values["review_model"]) == ("владелец: проверка", "gpt-6-luna")
    settings(admin, tab_visible_to="all")
    assert colleague.get("/api/feedback-journal/waiting").status_code == 200


def test_removed_by_people_section_opens_to_participants_only_by_the_setting(issue):
    admin, colleague = issue["admin"], issue["colleague"]
    feed = business(issue["a"]["hi"])
    mark(admin, feed, verdict="wrong_domain", reason="Вне интересов")

    assert colleague.get("/api/signals", params={"section": "people"}).status_code == 403
    settings(admin, removed_visible_to="all")
    response = colleague.get("/api/signals", params={"section": "people"})
    assert response.status_code == 200
    assert [row["id"] for row in response.json()] == [feed]
    assert colleague.get("/api/signals", params={"section": "all"}).status_code == 403


def _rejected(person) -> dict[int, str]:
    """«Отклонённые» одним списком: номер карточки и «кто убрал → причина»."""
    response = person.get("/api/signals", params={"section": "all", "limit": 200})
    assert response.status_code == 200, response.text
    return {row["id"]: row["section_reason"] for row in response.json()}


def test_admin_returns_a_card_from_any_rejected_section_and_undoes_it_from_the_journal(issue):
    """Решение владельца 13.11: ушедшую карточку администратор возвращает кнопкой «Вернуть» из любого раздела
    «Отклонённых» (здесь технический отсев поиска и «Другое»); возврат виден в «Уже применено» и отменяется оттуда:
    карточка снова в своём разделе."""
    from oiltech_digest.signal_research import PAGE_NOT_FETCHED
    from tests.digest_user_path_support import add_signal, feed_signal, msk, set_card
    from tests.os_journal_support import card

    admin, analyst = issue["admin"], issue["analyst"]
    dropped = add_signal("dropped", first_seen=msk(2026, 9, 12, 0, 20), title="Operator pilots MPD on the shelf")
    set_card(dropped, filter_stage="search", filter_reason=PAGE_NOT_FETCHED, maturity="reject")
    other = card(feed_signal(issue["a"]["mid"]), category="other")
    sections = _rejected(admin)
    assert {dropped, other} <= set(sections)

    for signal_id, category in ((dropped, "technology"), (other, "business")):
        response = admin.post(f"/api/signals/{signal_id}/return", json={
            "industry": "oil_gas", "oilfield_relevance": "direct", "oilfield_application": "",
            "signal_category": category})
        assert response.status_code == 200, response.text

    assert dropped in cards(analyst, "technology") and other in cards(analyst, "business")
    assert {dropped, other}.isdisjoint(_rejected(admin))
    row = applied_to(admin, dropped)
    [change] = row["changes"]
    assert (change["label"], change["before"], change["after"]) == ("Возврат в ленту", "в «Отклонённых»", "технология")
    assert (row["by"], change["can_undo"]) == (f"user{admin.id}@example.test", True)

    undone = admin.post(f"/api/feedback-journal/actions/{row['id']}/undo")
    assert undone.status_code == 200, undone.text

    assert dropped not in cards(analyst, "technology")
    assert _rejected(admin)[dropped] == sections[dropped]
    assert applied_to(admin, dropped)["changes"][0]["undone"] is True


def test_undo_of_a_return_brings_the_band_by_the_bounds_of_today(issue, monkeypatch):
    """Карточку с баллом вернули из «Отклонённых», и границы ступеней сменили: отмена ставит баллу нынешнюю ступень."""
    from tests.digest_user_path_support import set_card

    admin = issue["admin"]
    signal_id = business(issue["a"]["hi"], score=72, score_band="useful")
    set_card(signal_id, otbor_decision="reject", maturity="reject")
    assert admin.post(f"/api/signals/{signal_id}/return", json=_return_body("business")).status_code == 200
    monkeypatch.setattr(config, "SIGNAL_SCORE_BANDS", (70, 65, 50))

    _undo(admin, applied_to(admin, signal_id)["id"])

    with connection.get_connection() as conn:
        assert conn.execute("SELECT score_band, maturity FROM signals WHERE id = %s", (signal_id,)).fetchone() == (
            "strong", "reject")


def _return_body(category: str) -> dict:
    return {"industry": "oil_gas", "oilfield_relevance": "direct", "oilfield_application": "",
            "signal_category": category}


def test_return_shows_the_card_or_refuses_and_undo_spares_a_card_chosen_for_the_issue(issue):
    """Вернуть значит показать: возврат, после которого карточку не видно ни в одной витрине (категория «другое»),
    получает отказ и ничего не меняет; архивная карточка возвращается из архива, а отмена уводит её обратно. Карточку,
    которую после возврата выбрали «в дайджест», отмена не прячет (выбранное не прячет ничто)."""
    from oiltech_digest.db import repository
    from tests.digest_user_path_support import add_signal, feed_signal, msk
    from tests.os_journal_support import card

    admin, analyst, a = issue["admin"], issue["analyst"], issue["a"]
    other = card(feed_signal(a["mid"]), category="other")
    archived = add_signal("archived", first_seen=msk(2026, 9, 12, 0, 20))
    repository.archive_signals([archived], reason="early-free-theme")
    sections = _rejected(admin)

    refused = admin.post(f"/api/signals/{other}/return", json=_return_body("other"))
    assert refused.status_code == 409 and refused.json()["detail"].startswith("Вернуть некуда")
    assert _rejected(admin)[other] == sections[other]
    for signal_id, category in ((other, "business"), (archived, "technology")):
        assert admin.post(f"/api/signals/{signal_id}/return", json=_return_body(category)).status_code == 200
    assert other in cards(analyst, "business") and archived in cards(analyst, "technology")

    rows = {row["signal_id"]: row for row in applied(admin)}
    assert admin.post(f"/api/feedback-journal/actions/{rows[archived]['id']}/undo").status_code == 200
    assert archived not in cards(analyst, "technology")
    assert _rejected(admin)[archived] == sections[archived]

    analyst.mark(a["mid"])
    undo = admin.post(f"/api/feedback-journal/actions/{rows[other]['id']}/undo")
    assert undo.status_code == 409 and "в дайджест" in undo.json()["detail"]
    assert other in cards(analyst, "business")
