"""Выборка потока в проверке набора правил агента: задача проверки через настоящий клиент воркера NL с подставной
моделью.

Эталон ОС покрывает только размеченные людьми карточки, а набор правил меняет и остальные решения. Поэтому второй замер:
агент с новым набором на решениях потока за неделю (у «Отбора» поровну по категориям: принятые бизнес, технологии,
«другое» и «не брать»; у «Карточки» и баллов последние карточки и ступени; у «Сути и перевода» 20 последних текстов без
числа; у «Дедупа» пары последних прогонов судьи перепечаток). Ответ «без» это записанное решение агента: модель зовётся
только «с». Итог: сколько решений поменяется, доля, куда и примеры «было / стало».
"""

from __future__ import annotations

from psycopg.types.json import Json

from oiltech_digest import rule_check
from oiltech_digest.db import connection
from tests.expert_rules_support import approved, proposal
from tests.otbor_support import answer, article, decide, reject
from tests.rule_check_support import RULE, CheckModel, DedupJudge, list_check, mark, set_check, settings, signal_of
from tests.card_pipeline_support import pipeline  # noqa: F401: фикстура
from tests.otbor_support import contour  # noqa: F401: фикстура
from tests.signal_card_support import admin, user, worker  # noqa: F401: фикстуры


def test_flow_sample_takes_last_week_otbor_decisions_evenly_by_category_and_pays_only_the_run_with_the_rules(
        user, admin, contour, monkeypatch):
    take, drop = answer(), reject("corporate_promo")
    tech, other = answer(category="technology"), answer(category="other")
    old = "Пилот Сервис-Альфа по заканчиванию двухнедельной давности"
    old_id = article(old, "Сервис-Альфа провела пилот интеллектуального заканчивания на трёх скважинах.")
    decide(monkeypatch, {old: tech})
    with connection.get_connection() as conn:
        conn.execute("UPDATE background_jobs SET finished_at = now() - interval '10 days' WHERE id = ("
                     "SELECT (otbor_recipe->>'job_id')::bigint FROM signals WHERE id = %s)", (signal_of(old_id),))
        conn.commit()
    business = ["Контракт Гольфойл на бурение 40 скважин", "Тендер Оператора-Бета на капремонт скважин",
                "Сделка Нордвелл по сервису ГРП"]
    fresh = {**{title: take for title in business}, "Пилот Сервис-Альфа по интеллектуальному заканчиванию": tech,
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
    assert (flow["total"], flow["changed"], flow["sample_pct"], flow["pct"]) == (6, 1, 16.7, 16.7)
    assert flow["moves"] == [{"before": "брать, технология", "after": "не брать", "count": 1}]
    assert [(one["label"], one["before"], one["after"]) for one in flow["examples"]] == [
        ("Пилот Сервис-Альфа по интеллектуальному заканчиванию", "брать, технология", "не брать")]

    # Выборка меньше потока: поровну по категориям (бизнес, технология, «другое», «не брать»).
    settings(admin, flow_sample_size=4)
    model = CheckModel(answers)
    list_check(monkeypatch, model, "otbor", action_id)
    called = [call["input"].splitlines()[0].split(": ", 1)[1] for call in model.calls]
    assert len(called) == 4 and len([title for title in called if title in business]) == 1
    assert {"Пилот Сервис-Альфа по интеллектуальному заканчиванию", "Обзор рынка нефтесервиса Омана",
            "Котировки нефти на бирже"} < set(called)
    # Доля сдвига по потоку, а не по выборке: в выборке 1 из 4 (25%), а в потоке за неделю технология одна из шести.
    flow = set_check(admin, action_id)["check"]["flow"]
    assert (flow["total"], flow["changed"], flow["sample_pct"], flow["pct"]) == (4, 1, 25.0, 16.7)


def test_flow_sample_skips_basis_cards_decisions_of_another_rule_version_and_categories_set_by_people(
        user, admin, contour, monkeypatch):
    take, tech, drop = answer(), answer(category="technology"), reject("corporate_promo")
    fresh = {"Контракт Гольфойл на бурение 40 скважин": take, "Тендер Оператора-Бета на капремонт скважин": take,
             "Пилот Сервис-Альфа по интеллектуальному заканчиванию": tech, "Котировки нефти на бирже": drop}
    ids = {title: article(title, f"{title}. Подробности события.") for title in fresh}
    decide(monkeypatch, fresh)
    basis, by_people, *rest = fresh
    # «Не тот блок» человека: категорию карточки решил человек, это не решение агента.
    with connection.get_connection() as conn:
        conn.execute("UPDATE signals SET card_set_by = COALESCE(card_set_by, '{}'::jsonb)"
                     " || '{\"signal_category\": \"human\"}'::jsonb WHERE id = %s", (signal_of(ids[by_people]),))
        conn.commit()
    # Предложение выведено из отметки на первой карточке: её решение в проверку не входит.
    basis_mark = mark(admin, signal_of(ids[basis]), verdict="approved")["event_id"]
    action_id = proposal("otbor", "decision", RULE, event_ids=(basis_mark,))

    model = CheckModel({title: (reply, reply) for title, reply in fresh.items()})
    list_check(monkeypatch, model, "otbor", action_id)

    assert sorted(call["input"].splitlines()[0].split(": ", 1)[1] for call in model.calls) == sorted(rest)

    # Согласовано другое правило: решения прежней версии набора «без» новой версии не отвечают и в выборку не идут
    # (остаётся только строка эталона первой карточки: её «без» считается заново).
    approved("otbor", "decision", "Подборки новостей не брать.")
    model = CheckModel({title: (reply, reply) for title, reply in fresh.items()})
    list_check(monkeypatch, model, "otbor", proposal("otbor", "decision", RULE + " Даже у оператора."))
    assert {call["input"].splitlines()[0].split(": ", 1)[1] for call in model.calls} == {basis}


def test_flow_sample_of_card_and_scores_measures_last_week_cards_and_bands_only_with_the_rules(
        user, admin, pipeline, monkeypatch):
    from tests.card_pipeline_support import accepted, card_answer, even, fill_cards, run_scores, scores

    texts = {"Контракт Нордвелл в Омане": "Нордвелл получила контракт на бурение 274 скважин в Омане.",
             "Испытание Сервис-Альфа у оператора": ("Сервис-Альфа испытала систему заканчивания у оператора на трёх "
                                                    "скважинах.")}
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


def test_card_without_a_theme_is_not_a_shift_when_the_run_finds_no_theme_either(user, admin, pipeline, monkeypatch):
    """Темы нет: у карточки служебный тег «Не классифицировано», а в ответе прогона «не определено». Это один ответ, и
    размечать здесь нечего. Прогон, который тему нашёл, расхождением остаётся."""
    from tests.card_pipeline_support import DRILLING, accepted, card_answer, fill_cards

    texts = {"Главные новости за день": "Обзор новостей отрасли за сутки без одного события.",
             "Подборка новостей телеграм-каналов": "Подборка сообщений отраслевых каналов о разном."}
    same, found = texts
    accepted(monkeypatch, {title: answer(industry="oilfield_services") for title in texts}, texts)
    fill_cards(monkeypatch, {title: card_answer(theme="не определено") for title in texts})
    rule = proposal("card", "theme", "Тему определять по предмету услуги.")

    model = CheckModel({same: (None, card_answer(theme="не определено")), found: (None, card_answer(theme=DRILLING))},
                       rule="по предмету услуги")
    list_check(monkeypatch, model, "card", rule)

    flow = set_check(admin, rule)["check"]["flow"]
    assert (flow["total"], flow["changed"]) == (2, 1)
    assert flow["moves"] == [{"before": "Тема: не определено", "after": f"Тема: {DRILLING}", "count": 1}]


def test_flow_sample_of_summary_shows_the_latest_texts_before_and_after_without_a_count(
        user, admin, pipeline, monkeypatch):
    from tests.card_pipeline_support import accepted

    texts = {"Northwell wins Oman contract": "Northwell won a contract to drill 274 wells in Oman.",
             "AlphaServ launches digital twin": "AlphaServ launched a digital twin for drilling in October 2026."}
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


def _reprint_pairs(monkeypatch) -> list[str]:
    """Четыре статьи ленты и прогон судьи перепечаток по двум их парам (обе «разные события»), решённый без правил
    «Дедупа» (версия 0): заголовки по порядку пар."""
    titles = ["Контракт Гольфойл на 40 скважин", "Гольфойл Дриллинг: 40 скважин Хаил", "Пилот Сервис-Альфа в Омане",
              "Промышленный запуск Сервис-Альфа в Омане"]
    ids = {title: article(title, f"{title}. Подробности события.") for title in titles}
    decide(monkeypatch, {title: answer() for title in titles})
    verdicts = [{"a_id": ids[titles[0]], "b_id": ids[titles[1]], "same_event": False},
                {"a_id": ids[titles[2]], "b_id": ids[titles[3]], "same_event": False}]
    with connection.get_connection() as conn:
        job = conn.execute("INSERT INTO background_jobs (kind, status, payload_json, result_json, finished_at)"
                           " VALUES ('reprint_review', 'ok', '{}'::jsonb, %s, now()) RETURNING id",
                           (Json({"reprint_review": True, "verdicts": verdicts}),)).fetchone()[0]
        conn.execute("INSERT INTO ai_processing_runs (job_id, stage, provider, cost_usd, status, recipe)"
                     " VALUES (%s, 'reprint_review', 'openai', 0.001, 'ok', %s)",
                     (job, Json({"expert_rules_version": 0})))
        conn.commit()
    return titles


def test_flow_sample_of_dedup_takes_the_pairs_of_the_latest_reprint_runs(user, admin, contour, monkeypatch):
    titles = _reprint_pairs(monkeypatch)
    rule = "Один контракт оператора: одно событие."
    action_id = proposal("dedup", "same_event", rule)

    judge = DedupJudge({titles[0]: {True: True}, titles[2]: {True: False}}, rule)
    list_check(monkeypatch, judge, "dedup", action_id)

    # «С» считает тот же судья перепечаток, что дал записанный ответ «без»: на статьях пары.
    assert judge.calls == [True, True]
    assert all(one.startswith("[A] id: ") for one in judge.inputs)
    flow = set_check(admin, action_id)["check"]["flow"]
    assert (flow["total"], flow["changed"]) == (2, 1)
    assert flow["moves"] == [{"before": "разные события", "after": "одно событие", "count": 1}]
    assert [one["label"] for one in flow["examples"]] == [titles[0]]


def test_a_check_with_reprint_pairs_is_not_given_to_an_older_worker_build(user, admin, contour, monkeypatch):
    _reprint_pairs(monkeypatch)
    action_id = proposal("dedup", "same_event", "Один контракт оператора: одно событие.")
    rule_check.check_list("dedup", [action_id], slice_id=None)

    # Сборка 17 спросила бы судью радара по статьям пары и молча ответила неверно: задачу ей не выдают.
    assert worker("external-ai", contract_number=17).claim() is None
    check = set_check(admin, action_id)["check"]
    assert check["status"] == "failed" and "нужен контракт 18" in check["note"]
