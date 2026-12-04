"""Автопроверка правил эксперта: задача проверки набора правил агента через настоящий клиент воркера NL с подставной
моделью.

Проверка недельного списка меряет набор агента целиком (действующий против набора со всеми предложениями агента) на
эталоне ОС агента без карточек, на чьих отметках стоят предложения: сдвиги к эталону и от него, итог по тесту
Макнемара. Ответ «без» берётся из принятых решений, если версия инструкции, справочников и набора та же; после смены
инструкции считаются оба прогона. У «Сути и перевода» числа нет: «было / стало» рядом с текстом эксперта; у поиска:
повторный поиск по теме с подсказками и без против ТОП-списка темы. Прогоны не ответили хотя бы на половину строк:
проверка не выполнена, согласовать нельзя. Потолок расходов откладывает проверки до следующего месяца, расход идёт своей
стадией. В первый понедельник месяца весь набор правил каждого агента проверяется против голой инструкции, итог строкой
журнала. Выборка потока: test_rule_check_flow.py.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from oiltech_digest import (feedback_markup, feedback_rules, feedback_slice, network_policy, otbor, rule_check,
                            signal_research)
from oiltech_digest.db import connection, repository, rule_check_store
from oiltech_digest.feed_window import MSK
from tests.expert_rules_support import approved, checked, proposal
from tests.otbor_radar_support import SearchModel, event
from tests.otbor_support import answer, api_request, api_send, article, decide, reject
from tests.rule_check_support import (RULE, SEED, CheckModel, DedupJudge, decided_long_ago, list_check, mark,
                                      set_check, settings, signal_of, usage)
from tests.card_pipeline_support import pipeline  # noqa: F401: фикстура
from tests.otbor_support import contour  # noqa: F401: фикстура
from tests.signal_card_support import DRILLING, admin, run_worker, tag, user  # noqa: F401: фикстуры

def test_list_check_counts_shifts_on_the_reference_without_its_basis_and_gives_the_mcnemar_verdict(
        user, admin, contour, monkeypatch):
    texts = {"Отчёт Нордвелл о программе бурения": "Нордвелл начнёт бурение 40 скважин в Омане в 2027 году.",
             "Пресс-релиз Гольфойл о контракте": "Гольфойл Дриллинг получила контракт на 40 скважин на месторождении "
                                                 "Хаил.",
             "Итоги квартала Сервис-Альфа": "Сервис-Альфа отчиталась о выручке за третий квартал 2026 года.",
             "Новый офис Сервис-Гамма": "Сервис-Гамма открыла офис в Дубае и наняла 40 инженеров.",
             "Тендер Сервис-Дельта": "Сервис-Дельта выиграла тендер на заканчивание 12 скважин в Кувейте.",
             "Подборка новостей недели": "Подборка новостей нефтесервиса за неделю: пять коротких заметок."}
    ids = {title: article(title, text) for title, text in texts.items()}
    a, b, c, d, e, basis = texts
    take, drop = answer(), reject("corporate_promo")
    decide(monkeypatch, {a: take, b: take, c: drop, d: drop, e: take, basis: take})
    decided_long_ago()
    signals = {title: signal_of(ids[title]) for title in texts}
    for title, verdict in ((a, "wrong_domain"), (b, "wrong_domain"), (c, "strong_signal"), (d, "approved"),
                           (e, "strong_signal")):
        mark(admin, signals[title], verdict=verdict)
    # Предложение выведено из отметки на шестой карточке: её строка в проверку не входит.
    basis_mark = mark(admin, signals[basis], verdict="wrong_domain")["event_id"]
    action_id = proposal("otbor", "decision", RULE, event_ids=(basis_mark,))
    answers = {a: (take, drop), b: (take, drop), c: (drop, take), d: (drop, take), e: (take, take),
               basis: (take, drop)}

    model = CheckModel(answers)
    list_check(monkeypatch, model, "otbor", action_id)

    # Ответ без новых правил у всех из принятых решений той же инструкции: модель зовётся только «с».
    assert sorted(call["input"].splitlines()[0] for call in model.calls) == sorted(
        f"Заголовок: {title}" for title in (a, b, c, d, e))
    assert all(call["with"] for call in model.calls)
    check = set_check(admin, action_id)["check"]
    assert (check["status"], check["rows"], check["toward"], check["away"], check["unchanged"]) == (
        "done", 5, 4, 0, 1)
    assert (check["verdict"], check["verdict_label"], check["p"]) == ("better", "лучше", 0.0625)
    assert check["baseline"] == {"accepted": 5, "computed": 0}
    assert {row[0] for row in usage("rule_check")} == {signals[title] for title in (a, b, c, d, e)}

    # Инструкция «Отбора» сменилась: принятые решения шли по прежней, у нового списка считаются оба прогона.
    monkeypatch.setattr(otbor, "PROMPT_VERSION", "2026-11-13.test")
    model = CheckModel(answers)
    list_check(monkeypatch, model, "otbor", action_id)
    assert len(model.calls) == 10
    assert set_check(admin, action_id)["check"]["baseline"] == {"accepted": 0, "computed": 5}


def test_dedup_check_on_fewer_than_four_shifts_shows_no_visible_effect_and_approval_needs_a_reason(
        user, admin, contour, monkeypatch):
    titles = ["Контракт Гольфойл на 40 скважин", "Гольфойл Дриллинг: 40 скважин Хаил", "Пилот Сервис-Альфа в Омане",
              "Промышленный запуск Сервис-Альфа в Омане"]
    ids = {title: article(title, f"{title}. Подробности события.") for title in titles}
    decide(monkeypatch, {title: answer() for title in titles})
    signals = {title: signal_of(ids[title]) for title in titles}
    mark(admin, signals[titles[0]], verdict="merge_duplicate", duplicate_of_signal_id=signals[titles[1]])
    merged = mark(admin, signals[titles[2]], verdict="merge_duplicate", duplicate_of_signal_id=signals[titles[3]])
    undone = api_request("POST", f"/api/feedback-journal/actions/{merged['action_id']}/undo", admin, None)
    assert undone.status_code == 200, undone.text
    rule = "Пилот и промышленный запуск: разные события."
    action_id = proposal("dedup", "same_event", rule)

    judge = DedupJudge({titles[0]: {False: False, True: True}, titles[1]: {False: False, True: True},
                        titles[2]: {False: False, True: True}, titles[3]: {False: False, True: True}}, rule)
    list_check(monkeypatch, judge, "dedup", action_id)

    check = set_check(admin, action_id)["check"]
    assert (check["rows"], check["toward"], check["away"], check["verdict"], check["p"]) == (2, 1, 1, "unseen", None)
    assert sorted(judge.calls) == [False, False, True, True]
    refused = api_request("POST", f"/api/feedback-journal/proposals/{action_id}/decision", admin,
                          {"decision": "approve"})
    assert (refused.status_code, refused.json()["detail"]) == (
        409, "Эффект не виден: согласовать можно, написав причину словами")


def test_summary_check_shows_before_and_after_next_to_the_expert_text_without_a_count(user, admin, contour,
                                                                                    monkeypatch):
    titles = {"Northwell wins Oman contract": "Northwell won a contract to drill 274 wells in Oman.",
              "AlphaServ launches digital twin": "AlphaServ launched a digital twin for drilling in October 2026."}
    ids = {title: article(title, text, language="en") for title, text in titles.items()}
    decide(monkeypatch, {title: answer() for title in titles})
    expert = {"Northwell wins Oman contract": "Заказчик: оператор в Омане; Нордвелл бурит 274 скважины.",
              "AlphaServ launches digital twin": "Оператор получил цифровой двойник бурения от Сервис-Альфа."}
    for title, text in expert.items():
        mark(admin, signal_of(ids[title]), verdict="approved", corrected_thesis=text)
    rule = "Суть начинай с заказчика работ."
    action_id = proposal("summary", "summary", rule)

    model = CheckModel({title: ({"summary": f"Было: {title}"}, {"summary": f"Стало: {title}"}) for title in titles},
                       key="title:", rule=rule)
    list_check(monkeypatch, model, "summary", action_id)

    check = set_check(admin, action_id)["check"]
    assert (check["status"], check["no_count"], check["toward"], check["away"]) == ("done", True, 0, 0)
    # Числа нет: итог «эффект не виден», согласовать с причиной словами.
    assert check["verdict"] == "unseen"
    assert sorted((one["expert"], one["before"], one["after"]) for one in check["samples"]) == sorted(
        (expert[title], f"Было: {title}", f"Стало: {title}") for title in titles)


def test_summary_check_shows_a_remark_from_the_admin_recommendations_next_to_before_and_after(user, admin, contour,
                                                                                           monkeypatch):
    titles = {"Northwell drills lateral sections": "Northwell drilled 12 lateral sections in Oman in 2026.",
              "AlphaServ launches digital twin": "AlphaServ launched a digital twin for drilling in October 2026."}
    ids = {title: article(title, text, language="en") for title, text in titles.items()}
    decide(monkeypatch, {title: answer() for title in titles})
    expert = "Оператор получил цифровой двойник бурения от Сервис-Альфа."
    mark(admin, signal_of(ids["AlphaServ launches digital twin"]), verdict="approved", corrected_thesis=expert)
    lateral = signal_of(ids["Northwell drills lateral sections"])
    remark = "lateral в сути это горизонтальный участок, а не боковой ствол"
    event_id = mark(admin, lateral, verdict="approved", comment=f"Замечание к переводу: {remark}.")["event_id"]
    # Разметка агента ОС по этой отметке: ошибка «Сути и перевода» с цитатой из рекомендаций администратора.
    assert feedback_markup.record(lateral, {"markup_to": event_id, "model": "gpt-6-test", "answer": {"errors": [
        {"agent": "summary", "step": "summary", "category": "", "what": "lateral переведён как боковой ствол",
         "how": "горизонтальный участок", "only_this_card": False, "marks": [event_id], "reactions": [],
         "quote": remark}]}}, job_id=None, prompt_version="test")
    rule = "Lateral в сути переводи как горизонтальный участок."
    action_id = proposal("summary", "summary", rule)

    model = CheckModel({title: ({"summary": f"Было: {title}"}, {"summary": f"Стало: {title}"}) for title in titles},
                       key="title:", rule=rule)
    list_check(monkeypatch, model, "summary", action_id)

    check = set_check(admin, action_id)["check"]
    assert (check["status"], check["no_count"]) == ("done", True)
    # Рядом с «было / стало» и текст эксперта, и его замечание из рекомендаций.
    assert sorted((one["expert"], one["before"], one["after"]) for one in check["samples"]) == sorted([
        (expert, "Было: AlphaServ launches digital twin", "Стало: AlphaServ launches digital twin"),
        (f"Замечание: {remark}", "Было: Northwell drills lateral sections",
         "Стало: Northwell drills lateral sections")])


def test_a_check_whose_runs_did_not_answer_at_least_half_of_the_rows_is_not_done_and_blocks_approval(
        user, admin, contour, monkeypatch):
    titles = ["Контракт на бурение 40 скважин", "Испытание долота на шельфе", "Подборка новостей недели"]
    ids = {title: article(title, f"{title}. Подробности события.") for title in titles}
    decide(monkeypatch, {title: answer() for title in titles})
    decided_long_ago()
    for title in titles:
        mark(admin, signal_of(ids[title]), verdict="wrong_domain")
    action_id = proposal("otbor", "decision", RULE)

    class Down(CheckModel):
        def complete_json(self, instructions, user_input, schema, **kwargs):
            from oiltech_digest.processing.openai_client import AIClientError

            self.calls.append(user_input)
            raise AIClientError("модель недоступна")

    model = Down({})
    list_check(monkeypatch, model, "otbor", action_id)

    # Нули сдвигов без единого ответа не «эффект не виден»: замера нет.
    assert len(model.calls) == 3
    check = set_check(admin, action_id)["check"]
    assert (check["status"], check["verdict"], check["errors"], check["note"]) == (
        "failed", None, 3, "прогоны не ответили на 3 из 3 строк: замера нет")
    refused = api_request("POST", f"/api/feedback-journal/proposals/{action_id}/decision", admin,
                          {"decision": "approve", "reason": "Правило очевидно"})
    assert (refused.status_code, refused.json()["detail"]) == (
        409, "Проверка набора не выполнена: предложение пойдёт во вход следующего недельного сведения; повторённое "
             "сведением проверится заново")


def test_search_check_repeats_the_search_for_every_topic_of_the_list_with_hints_and_without_against_the_top_list(
        user, admin, contour, monkeypatch):
    digital = "Цифровизация и автоматизация"
    tag(DRILLING)
    tag(digital)
    themes = {"Бурение на обсадной колонне в Омане": DRILLING, "Интеллектуальное заканчивание на шельфе": DRILLING,
              "Обычная новость о бурении": DRILLING, "Цифровой двойник месторождения": digital}
    casing, completion, _plain, twin = themes
    ids = {title: article(title, f"{title}. Подробности события.") for title in themes}
    decide(monkeypatch, {title: answer(category="technology") for title in themes})
    signals = {title: signal_of(ids[title]) for title in themes}
    with connection.get_connection() as conn:
        for title, theme in themes.items():
            conn.execute("UPDATE signals SET theme = %s WHERE id = %s", (theme, signals[title]))
        conn.commit()
    mark(admin, signals[casing], verdict="strong_signal")
    mark(admin, signals[completion], verdict="approved")
    mark(admin, signals[twin], verdict="strong_signal")
    drilling = proposal("search", "topics", "бурение на обсадной колонне", topic=DRILLING)
    twins = proposal("search", "topics", "цифровой двойник", topic=digital)
    with connection.get_connection() as conn:
        urls = dict(conn.execute("SELECT s.id, a.url FROM signals s JOIN articles a ON a.id = s.origin_article_id"
                                 " WHERE s.id = ANY(%s)", (list(signals.values()),)).fetchall())

    class Search(SearchModel):
        def research_json(self, instructions, user_input, schema, **kwargs):
            found = (twin if "цифровой двойник" in user_input else
                     casing if "бурение на обсадной колонне" in user_input else completion)
            self.events = [event(found, urls[signals[found]])]
            return super().research_json(instructions, user_input, schema, **kwargs)

    search = Search([])
    monkeypatch.setattr(signal_research, "make_client", lambda offline=False: search)
    list_check(monkeypatch, None, "search", drilling, twins)

    # Набор агента целиком: повторный поиск по каждой теме предложений списка, с подсказками и без.
    assert len(search.calls) == 4
    check = set_check(admin, drilling)["check"]
    assert (check["rows"], check["toward"], check["away"], check["unchanged"]) == (3, 2, 1, 0)
    assert check["verdict"] == "unseen"
    assert {(one["label"], one["with"], one["without"]) for one in check["samples"]} == {
        (casing, True, False), (completion, False, True), (twin, True, False)}
    assert all(row[0] is None and float(row[1]) > 0 for row in usage("rule_check"))


def test_ceiling_postpones_checks_until_next_month_and_the_admin_sees_a_warning(user, admin, contour, monkeypatch):
    settings(admin, monthly_ceiling_usd=1)
    with connection.get_connection() as conn:
        conn.execute("INSERT INTO ai_processing_runs (stage, provider, cost_usd, status) VALUES ('feedback_weekly',"
                     " 'openai', 2, 'ok')")
        conn.commit()
    action_id = proposal("card", "maturity", "PoC не промышленное внедрение.")

    assert rule_check.check_list("card", [action_id], slice_id=None)["status"] == "postponed"
    check = set_check(admin, action_id)["check"]
    assert check["status"] == "postponed" and "потолок расходов контура" in check["note"]
    [pending] = [row for row in api_send("GET", "/api/feedback-journal?tab=rules&week=all", admin, None)["entries"]
                 if row["key"] == f"action:{action_id}"]
    assert pending["approval"]["hint"] == "Проверка набора отложена потолком расходов контура: ждёт следующего месяца"
    assert "Потолок расходов контура ОС" in api_send("GET", "/api/feedback-journal/overview", admin, None)["warning"]

    # Тот же месяц: проверка ждёт; следующий месяц: шаг планировщика ставит её снова, пока предложение ждёт решения.
    assert rule_check.scheduler_step(datetime.now(MSK), monthly=False)["lists"] == []
    next_month = (datetime.now(MSK).replace(day=1) + timedelta(days=32)).replace(day=15)
    [requeued] = rule_check.scheduler_step(next_month, monthly=False)["lists"]
    assert requeued["status"] in ("queued", "done")
    assert set_check(admin, action_id)["check"]["status"] in ("queued", "done")


def test_first_monday_checks_the_whole_rule_set_of_each_agent_against_the_bare_instruction(user, admin, contour,
                                                                                          monkeypatch):
    titles = ["Контракт Гольфойл на 40 скважин", "Гольфойл Дриллинг: 40 скважин Хаил"]
    ids = {title: article(title, f"{title}. Подробности события.") for title in titles}
    decide(monkeypatch, {title: answer() for title in titles})
    mark(admin, signal_of(ids[titles[0]]), verdict="merge_duplicate", duplicate_of_signal_id=signal_of(ids[titles[1]]))
    rule = "Один контракт оператора: одно событие."
    approved("dedup", "same_event", rule)
    settings(admin, slice_weekday="1", slice_time="09:00")
    monday = datetime(2026, 12, 7, 9, 30, tzinfo=MSK)

    monkeypatch.setattr(feedback_slice, "_now", lambda: monday)
    # Срез этого понедельника тоже идёт: разметок нет, сведение модель не зовёт.
    feedback_slice.scheduler_step(monday)
    feedback_slice.scheduler_step(monday)
    judge = DedupJudge({titles[0]: {False: False, True: True}, titles[1]: {False: False, True: True}}, rule)
    monkeypatch.setattr(rule_check, "make_client", lambda: judge)
    run_worker("external-ai")

    rows = api_send("GET", "/api/feedback-journal?limit=200&kind=set_check", admin, None)["entries"]
    [row] = rows
    assert (row["status"], row["set_agent"], row["version"]) == ("done", "dedup", 1)
    assert (row["check"]["mode"], row["check"]["rows"], row["check"]["toward"]) == ("set", 1, 1)
    assert row["check"]["verdict"] == "unseen"


def test_monthly_set_check_leaves_out_the_cards_of_the_rule_that_an_acting_rule_refined(user, admin, contour,
                                                                                       monkeypatch):
    titles = ["Контракт Сервис-Альфа на 12 скважин", "Контракт Сервис-Бета на 8 скважин"]
    ids = {title: article(title, f"{title}. Подробности события.") for title in titles}
    decide(monkeypatch, {title: answer() for title in titles})
    old_card, new_card = (signal_of(ids[title]) for title in titles)
    old_mark = mark(admin, old_card, verdict="wrong_domain")["event_id"]
    new_mark = mark(admin, new_card, verdict="wrong_domain")["event_id"]
    first = proposal("otbor", "decision", RULE, event_ids=(old_mark,))
    checked(first, "otbor")
    rule_id = feedback_rules.decide(first, "approve", author="admin@example.test", user_id=None)["rule_id"]
    refined = proposal("otbor", "decision", f"{RULE} Без объёма работ не брать.", kind="refine", replaces=(rule_id,),
                       event_ids=(new_mark,))
    checked(refined, "otbor")
    feedback_rules.decide(refined, "approve", author="admin@example.test", user_id=None)

    started = rule_check.check_set("otbor", month="2026-12")

    # Действующее правило выведено из своей отметки и из отметки правила, которое оно уточнило: обе карточки в
    # проверку набора не идут.
    basis = rule_check_store.get(started["check_id"])["details"]["spec"]["basis"]
    assert (basis["event_ids"], basis["signal_ids"]) == (sorted([old_mark, new_mark]), sorted([old_card, new_card]))


def test_a_leftover_check_of_a_single_proposal_is_refused_with_a_reason_instead_of_a_wrong_count(user, admin, contour,
                                                                                               monkeypatch):
    # Проверка одного предложения снята; поставленная раньше задача такой проверки не считается молча неверно.
    check_id = rule_check_store.create(action_id=proposal("otbor", "decision", RULE), mode="rule", agent="otbor",
                                       status="queued", details={"spec": {}, "rows": []})
    route = network_policy.route_ai_bulk()
    job = repository.create_background_job("rule_check", {"check_id": check_id}, queue_name=route.queue_name,
                                           execution_region=route.execution_region, capability=route.capability)
    rule_check_store.attach_job(check_id, int(job["id"]))
    model = CheckModel({})
    monkeypatch.setattr(rule_check, "make_client", lambda: model)

    run_worker("external-ai")

    with connection.get_connection() as conn:
        found = conn.execute("SELECT status, error_message FROM background_jobs WHERE id = %s",
                             (int(job["id"]),)).fetchone()
    assert tuple(found) == (
        "failed", "payload: проверка в режиме «rule» больше не идёт: проверяются недельный список и набор")
    assert model.calls == []


def test_a_proposal_outside_a_weekly_list_waits_for_the_next_list_and_the_scheduler_does_not_check_it(
        user, admin, contour):
    with connection.get_connection() as conn:
        # Схема теста выбрана в открытой транзакции подключения: сначала её закрыть, скрипт сам ставит BEGIN и COMMIT.
        conn.commit()
        conn.autocommit = True
        conn.execute(SEED.read_text())
        conn.execute(SEED.read_text())
    rows = api_send("GET", "/api/feedback-journal?limit=200&kind=rule_proposal", admin, None)["entries"]
    [seed] = rows
    assert (seed["rule"]["agent"], seed["rule"]["step"], seed["status"]) == ("card", "maturity", "pending")
    assert seed["rule"]["text"].startswith("«expected to contribute» значит ожидаемый, не подтверждённый эффект")
    assert seed["seed"].startswith("три подсказки толкования")
    assert seed["approval"]["hint"] == ("Проверки набора нет: предложение пойдёт во вход следующего недельного "
                                        "сведения; согласовать можно, если сведение его повторит")

    # Проверка идёт только при сборке недельного списка: шаг планировщика предложение вне списка не проверяет.
    rule_check.scheduler_step(datetime.now(MSK), monthly=False)
    with connection.get_connection() as conn:
        assert conn.execute("SELECT count(*) FROM rule_checks").fetchone()[0] == 0


def test_otbor_check_compares_the_reject_reason_named_in_the_noisemark(user, admin, contour, monkeypatch):
    title = "Реклама нового сервиса Сервис-Гамма"
    article_id = article(title, "Сервис-Гамма рассказывает о преимуществах своего сервиса без события и цифр.")
    decide(monkeypatch, {title: answer()})
    # «Шум» администратора с причиной справочника: эталон «не брать» с этой причиной («решение и причина», #133).
    mark(admin, signal_of(article_id), verdict="reject", reason="Корпоративное и реклама, события нет")
    decided_long_ago()
    action_id = proposal("otbor", "decision", RULE)

    model = CheckModel({title: (answer(), reject("corporate_promo"))})
    list_check(monkeypatch, model, "otbor", action_id)

    check = set_check(admin, action_id)["check"]
    assert (check["rows"], check["toward"], check["away"]) == (1, 1, 0)
    [sample] = check["samples"]
    assert (sample["expected"], sample["before"], sample["after"]) == (
        "reject:corporate_promo", "accept:None", "reject:corporate_promo")
    # Принятое решение той же инструкции: прогон без правила не оплачивается.
    assert [call["with"] for call in model.calls] == [True]


def test_search_run_that_failed_is_not_counted_as_not_found(user, admin, contour, monkeypatch):
    tag(DRILLING)
    title = "Бурение на обсадной колонне в Омане"
    article_id = article(title, f"{title}. Подробности события.")
    decide(monkeypatch, {title: answer(category="technology")})
    signal_id = signal_of(article_id)
    with connection.get_connection() as conn:
        conn.execute("UPDATE signals SET theme = %s WHERE id = %s", (DRILLING, signal_id))
        conn.commit()
    mark(admin, signal_id, verdict="strong_signal")
    action_id = proposal("search", "topics", "бурение на обсадной колонне", topic=DRILLING)

    class Broken(SearchModel):
        def research_json(self, instructions, user_input, schema, **kwargs):
            from oiltech_digest.processing.openai_client import AIClientError

            self.calls.append(user_input)
            if "бурение на обсадной колонне" not in user_input:
                raise AIClientError("поиск недоступен")
            return super().research_json(instructions, user_input, schema, **kwargs)

    monkeypatch.setattr(signal_research, "RESEARCH_RETRY_PAUSE_SECONDS", 0)
    monkeypatch.setattr(signal_research, "make_client", lambda offline=False: Broken([event(title, "https://x.ex/a")]))
    list_check(monkeypatch, None, "search", action_id)

    # Тема, где упал хоть один из двух поисков, в счёт не идёт; других тем нет: замера нет, проверка не выполнена.
    check = set_check(admin, action_id)["check"]
    assert (check["status"], check["rows"], check["errors"], check["verdict"]) == ("failed", 0, 1, None)
    assert check["note"].startswith("прогоны не ответили на 1 из 1 строк: замера нет; ")
    assert "поиск не ответил (AIClientError: поиск недоступен)" in check["note"]


def test_card_and_scores_checks_measure_the_field_and_the_band_against_accepted_answers(
        user, admin, pipeline, monkeypatch):
    from oiltech_digest.db import feedback_store
    from tests.card_pipeline_support import accepted, card_answer, even, fill_cards, run_scores, scores

    title = "Контракт Нордвелл в Омане"
    text = "Нордвелл получила контракт на бурение 274 скважин в Омане. Сервис-Альфа подписала контракт 24 сентября 2026."
    ids, _ = accepted(monkeypatch, {title: answer(industry="oilfield_services")}, {title: text})
    fill_cards(monkeypatch, {title: card_answer(maturity="прототип")})
    run_scores(monkeypatch, {title: scores(even("business", 70))})
    signal_id = signal_of(ids[title])
    decided_long_ago()

    # Согласованное улучшение карточки: стадия «пилот/ОПИ» вместо «прототип» агента (эталон «Карточки»).
    from oiltech_digest import feedback_card_proposals

    card = feedback_store.review_cards([signal_id])[signal_id]
    change = feedback_card_proposals.change("technology_maturity", {"technology_maturity": "пилот/ОПИ"}, card,
                                            quote="уже пилот", event_ids=[])
    improvement = feedback_store.create_action("signal_proposal", "pending", signal_id=signal_id,
                                               details={"changes": [change]})
    api_send("POST", f"/api/feedback-journal/proposals/{improvement}/decision", admin, {"decision": "approve"})
    stage_rule = proposal("card", "maturity", "Испытание у оператора: пилот/ОПИ.")
    card_model = CheckModel({title: (card_answer(maturity="прототип"), card_answer(maturity="пилот/ОПИ"))},
                            rule="Испытание у оператора")
    from oiltech_digest import signal_card

    monkeypatch.setattr(signal_card, "make_client", lambda: card_model)
    list_check(monkeypatch, card_model, "card", stage_rule)
    check = set_check(admin, stage_rule)["check"]
    assert (check["rows"], check["toward"], check["away"], check["baseline"]) == (
        1, 1, 0, {"accepted": 1, "computed": 0})

    # Оценка администратора «Сильный сигнал» при ступени «полезный»: эталон баллов.
    mark(admin, signal_id, verdict="strong_signal")
    band_rule = proposal("scores", "criteria", "Контракт на сотни скважин: сильный сигнал.", category="business")
    scores_model = CheckModel({title: (scores(even("business", 70)), scores(even("business", 96)))},
                              rule="сотни скважин")
    list_check(monkeypatch, scores_model, "scores", band_rule)
    check = set_check(admin, band_rule)["check"]
    assert (check["rows"], check["toward"], check["away"]) == (1, 1, 0)
    [sample] = check["samples"]
    assert (sample["expected"], sample["before"], sample["after"]) == ("strong", "useful", "strong")
    assert [call["with"] for call in scores_model.calls] == [True]
