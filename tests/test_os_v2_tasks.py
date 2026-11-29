"""ОС v2 (#220, спека #205), шов 2: задачи по отметке администратора через настоящий клиент воркера NL с подставной
моделью (tests/os_v2_support.py).

Что требует модели, ставится задачей сразу по отметке в полосу пересчётов NL, одна задача на карточку, пока прежняя не
выполнена: подгонка заголовка и сути «Сутью и переводом» (текст человека за основу, числа и имена только из публикации
или текста человека, бессмыслица не ложится), пересчёт баллов по «Оценка завышена» (оценка человека во входе, ступень не
выше прежней), перенос атрибутов из рекомендаций агентом ОС (значение из справочника, номер и цитата отметки, поле
формы той же отметки главнее). Расход своими стадиями; задача нового вида и новой формы не выдаётся сборке NL со старым
контрактом.
"""

from __future__ import annotations

from oiltech_digest import cli, contract, feed_window
from oiltech_digest.db import connection
from tests.card_pipeline_support import even, profile_names, scores
from tests.digest_user_path_support import issue  # noqa: F401: фикстура
from tests.digest_user_path_support import msk
from tests.os_journal_support import business, cards, journal
from tests.os_v2_support import (BULK, Models, applied_entry, attribute, fitted, jobs, mark,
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
    """Карточку выпуска закрытого месяца не меняет ни один путь (решение владельца 29.11), и отмена правки текста из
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
    models = Models(fit={"title": fitted("Контракт на ремонт 55 скважин у Газпрома"),
                         "summary": {"about_publication": False, "text": "", "reason": "служебная пометка"}})

    run_marks(monkeypatch, models)

    row = applied_entry(admin, signal_id)
    assert row["status"] == "refused"
    assert [(one["label"], one["reason"]) for one in row["refused"]] == [
        ("Заголовок", "числа 55 нет ни в публикации, ни в тексте эксперта"),
        ("Суть", "текст не о публикации: служебная пометка")]
    assert cards(admin)[signal_id]["summary"] == "Суть материала hi."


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

    assert all("Оценка эксперта: «Оценка завышена»" in call["input"] for call in models.calls)
    assert all("Обоснование эксперта: Рядовой контракт, масштаб скромный" in call["input"] for call in models.calls)
    assert all("Повышать баллы из-за этой оценки нельзя" in call["instructions"] for call in models.calls)
    shown = cards(analyst)
    assert shown[lowered]["score"] < 81
    assert (shown[kept]["score"], shown[kept]["score_band"]) == (70, "useful")
    assert applied_entry(admin, lowered)["result"].startswith("Баллы: 81 → ")
    refused = applied_entry(admin, kept)
    assert refused["refused"][0]["reason"] == (
        "агент не согласился: новая ступень «сильный» выше прежней «полезный», баллы прежние")
    enum = models.calls[0]["schema"]["schema"]["properties"]["scores"]["items"]["properties"]["criterion"]["enum"]
    assert set(enum) == set(profile_names("business")) - {"Свежесть"}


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
    [call] = [one for one in models.calls if one["name"] == "feedback_mark_attributes"]
    assert "@example.test" not in call["input"] and f"Отметка №{event_id} (администратор" in call["input"]
    assert "перенести" in call["input"] and call["model"] == "gpt-6-sol"
    assert _stages()["feedback_mark"] == 1


def test_tasks_by_mark_are_not_given_to_an_older_worker_build(issue, marks_contour):
    admin, a = issue["admin"], issue["a"]
    for article, fields in ((a["hi"], {"corrected_title": HUMAN_TITLE}), (a["mid"], {"comment": "Регион: Европа"})):
        mark(admin, business(article), **fields)
    old = worker(BULK, contract_number=contract.CONTRACT - 1)

    assert old.claim() is None and old.claim() is None

    with connection.get_connection() as conn:
        failed = conn.execute("SELECT kind, error_message FROM background_jobs WHERE status = 'failed' ORDER BY id"
                              ).fetchall()
    assert [(kind, "нужен контракт 16" in error) for kind, error in failed] == [
        ("signal_summary", True), ("feedback_mark", True)]
    # Пока NL не пересобрана, части ждут и попыток не тратят; новая сборка: задачи встают снова.
    for _ in range(3):
        cli.main(["feedback-marks"])
    assert [job["status"] for job in jobs("signal_summary") + jobs("feedback_mark")] == ["failed", "failed"]
    assert worker(BULK).claim() is None
    cli.main(["feedback-marks"])
    assert [job["status"] for job in jobs("signal_summary")] == ["failed", "queued"]
    assert [job["status"] for job in jobs("feedback_mark")] == ["failed", "queued"]


def test_safety_cap_holds_tasks_by_mark_above_the_daily_limit_and_the_admin_sees_a_warning(
        issue, marks_contour, monkeypatch):
    admin, a = issue["admin"], issue["a"]
    response = admin.put("/api/feedback-journal/settings", json={"values": {"mark_calls_per_day": 1}})
    assert response.status_code == 200, response.text
    first, second = business(a["hi"]), business(a["mid"])

    mark(admin, first, comment="Регион: Европа")
    mark(admin, second, comment="Регион: Европа")

    assert [job["payload"]["signal_ids"] for job in jobs("feedback_mark")] == [[first]]
    warning = admin.get("/api/feedback-journal/overview").json()["marks_warning"]
    assert warning.startswith("Предохранитель задач по отметкам: за сутки 1 из 1")
    assert applied_entry(admin, second)["status"] == "pending"
    admin.put("/api/feedback-journal/settings", json={"values": {"mark_calls_per_day": 500}})
    cli.main(["feedback-marks"])
    assert [job["payload"]["signal_ids"] for job in jobs("feedback_mark")] == [[first], [second]]
