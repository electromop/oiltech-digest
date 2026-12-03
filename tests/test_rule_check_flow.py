"""Выборка потока в проверке набора правил агента, шов 2: задача проверки через настоящий клиент воркера NL с
подставной моделью.

Эталон ОС покрывает только размеченные людьми карточки, а набор правил меняет и остальные решения. Поэтому второй замер:
агент с новым набором на решениях потока за неделю (у «Отбора» поровну по категориям: принятые бизнес, технологии,
«другое» и «не брать»; у «Карточки» и баллов последние карточки и ступени; у «Сути и перевода» 20 последних текстов без
числа; у «Дедупа» пары последних прогонов судьи перепечаток). Ответ «без» это записанное решение агента: модель зовётся
только «с». Итог: сколько решений поменяется, доля, куда и примеры «было / стало».
"""

from __future__ import annotations

from psycopg.types.json import Json

from oiltech_digest.db import connection
from tests.expert_rules_support import proposal
from tests.otbor_support import answer, article, decide, reject
from tests.rule_check_support import RULE, CheckModel, DedupJudge, list_check, set_check, settings, signal_of
from tests.card_pipeline_support import pipeline  # noqa: F401: фикстура
from tests.otbor_support import contour  # noqa: F401: фикстура
from tests.signal_card_support import admin, user  # noqa: F401: фикстуры


def test_flow_sample_takes_last_week_otbor_decisions_evenly_by_category_and_pays_only_the_run_with_the_rules(
        user, admin, contour, monkeypatch):
    take, drop = answer(), reject("corporate_promo")
    tech, other = answer(category="technology"), answer(category="other")
    old = "Пилот SLB по заканчиванию двухнедельной давности"
    old_id = article(old, "SLB провела пилот интеллектуального заканчивания на трёх скважинах.")
    decide(monkeypatch, {old: tech})
    with connection.get_connection() as conn:
        conn.execute("UPDATE background_jobs SET finished_at = now() - interval '10 days' WHERE id = ("
                     "SELECT (otbor_recipe->>'job_id')::bigint FROM signals WHERE id = %s)", (signal_of(old_id),))
        conn.commit()
    business = ["Контракт ADNOC на бурение 40 скважин", "Тендер KOC на капремонт скважин",
                "Сделка Weatherford по сервису ГРП"]
    fresh = {**{title: take for title in business}, "Пилот SLB по интеллектуальному заканчиванию": tech,
             "Обзор рынка нефтесервиса Омана": other, "Котировки нефти на бирже": drop}
    for title in fresh:
        article(title, f"{title}. Подробности события.")
    decide(monkeypatch, fresh)
    action_id = proposal("otbor", "decision", RULE)
    # Правило срезает технологию: она станет «не брать»; остальное без изменений.
    answers = {title: (reply, drop if reply is tech else reply) for title, reply in fresh.items()}

    model = CheckModel(answers)
    list_check(monkeypatch, model, "otbor", action_id)

    assert sorted(call["input"].splitlines()[0] for call in model.calls) == sorted(f"Заголовок: {t}" for t in fresh)
    assert all(call["with"] for call in model.calls)
    flow = set_check(admin, action_id)["check"]["flow"]
    assert (flow["total"], flow["changed"], flow["pct"]) == (6, 1, 16.7)
    assert flow["moves"] == [{"before": "брать, технология", "after": "не брать", "count": 1}]
    assert [(one["label"], one["before"], one["after"]) for one in flow["examples"]] == [
        ("Пилот SLB по интеллектуальному заканчиванию", "брать, технология", "не брать")]

    # Выборка меньше потока: поровну по категориям (бизнес, технология, «другое», «не брать»).
    settings(admin, flow_sample_size=4)
    model = CheckModel(answers)
    list_check(monkeypatch, model, "otbor", action_id)
    called = [call["input"].splitlines()[0].split(": ", 1)[1] for call in model.calls]
    assert len(called) == 4 and len([title for title in called if title in business]) == 1
    assert {"Пилот SLB по интеллектуальному заканчиванию", "Обзор рынка нефтесервиса Омана",
            "Котировки нефти на бирже"} < set(called)


def test_flow_sample_of_card_and_scores_measures_last_week_cards_and_bands_only_with_the_rules(
        user, admin, pipeline, monkeypatch):
    from tests.card_pipeline_support import accepted, card_answer, even, fill_cards, run_scores, scores

    texts = {"Контракт Weatherford в Омане": "Weatherford получила контракт на бурение 274 скважин в Омане.",
             "Испытание SLB у оператора": "SLB испытала систему заканчивания у оператора на трёх скважинах."}
    first, second = texts
    accepted(monkeypatch, {title: answer(industry="oilfield_services") for title in texts}, texts)
    fill_cards(monkeypatch, {title: card_answer(maturity="прототип") for title in texts})
    run_scores(monkeypatch, {title: scores(even("business", 70)) for title in texts})

    stage_rule = proposal("card", "maturity", "Испытание у оператора: пилот/ОПИ.")
    card_model = CheckModel({first: (None, card_answer(maturity="прототип")),
                             second: (None, card_answer(maturity="пилот/ОПИ"))}, rule="Испытание у оператора")
    list_check(monkeypatch, card_model, "card", stage_rule)

    assert sorted(call["with"] for call in card_model.calls) == [True, True]
    flow = set_check(admin, stage_rule)["check"]["flow"]
    assert (flow["total"], flow["changed"], flow["pct"]) == (2, 1, 50.0)
    assert flow["moves"] == [{"before": "Стадия (зрелость): прототип", "after": "Стадия (зрелость): пилот/ОПИ",
                              "count": 1}]

    band_rule = proposal("scores", "criteria", "Контракт на сотни скважин: сильный сигнал.", category="business")
    scores_model = CheckModel({first: (None, scores(even("business", 96))),
                               second: (None, scores(even("business", 70)))}, rule="сотни скважин")
    list_check(monkeypatch, scores_model, "scores", band_rule)

    assert sorted(call["with"] for call in scores_model.calls) == [True, True]
    flow = set_check(admin, band_rule)["check"]["flow"]
    assert (flow["total"], flow["changed"]) == (2, 1)
    assert flow["moves"] == [{"before": "полезный", "after": "сильный", "count": 1}]


def test_flow_sample_of_summary_shows_the_latest_texts_before_and_after_without_a_count(
        user, admin, pipeline, monkeypatch):
    from tests.card_pipeline_support import accepted

    texts = {"Weatherford wins Oman contract": "Weatherford won a contract to drill 274 wells in Oman.",
             "SLB launches digital twin": "SLB launched a digital twin for drilling in October 2026."}
    accepted(monkeypatch, {title: answer() for title in texts}, texts)
    with connection.get_connection() as conn:
        before = dict(conn.execute("SELECT a.title, s.summary FROM signals s JOIN articles a"
                                   " ON a.id = s.origin_article_id WHERE s.origin = 'feed'").fetchall())
    rule = "Суть начинай с заказчика работ."
    action_id = proposal("summary", "summary", rule)

    model = CheckModel({title: (None, {"summary": f"Стало: {title}"}) for title in texts}, key="title:", rule=rule)
    list_check(monkeypatch, model, "summary", action_id)

    assert [call["with"] for call in model.calls] == [True, True]
    flow = set_check(admin, action_id)["check"]["flow"]
    assert flow["no_count"] is True and "changed" not in flow
    assert sorted((one["before"], one["after"]) for one in flow["texts"]) == sorted(
        (before[title], f"Стало: {title}") for title in texts)


def test_flow_sample_of_dedup_takes_the_pairs_of_the_latest_reprint_runs(user, admin, contour, monkeypatch):
    titles = ["Контракт ADNOC на 40 скважин", "ADNOC Drilling: 40 скважин Хаил", "Пилот SLB в Омане",
              "Промышленный запуск SLB в Омане"]
    ids = {title: article(title, f"{title}. Подробности события.") for title in titles}
    decide(monkeypatch, {title: answer() for title in titles})
    # Судья перепечаток рассудил две пары статей: обе «разные события».
    verdicts = [{"a_id": ids[titles[0]], "b_id": ids[titles[1]], "same_event": False},
                {"a_id": ids[titles[2]], "b_id": ids[titles[3]], "same_event": False}]
    with connection.get_connection() as conn:
        conn.execute("INSERT INTO background_jobs (kind, status, payload_json, result_json, finished_at)"
                     " VALUES ('reprint_review', 'ok', '{}'::jsonb, %s, now())",
                     (Json({"reprint_review": True, "verdicts": verdicts}),))
        conn.commit()
    rule = "Один контракт оператора: одно событие."
    action_id = proposal("dedup", "same_event", rule)

    judge = DedupJudge({titles[0]: {True: True}, titles[2]: {True: False}}, rule)
    list_check(monkeypatch, judge, "dedup", action_id)

    assert judge.calls == [True, True]
    flow = set_check(admin, action_id)["check"]["flow"]
    assert (flow["total"], flow["changed"]) == (2, 1)
    assert flow["moves"] == [{"before": "разные события", "after": "одно событие", "count": 1}]
    assert [one["label"] for one in flow["examples"]] == [titles[0]]
