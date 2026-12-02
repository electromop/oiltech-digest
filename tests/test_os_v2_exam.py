"""ОС v2, шов 2: проверка моделей задач по отметке на эталоне с подставной моделью.

Эталон с ядра только чтением: правки текста администратора и согласованные изменения атрибутов, без имён авторов. Сухой
прогон называет цену до запуска, только линейка gpt-6; прогон зовёт модели теми же функциями, что воркер, и считает
теми же проверками, что ядро, а совет называет самую дешёвую из прошедших.
"""

from __future__ import annotations

import json
from datetime import datetime

from oiltech_digest import feedback_marks_exam, feedback_review
from oiltech_digest.db import connection, feedback_store
from oiltech_digest.feed_window import MSK
from tests.digest_user_path_support import issue  # noqa: F401: фикстура
from tests.os_journal_support import business
from tests.os_v2_support import Models, attribute, error, fitted, mark, marks_contour  # noqa: F401: фикстура
from tests.otbor_support import contour  # noqa: F401: фикстура

TITLE = "Сервисная компания взяла контракт на ремонт 40 скважин в Западной Сибири"
# Подогнанный заголовок берёт «Ямале» только из сути карточки: ни в публикации, ни у эксперта его нет.
FITTED_TITLE = "Сервисная компания взяла контракт на ремонт 40 скважин на Ямале в Западной Сибири"
SINCE = datetime(2026, 11, 13, tzinfo=MSK)


def _agreed_region(admin, signal_id: int) -> int:
    """Согласованное изменение атрибута до ОС v2: предложение разбора ОС по отметке администратора, согласовано."""
    event_id = mark(admin, signal_id, verdict="approved")["event_id"]
    with connection.get_connection() as conn:
        conn.execute("UPDATE signal_feedback_events SET comment = %s WHERE id = %s",
                     ("Регион: Ближний Восток, а не Россия", event_id))
        conn.commit()
    card = feedback_store.review_cards([signal_id])[signal_id]
    change = feedback_review._change("region", {"region": "Ближний Восток"}, card, quote="Регион: Ближний Восток",
                                     event_ids=[event_id])
    feedback_review._write_proposal(signal_id, [change], slice_id=None, model="gpt-6-sol")
    [proposal] = [row for row in admin.get("/api/feedback-journal", params={"kind": "signal_proposal"}).json()["entries"]]
    response = admin.post(f"/api/feedback-journal/proposals/{proposal['id']}/decision", json={"decision": "approve"})
    assert response.status_code == 200, response.text
    return event_id


def test_exam_pack_has_admin_texts_and_agreed_attributes_without_names_and_the_dry_run_names_the_price(
        issue, marks_contour, monkeypatch):
    admin, a = issue["admin"], issue["a"]
    # Суть «Сути и перевода» называет Ямал: имя есть только в карточке, проверка эталона берёт его, как ядро.
    text_card = business(a["hi"], summary="Сервисная компания ремонтирует скважины на Ямале.")
    region_card = business(a["mid"], region="Россия")
    mark(admin, text_card, corrected_title=TITLE)
    event_id = _agreed_region(admin, region_card)

    pack = feedback_marks_exam.build_pack(SINCE)

    assert "@example.test" not in json.dumps(pack, ensure_ascii=False, default=str)
    assert [(row["field"], row["human"]) for row in pack["fit"]] == [("title", TITLE)]
    [row] = pack["agent"]
    assert (row["expected"], row["card"]["Регион"]) == ([{"field": "region", "value": "Ближний Восток"}], "Россия")
    plan = feedback_marks_exam.plan(pack, fit_models=("gpt-6-luna", "gpt-6-sol"), agent_models=("gpt-6-sol",),
                                    reasoning="low")
    luna, sol = plan["fit"]
    assert (luna["calls"], sol["calls"], luna["cost_usd"] < sol["cost_usd"]) == (1, 1, True)
    try:
        feedback_marks_exam.plan(pack, fit_models=("gpt-5-mini",), agent_models=(), reasoning="low")
    except feedback_marks_exam.ExamError as exc:
        assert "не из линейки gpt-6" in str(exc)
    else:
        raise AssertionError("модель не из линейки gpt-6 прошла")

    models = Models(fit={"title": fitted(FITTED_TITLE)},
                    agent={region_card: [attribute("region", "Ближний Восток", event_id, "Регион: Ближний Восток")]})
    report = feedback_marks_exam.run(pack, fit_models=("gpt-6-luna",), agent_models=("gpt-6-sol",), reasoning="low",
                                     client=models)

    assert (report["fit"][0]["passed"], report["agent"][0]["f1"]) == (1.0, 1.0)
    assert report["advice"] == {"fit": "gpt-6-luna", "agent": "gpt-6-sol"}


def test_weekly_exam_pack_has_marks_without_names_the_dry_run_names_the_price_by_level_and_the_run_counts_meanings(
        issue, marks_contour):
    """Проверка уровня рассуждения агента ОС: эталон с ядра только чтением (отметки администратора без имён, эталонные
    предложения среза со смыслами), сухой прогон называет цену по уровням до запуска, прогон зовёт разметку и сведение
    теми же функциями, что воркер, и считает найденные смыслы и пересказы."""
    from oiltech_digest import feedback_rules, feedback_weekly_exam

    admin, a = issue["admin"], issue["a"]
    cards = [business(a[key]) for key in ("hi", "mid", "low")]
    events = [mark(admin, one, verdict="reject", reason=f"Рядовой контракт без новизны, карточка {one}")["event_id"]
              for one in cards]
    now = feedback_store.db_now()
    slice_id = feedback_store.create_slice(trigger="schedule", status="done", window_from=now, window_to=now)
    with connection.get_connection() as conn:
        ids = [feedback_rules.create_proposal(
            {"agent": "otbor", "step": "decision", "category": None, "topic": None, "text": text}, rule_kind="new",
            replaces=[], event_ids=events, quote="Рядовой контракт", slice_id=slice_id, author="Разбор ОС", conn=conn)
            for text in ("Рядовые контракты не брать.", "Обычные контракты без новизны не брать.")]
        conn.commit()

    pack = feedback_weekly_exam.build_pack(SINCE, slices=[slice_id], meanings={str(one): "рядовые" for one in ids})

    assert "@example.test" not in json.dumps(pack, ensure_ascii=False, default=str)
    assert (len(pack["items"]), [one["meaning"] for one in pack["reference"]]) == (3, ["рядовые", "рядовые"])
    plan = feedback_weekly_exam.plan(pack, markup_model="gpt-6.1-terra", weekly_model="gpt-6-sol",
                                     markup_levels=("low", "medium"), weekly_levels=("low", "high"))
    assert ([(one["level"], one["calls"]) for one in plan["markup"]], plan["meanings"]) == ([("low", 3), ("medium", 3)], 1)
    assert [(one["markup_level"], one["weekly_level"]) for one in plan["weekly"]] == [
        ("low", "low"), ("low", "high"), ("medium", "low"), ("medium", "high")]
    low, medium = plan["markup"]
    assert low["cost_usd"] < medium["cost_usd"] and plan["weekly"][0]["cost_usd"] < plan["weekly"][1]["cost_usd"]
    for wrong in ({"markup_model": "gpt-5-mini", "weekly_model": "gpt-6-sol"},
                  {"markup_model": "gpt-6-sol", "weekly_model": "gpt-5-mini"}):
        try:
            feedback_weekly_exam.plan(pack, markup_levels=("low",), weekly_levels=("low",), **wrong)
        except feedback_weekly_exam.ExamError:
            continue
        raise AssertionError(f"проверка пропустила {wrong}")
    try:
        feedback_weekly_exam.plan(pack, markup_model="gpt-6-sol", weekly_model="gpt-6-sol", markup_levels=("max",),
                                  weekly_levels=("low",))
    except feedback_weekly_exam.ExamError:
        pass
    else:
        raise AssertionError("уровень не из списка прошёл")

    def markup(user_input):
        number = int(user_input.splitlines()[0].split("№", 1)[1])
        event = events[cards.index(number)]
        return {"attributes": [], "errors": [error("otbor", "decision", "взял рядовой", "не брать", [event],
                                                   "Рядовой контракт без новизны")]}

    rule = {"agent": "otbor", "step": "decision", "category": "", "topic": "", "kind": "new", "replaces": [],
            "signals": cards, "marks": events, "against": [], "quote": "Рядовой контракт без новизны", "carries": []}
    models = Models(agent={one: markup for one in cards}, weekly={"proposals": [
        {**rule, "text": "Рядовые контракты не брать."}, {**rule, "text": "Контракты без новизны не брать."}],
        "rejected": []})
    report = feedback_weekly_exam.run(pack, markup_model="gpt-6.1-terra", weekly_model="gpt-6-sol",
                                      markup_levels=("low",), weekly_levels=("low", "medium"), client=models)

    [markup_run] = report["markup"]
    assert (markup_run["level"], markup_run["cards"], markup_run["errors"]) == ("low", 3, 3)
    first, second = report["pairs"]
    assert [(one["markup_level"], one["weekly_level"]) for one in report["pairs"]] == [("low", "low"), ("low", "medium")]
    assert (first["meanings_found"], first["meanings_total"], first["retellings"], first["proposals"]) == (1, 1, 1, 2)
    # Отчёт несёт тексты: предложения со смыслом эталона, кандидатов и разметки по карточкам.
    assert [(one["text"], one["meaning"]) for one in first["list"]] == [
        ("Рядовые контракты не брать.", "рядовые"), ("Контракты без новизны не брать.", "рядовые")]
    assert first["candidates"] == [] and sorted(markup_run["markups"]) == sorted(str(one) for one in cards)
    assert markup_run["markups"][str(cards[0])][0]["agent"] == "otbor"
    # Равный счёт: совет берёт пару подешевле и называет её настройками контура.
    assert report["advice"] == {"agent_reasoning": "low", "review_reasoning": "low"}
    assert first["cost_usd"] > 0 and markup_run["cost_usd"] > 0
    assert ({(one["model"], one["reasoning"]) for one in models.calls if one["name"] == "feedback_mark"},
            [(one["model"], one["reasoning"]) for one in models.calls if one["name"] == "feedback_weekly"]) == (
        {("gpt-6.1-terra", "low")}, [("gpt-6-sol", "low"), ("gpt-6-sol", "medium")])


def test_weekly_exam_takes_models_from_the_contour_settings_or_from_both_keys_without_a_database(monkeypatch):
    """Модели проверки по умолчанию из настроек контура (как на проде); с обоими ключами моделей база не нужна, а без
    базы и без ключей команда называет причину, а не падает трассировкой."""
    from oiltech_digest import cli, feedback_settings

    def no_database():
        raise OSError("connection refused")

    monkeypatch.setattr(feedback_settings, "current", no_database)
    assert cli._exam_models("gpt-6.1-terra", "gpt-6-sol") == {"markup_model": "gpt-6.1-terra",
                                                              "weekly_model": "gpt-6-sol"}
    try:
        cli._exam_models(None, "gpt-6-sol")
    except SystemExit as exc:
        assert "задайте --markup-model и --weekly-model" in str(exc)
    else:
        raise AssertionError("без базы и ключа команда не назвала причину")
    monkeypatch.setattr(feedback_settings, "current", lambda: {"agent_model": "gpt-6.1-terra",
                                                               "review_model": "gpt-6-sol"})
    assert cli._exam_models(None, None) == {"markup_model": "gpt-6.1-terra", "weekly_model": "gpt-6-sol"}
