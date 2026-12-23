"""ОС v2, шов 2: задачи по отметке администратора через настоящий клиент воркера NL с подставной
моделью (tests/os_v2_support.py).

Что требует модели, ставится задачей сразу по отметке в полосу пересчётов NL, одна задача на карточку, пока прежняя не
выполнена: подгонка заголовка и сути «Сутью и переводом» (текст человека за основу, числа только из публикации или
текста человека, имена ещё и из текста карточки, бессмыслица не ложится), пересчёт баллов по «Оценка завышена» (оценка
человека во входе, ступень не выше прежней), перенос атрибутов из рекомендаций агентом ОС (значение из справочника,
номер и цитата отметки, поле формы той же отметки главнее). Расход своими стадиями; задача нового вида и новой формы не
выдаётся сборке NL со старым контрактом.
"""

from __future__ import annotations

import pytest

from oiltech_digest import cli, config, contract, feed_window
from oiltech_digest.db import connection, repository
from tests.card_pipeline_support import even, profile_names, scores
from tests.digest_user_path_support import issue  # noqa: F401: фикстура
from tests.digest_user_path_support import msk
from tests.os_journal_support import business, cards, journal, settings
from tests.os_v2_support import (BULK, Models, applied_entry, attribute, finish, fitted, jobs, mark,
                                 marks_contour, run_marks)  # noqa: F401: фикстура
from tests.otbor_support import contour  # noqa: F401: фикстура
from tests.signal_card_support import worker

HUMAN_TITLE = "Сервисная компания взяла контракт на ремонт 40 скважин в Западной Сибири"
HUMAN_SUMMARY = "Сервисная компания подписала контракт на капитальный ремонт 40 скважин. Это крупный заказ."


def _stages() -> dict[str, int]:
    with connection.get_connection() as conn:
        rows = conn.execute("SELECT stage, count(*) FROM ai_processing_runs GROUP BY stage").fetchall()
    return {row[0]: int(row[1]) for row in rows}


def test_admin_title_and_summary_go_to_the_summary_agent_and_land_fitted_with_three_layers_in_the_journal(
        issue, marks_contour, monkeypatch):
    admin, analyst, a = issue["admin"], issue["analyst"], issue["a"]
    signal_id = business(a["hi"])

    saved = mark(admin, signal_id, corrected_title=HUMAN_TITLE, corrected_thesis=HUMAN_SUMMARY)

    assert saved["pending"] == ["fit"]
    assert (cards(analyst)[signal_id]["title_ru"], cards(analyst)[signal_id]["summary"]) == (
        None, "Суть материала hi.")
    [job] = jobs("signal_summary")
    assert (job["queue"], job["payload"]["mode"], job["payload"]["trigger"]) == (BULK, "fit", "feedback")
    models = Models(fit={"title": fitted("Контракт на ремонт 40 скважин в Западной Сибири"),
                         "summary": fitted("Сервисная компания подписала контракт на ремонт 40 скважин.")})

    run_marks(monkeypatch, models)

    shown = cards(analyst)[signal_id]
    assert (shown["title_ru"], shown["summary"]) == (
        "Контракт на ремонт 40 скважин в Западной Сибири", "Сервисная компания подписала контракт на ремонт 40 скважин.")
    [title_call] = [call for call in models.calls if "Заголовок эксперта:" in call["input"]]
    assert f"Заголовок эксперта: {HUMAN_TITLE}" in title_call["input"]
    assert "Правила заголовка:" in title_call["instructions"] and title_call["model"] == "gpt-6.1-terra"
    row = applied_entry(admin, signal_id)
    assert (row["status"], row["result"]) == ("applied", "Заголовок и суть подогнаны")
    assert row["changes"][0]["layers"]["title"] == {
        "human": HUMAN_TITLE, "fitted": "Контракт на ремонт 40 скважин в Западной Сибири", "before": "Материал hi"}
    assert _stages()["text_fit"] == 1

    undo = admin.post(f"/api/feedback-journal/actions/{row['id']}/undo", json={"change": 0})
    assert undo.status_code == 200, undo.text
    assert cards(analyst)[signal_id]["summary"] == "Суть материала hi."


def test_fitted_text_of_a_card_in_a_closed_issue_is_not_undone(issue, marks_contour, monkeypatch):
    """Карточку выпуска закрытого месяца не меняет ни один путь, и отмена правки текста из
    журнала тоже: отказ с причиной, на витрине остаётся подогнанный текст."""
    admin, analyst, a = issue["admin"], issue["analyst"], issue["a"]
    signal_id = business(a["hi"])
    analyst.mark(a["hi"])
    mark(admin, signal_id, corrected_title=HUMAN_TITLE)
    run_marks(monkeypatch, Models(fit={"title": fitted("Контракт на ремонт 40 скважин в Западной Сибири")}))
    row = applied_entry(admin, signal_id)
    monkeypatch.setattr(feed_window, "_now", lambda: msk(2026, 10, 12, 12, 0))

    undo = admin.post(f"/api/feedback-journal/actions/{row['id']}/undo", json={"change": 0})

    assert undo.status_code == 409, undo.text
    assert "закрытого месяца" in undo.json()["detail"]
    assert cards(analyst)[signal_id]["title_ru"] == "Контракт на ремонт 40 скважин в Западной Сибири"


def test_fit_refuses_numbers_and_names_from_nowhere_and_a_text_not_about_the_publication(
        issue, marks_contour, monkeypatch):
    admin, a = issue["admin"], issue["a"]
    signal_id = business(a["hi"])
    mark(admin, signal_id, corrected_title=HUMAN_TITLE, corrected_thesis="Спасибо, посмотрю позже")
    models = Models(fit={"title": fitted("Контракт на ремонт 55 скважин у Примернефти"),
                         "summary": {"about_publication": False, "text": "", "reason": "служебная пометка"}})

    run_marks(monkeypatch, models)

    row = applied_entry(admin, signal_id)
    assert row["status"] == "refused"
    assert [(one["label"], one["reason"]) for one in row["refused"]] == [
        ("Заголовок", "числа 55 нет ни в публикации, ни в тексте эксперта"),
        ("Суть", "текст не о публикации: служебная пометка")]
    assert cards(admin)[signal_id]["summary"] == "Суть материала hi."


def _english_publication(article_id: int, title: str, text: str) -> None:
    with connection.get_connection() as conn:
        conn.execute("UPDATE articles SET title = %s, raw_text = %s WHERE id = %s", (title, text, article_id))
        conn.commit()


ENGLISH_TITLE = "Nordmar vessels at work on US Gulf Polaris project"
ENGLISH_TEXT = "Nordmar vessels installed risers on the Polaris and Altair projects in the US Gulf."
HUMAN_RISERS = "Nordmar установила райзеры на проекте Polaris судном Nord Ray."
FITTED_RISERS = "Nordmar установила райзеры на проекте Polaris в Мексиканском заливе судном Nord Ray."


def test_fit_takes_names_the_card_already_has_in_russian_for_an_english_publication(issue, marks_contour, monkeypatch):
    """Публикация на английском, карточка уже по-русски: имя, которое перевела «Суть и перевод» («Мексиканский залив»
    из «US Gulf»), подгонка может взять, хотя в публикации оно латиницей, а эксперт его не написал. Перевод остаётся
    законным источником имён и после прежней правки людей, которая это имя убрала. Имя, которого нет ни в публикации,
    ни в карточке, ни у эксперта, по-прежнему отклоняется."""
    admin, analyst, a = issue["admin"], issue["analyst"], issue["a"]
    shown = business(a["hi"], summary="Nordmar ведёт работы на проекте Polaris в Мексиканском заливе.")
    corrected = business(a["mid"], summary="Nordmar ведёт работы на проекте Polaris в Мексиканском заливе.")
    nowhere = business(a["low"], summary="Nordmar ведёт работы на проекте Altair.")
    for article in (a["hi"], a["mid"], a["low"]):
        _english_publication(article, ENGLISH_TITLE, ENGLISH_TEXT)
    # Прежняя правка людей переписала суть без залива: на карточке её текст, перевод лежит под ним.
    repository.record_signal_feedback_event(None, "comment_added", signal_id=corrected, user_id=admin.id, applied=True,
                                            corrected_thesis="Nordmar ведёт работы на проекте Polaris.")
    for card_id in (shown, corrected, nowhere):
        mark(admin, card_id, corrected_thesis=HUMAN_RISERS)

    run_marks(monkeypatch, Models(fit={"summary": fitted(FITTED_RISERS)}))

    shown_cards = cards(analyst)
    assert (shown_cards[shown]["summary"], shown_cards[corrected]["summary"]) == (FITTED_RISERS, FITTED_RISERS)
    assert applied_entry(admin, nowhere)["refused"][0]["reason"] == (
        "имён Мексиканском нет ни в публикации, ни в карточке, ни в тексте эксперта")


def test_fit_does_not_take_numbers_from_the_card(issue, marks_contour, monkeypatch):
    """Число карточки (суть «Сути и перевода» по числам кодом не сверяется) подгонке не источник: только публикация и
    текст эксперта."""
    admin, analyst, a = issue["admin"], issue["analyst"], issue["a"]
    signal_id = business(a["hi"], summary="Nordmar получила контракт на 55 млн долларов в Мексиканском заливе.")
    _english_publication(a["hi"], ENGLISH_TITLE, ENGLISH_TEXT)
    mark(admin, signal_id, corrected_thesis=HUMAN_RISERS)

    run_marks(monkeypatch, Models(fit={"summary": fitted(
        "Nordmar установила райзеры на проекте Polaris стоимостью 55 млн долларов судном Nord Ray.")}))

    assert applied_entry(admin, signal_id)["refused"][0]["reason"] == (
        "числа 55 нет ни в публикации, ни в тексте эксперта")
    assert cards(analyst)[signal_id]["summary"] == "Nordmar получила контракт на 55 млн долларов в Мексиканском заливе."


def test_one_task_per_card_until_the_previous_is_done_and_it_takes_every_waiting_mark(
        issue, marks_contour, monkeypatch):
    admin, a = issue["admin"], issue["a"]
    signal_id = business(a["hi"])
    first = mark(admin, signal_id, corrected_title="Первый заголовок эксперта о ремонте 40 скважин")
    second = mark(admin, signal_id, corrected_title=HUMAN_TITLE)

    assert len(jobs("signal_summary")) == 1
    models = Models(fit={"title": lambda text: fitted("Контракт на ремонт 40 скважин в Западной Сибири")})
    run_marks(monkeypatch, models)

    assert len([call for call in models.calls if call["name"] == "text_fit"]) == 1
    rows = {row["event_id"]: row for row in journal(admin, tab="applied", week="all")}
    assert rows[second["event_id"]]["result"] == "Заголовок подогнан"
    assert rows[first["event_id"]]["refused"][0]["reason"] == (
        f"подогнан текст более поздней отметки №{second['event_id']}")


def _scored(article_id: int, *, score: float, band: str) -> int:
    return business(article_id, score=score, score_band=band, score_profile="business",
                    scores_recipe={"agent": "signal_scores"})


def test_overrated_rescores_with_the_human_rating_in_the_input_and_never_writes_a_higher_band(
        issue, marks_contour, monkeypatch):
    admin, analyst, a = issue["admin"], issue["analyst"], issue["a"]
    lowered, kept = _scored(a["hi"], score=81, band="strong"), _scored(a["mid"], score=70, band="useful")

    for signal_id in (lowered, kept):
        assert mark(admin, signal_id, verdict="overrated", reason="Рядовой контракт, масштаб скромный")["pending"] == [
            "scores"]
    assert [job["queue"] for job in jobs("signal_scores")] == [BULK, BULK]
    models = Models(scores={"Материал hi": scores(even("business", 50)), "Материал mid": scores(even("business", 95))})

    run_marks(monkeypatch, models)

    # Агент ОС той же отметкой размечает карточку для правил: его вызовы здесь не в счёт.
    rescores = [call for call in models.calls if call["name"] != "feedback_mark"]
    assert len(rescores) == 2
    assert all("Оценка эксперта: «Оценка завышена»" in call["input"] for call in rescores)
    assert all("Обоснование эксперта: Рядовой контракт, масштаб скромный" in call["input"] for call in rescores)
    assert all("Повышать баллы из-за этой оценки нельзя" in call["instructions"] for call in rescores)
    shown = cards(analyst)
    assert shown[lowered]["score"] < 81
    assert (shown[kept]["score"], shown[kept]["score_band"]) == (70, "useful")
    assert applied_entry(admin, lowered)["result"].startswith("Баллы: 81 → ")
    refused = applied_entry(admin, kept)
    assert refused["refused"][0]["reason"] == (
        "агент не согласился: новая ступень «сильный» выше прежней «полезный», баллы прежние")
    enum = rescores[0]["schema"]["schema"]["properties"]["scores"]["items"]["properties"]["criterion"]["enum"]
    assert set(enum) == set(profile_names("business")) - {"Свежесть"}


def test_a_mark_waiting_while_the_score_bounds_moved_is_judged_by_the_new_bounds(issue, marks_contour, monkeypatch):
    """Балл стал ниже, но по новым границам обе ступени «сильный»: это не «ступень выше прежней»."""
    admin, analyst = issue["admin"], issue["analyst"]
    signal_id = _scored(issue["a"]["hi"], score=79, band="useful")
    mark(admin, signal_id, verdict="overrated", reason="Рядовой контракт, масштаб скромный")
    monkeypatch.setattr(config, "SIGNAL_SCORE_BANDS", (70, 65, 50))

    run_marks(monkeypatch, Models(scores={"Материал hi": scores(even("business", 72))}))

    shown = cards(analyst)[signal_id]
    assert 70 <= shown["score"] < 79 and shown["score_band"] == "strong"


@pytest.mark.parametrize("bounds, band", [((70, 65, 50), "strong"), ((70, 65), "useful")], ids=["moved", "wrong"])
def test_undo_of_a_rescore_after_the_score_bounds_moved_brings_the_score_with_the_band_of_the_new_bounds(
        issue, marks_contour, monkeypatch, bounds, band):
    """Негодные границы отмену не держат: прежний балл возвращается с прежней ступенью."""
    admin, analyst = issue["admin"], issue["analyst"]
    signal_id = _scored(issue["a"]["hi"], score=72, band="useful")
    mark(admin, signal_id, verdict="overrated", reason="Рядовой контракт, масштаб скромный")
    run_marks(monkeypatch, Models(scores={"Материал hi": scores(even("business", 45))}))
    assert cards(analyst)[signal_id]["score_band"] == "watch"
    monkeypatch.setattr(config, "SIGNAL_SCORE_BANDS", (70, 65, 50))
    cli.main(["refresh-score-bands", "--apply"])
    assert cards(analyst)[signal_id]["score_band"] == "weak"
    monkeypatch.setattr(config, "SIGNAL_SCORE_BANDS", bounds)

    row = applied_entry(admin, signal_id)
    undo = admin.post(f"/api/feedback-journal/actions/{row['id']}/undo", json={"change": 0})

    assert undo.status_code == 200, undo.text
    back = cards(analyst)[signal_id]
    assert (back["score"], back["score_band"]) == (72, band)
    assert back["maturity"] == ("shortlist" if band == "strong" else "watch")


def test_os_agent_moves_attributes_named_in_the_recommendations_and_the_form_field_of_the_same_mark_wins(
        issue, marks_contour, monkeypatch):
    admin, analyst, a = issue["admin"], issue["analyst"], issue["a"]
    signal_id = business(a["hi"], region="Россия", technology_class="неприменимо")
    saved = mark(admin, signal_id, verdict="approved", attributes={"event_date": "2025-04"},
                 comment="Регион: Ближний Восток. Дата события март 2025. На будущее: такие контракты оценивать выше.")
    event_id = saved["event_id"]
    assert saved["pending"] == ["agent"]
    models = Models(agent={signal_id: [
        attribute("region", "Ближний Восток", event_id, "Регион: Ближний Восток"),
        attribute("event_date", "2025-03", event_id, "Дата события март 2025"),
        attribute("technology_class", "робототехника", event_id, "роботизированный комплекс"),
        attribute("event_type", "контракт", 999999, "Регион: Ближний Восток"),
    ]})

    run_marks(monkeypatch, models)

    shown = cards(analyst)[signal_id]
    assert (shown["region"], shown["card_set_by"]["region"]) == ("Ближний Восток", "human")
    assert (shown["event_date"], shown["event_date_precision"]) == ("2025-04-01", "month")
    assert shown["technology_class"] == "неприменимо"
    row = applied_entry(admin, signal_id)
    region = next(one for one in row["changes"] if one["field"] == "region")
    assert (region["source"], region["quote"], region["text"]) == (
        "agent", "Регион: Ближний Восток", "Регион: Россия → Ближний Восток")
    assert sorted((one["field"], one["reason"]) for one in row["refused"]) == [
        ("event_date", "поле уже задано в «Атрибутах сигнала» этой отметки: оно главнее"),
        ("event_type", "номер отметки не из этой карточки"),
        ("technology_class", "цитаты нет в тексте отметки")]
    [call] = [one for one in models.calls if one["name"] == "feedback_mark"]
    assert "@example.test" not in call["input"] and f"Отметка №{event_id} (администратор" in call["input"]
    assert "перенести" in call["input"] and call["model"] == "gpt-6-sol"
    assert _stages()["feedback_mark"] == 1


def test_tasks_by_mark_are_not_given_to_an_older_worker_build(issue, marks_contour):
    """Подгонке текста нужна сборка NL контракта 16, задаче агента ОС с разметкой сигнала: 17."""
    admin, a = issue["admin"], issue["a"]
    mark(admin, business(a["hi"]), corrected_title=HUMAN_TITLE)
    mark(admin, business(a["mid"]), comment="Регион: Европа")
    old = worker(BULK, contract_number=15)

    for _ in range(4):
        assert old.claim() is None

    with connection.get_connection() as conn:
        failed = conn.execute("SELECT kind, error_message FROM background_jobs WHERE status = 'failed' ORDER BY id"
                              ).fetchall()
    assert [(kind, error.split("нужен контракт ")[1][:2]) for kind, error in failed] == [
        ("signal_summary", "16"), ("feedback_mark", "17"), ("feedback_mark", "17")]
    # Пока NL не пересобрана, части ждут и попыток не тратят; новая сборка: задачи встают снова.
    for _ in range(3):
        cli.main(["feedback-marks"])
    assert [job["status"] for job in jobs("signal_summary") + jobs("feedback_mark")] == ["failed"] * 3
    assert worker(BULK).claim() is None
    cli.main(["feedback-marks"])
    assert [job["status"] for job in jobs("signal_summary")] == ["failed", "queued"]
    assert [job["status"] for job in jobs("feedback_mark")] == ["failed", "failed", "queued", "queued"]


def test_safety_cap_holds_tasks_by_mark_above_the_daily_limit_and_the_admin_sees_a_warning(
        issue, marks_contour, monkeypatch):
    admin, a = issue["admin"], issue["a"]
    settings(admin, mark_calls_per_day=1)
    first, second = business(a["hi"]), business(a["mid"])

    mark(admin, first, comment="Регион: Европа")
    mark(admin, second, comment="Регион: Европа")

    assert [job["payload"]["signal_ids"] for job in jobs("feedback_mark")] == [[first]]
    warning = admin.get("/api/feedback-journal/overview").json()["marks_warning"]
    assert warning.startswith("Предохранитель задач по отметкам: за сутки 1 из 1")
    assert applied_entry(admin, second)["status"] == "pending"
    settings(admin, mark_calls_per_day=500)
    cli.main(["feedback-marks"])
    assert [job["payload"]["signal_ids"] for job in jobs("feedback_mark")] == [[first], [second]]


def test_admin_mark_that_changed_nothing_stays_in_the_history_as_recorded(issue, marks_contour, monkeypatch):
    """Отметка администратора, по которой ничего не легло (агент ОС не нашёл атрибутов в рекомендациях): строки
    «Применено автоматически» у неё нет, и она остаётся в «Истории» со статусом «записано», а не пропадает."""
    admin, a = issue["admin"], issue["a"]
    signal_id = business(a["hi"])
    saved = mark(admin, signal_id, verdict="approved", comment="Хороший пример для выпуска")
    assert saved["pending"] == ["agent"]

    run_marks(monkeypatch, Models(agent={signal_id: []}))

    assert [row for row in journal(admin, tab="applied", week="all") if row.get("signal_id") == signal_id] == []
    [row] = [row for row in journal(admin, tab="history", week="all") if row.get("signal_id") == signal_id]
    assert (row["id"], row["status_label"], row["result"], row["role_label"]) == (
        saved["event_id"], "записано", "Записано", "администратор")


def test_rescore_by_a_mark_that_lands_after_the_month_closed_does_not_touch_a_closed_issue(
        issue, marks_contour, monkeypatch):
    """Карточку выпуска закрытого месяца не меняет ни один путь: пересчёт по «Оценка завышена», ответ которого пришёл
    после закрытия месяца, баллы не пишет, часть закрыта отказом с причиной."""
    admin, analyst, a = issue["admin"], issue["analyst"], issue["a"]
    signal_id = _scored(a["hi"], score=81, band="strong")
    assert mark(admin, signal_id, verdict="overrated", reason="Рядовой контракт")["pending"] == ["scores"]
    client = worker(BULK)
    claimed = client.claim()
    assert claimed is not None and claimed["kind"] == "signal_scores"
    # Задача выдана, пока месяц открыт; потом карточку выбрали в выпуск, и месяц закрылся.
    analyst.mark(a["hi"])
    monkeypatch.setattr(feed_window, "_now", lambda: msk(2026, 10, 12, 12, 0))

    finish(monkeypatch, Models(scores={"Материал hi": scores(even("business", 50))}), client, claimed)

    assert cards(analyst)[signal_id]["score"] == 81
    assert applied_entry(admin, signal_id)["refused"][0]["reason"] == (
        "карточка в выпуске закрытого месяца: закрытый выпуск только на просмотр")


def test_parts_waiting_on_a_card_whose_month_closed_are_refused_without_a_task(issue, marks_contour, monkeypatch):
    """Часть ждала предохранителя, а месяц выпуска карточки тем временем закрылся: шаг планировщика задачи не ставит
    (вызов модели не оплачивается), часть закрыта отказом с причиной."""
    admin, analyst, a = issue["admin"], issue["analyst"], issue["a"]
    settings(admin, mark_calls_per_day=1)
    first, waiting = business(a["hi"]), business(a["mid"])
    analyst.mark(a["mid"])
    mark(admin, first, comment="Регион: Европа")
    mark(admin, waiting, comment="Регион: Европа")
    assert applied_entry(admin, waiting)["status"] == "pending"
    settings(admin, mark_calls_per_day=500)
    monkeypatch.setattr(feed_window, "_now", lambda: msk(2026, 10, 12, 12, 0))

    cli.main(["feedback-marks"])

    # Перенос атрибутов закрыт отказом без модели; разметка сигнала для правил карточку не меняет и идёт.
    assert [job["payload"]["signal_ids"] for job in jobs("feedback_mark")] == [[first], [waiting]]
    row = applied_entry(admin, waiting)
    assert (row["status"], row["refused"][0]["reason"]) == (
        "refused", "карточка в выпуске закрытого месяца: закрытый выпуск только на просмотр")


def test_undoing_everything_while_the_agent_still_works_cancels_its_part(issue, marks_contour, monkeypatch):
    """Администратор отменил всё, что легло по отметке, пока агент ОС ещё думал: часть агента закрыта вместе со
    строкой, и его поздний ответ на карточку не ложится."""
    admin, analyst, a = issue["admin"], issue["analyst"], issue["a"]
    signal_id = business(a["hi"], region="Россия", technology_class="неприменимо")
    saved = mark(admin, signal_id, attributes={"region": "Европа"}, comment="Класс технологии: датчики")
    assert (saved["attributes"], saved["pending"]) == (1, ["agent"])

    undo = admin.post(f"/api/feedback-journal/actions/{saved['action_id']}/undo", json={})
    assert undo.status_code == 200, undo.text
    run_marks(monkeypatch, Models(agent={signal_id: [
        attribute("technology_class", "датчики", saved["event_id"], "Класс технологии: датчики")]}))

    shown = cards(analyst)[signal_id]
    assert (shown["region"], shown["technology_class"]) == ("Россия", "неприменимо")
    row = [one for one in journal(admin, tab="applied", week="all", undone="true")
           if one.get("signal_id") == signal_id][0]
    assert row["status"] == "undone" and row["pending"] == []
    assert row["refused"][-1]["reason"] == "отменено вместе со строкой: поздний итог модели на карточку не ляжет"


def test_fitted_summary_longer_than_600_lands_cut_by_whole_sentences(issue, marks_contour, monkeypatch):
    """Подгонка держит правила сути кодом: ответ длиннее 600 знаков ложится целыми предложениями до 600, без повторного
    вызова модели; его начало для выпуска не длиннее 330."""
    from oiltech_digest import summary_text

    admin, analyst, a = issue["admin"], issue["analyst"], issue["a"]
    signal_id = business(a["hi"])
    mark(admin, signal_id, corrected_thesis=HUMAN_SUMMARY)
    sentence = "Сервисная компания подписала контракт на капитальный ремонт 40 скважин."
    models = Models(fit={"summary": fitted(" ".join([sentence] * 12))})

    run_marks(monkeypatch, models)

    shown = cards(analyst)[signal_id]["summary"]
    assert shown == " ".join([sentence] * 8)
    assert len(shown) <= 600 < len(" ".join([sentence] * 9))
    assert summary_text.lead(shown) == " ".join([sentence] * 4)
    assert len([call for call in models.calls if call["name"] == "text_fit"]) == 1
