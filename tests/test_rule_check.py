"""Автопроверка правил эксперта (#190, спека #187, ADR 0007), шов 2: задача автопроверки через настоящий клиент
воркера NL с подставной моделью.

Каждое предложение правила до решения меряется на эталоне ОС агента и шага (оценки и правки администратора и
согласованные им улучшения): сколько решений с правилом сдвинулось к эталону, от него и сколько без изменений; совет
«согласовать», если к эталону больше, чем от него; меньше порога строк: «мало данных: N». Ответ «без правила» берётся из
принятых решений, если версия инструкции, справочников и набора та же; после смены инструкции считаются оба прогона. У
«Сути и перевода» числа нет: «было / стало» рядом с текстом эксперта; у поиска: повторный поиск по теме с подсказками и
без против ТОП-списка темы. Потолок расходов откладывает проверки до следующего месяца, расход идёт своей стадией. В
первый понедельник месяца весь набор правил каждого агента проверяется против голой инструкции, итог строкой журнала.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from psycopg.types.json import Json

from oiltech_digest import feedback_review, feedback_slice, otbor, rule_check, signal_research
from oiltech_digest.db import connection
from oiltech_digest.feed_window import MSK
from oiltech_digest.processing.openai_client import AIResponse
from tests.expert_rules_support import RecordingModel, approved, proposal
from tests.otbor_radar_support import SearchModel, event
from tests.otbor_support import answer, api_request, api_send, article, decide, reject
from tests.card_pipeline_support import pipeline  # noqa: F401: фикстура
from tests.otbor_support import contour  # noqa: F401: фикстура
from tests.signal_card_support import DRILLING, admin, run_worker, tag, user  # noqa: F401: фикстуры

RULE = "Корпоративный пресс-релиз с объёмом работ брать."
SEED = Path(__file__).resolve().parents[1] / "scripts" / "signals" / "expert-rules-before-deploy.sql"


class CheckModel:
    """Подставная модель агента в автопроверке: ответ по заголовку публикации или паре, с правилом (текст правила
    в инструкции) и без. Вызовы запоминает."""

    def __init__(self, answers, *, key="Заголовок:", rule=RULE):
        self.answers = answers
        self.key = key
        self.rule = rule
        self.calls = []

    def complete_json(self, instructions, user_input, schema, max_output_tokens=900, model=None,
                      reasoning_effort=None):
        with_rule = self.rule in instructions
        self.calls.append({"instructions": instructions, "input": user_input, "with": with_rule})
        name = next(line.split(":", 1)[1].strip() for line in user_input.splitlines() if line.startswith(self.key))
        without, with_ = self.answers[name]
        return AIResponse(data=with_ if with_rule else without, model=f"{model or 'gpt-6-test'}-2026",
                          input_tokens=3000, output_tokens=200)


def _signal(article_id: int) -> int:
    with connection.get_connection() as conn:
        return int(conn.execute("SELECT id FROM signals WHERE origin = 'feed' AND origin_article_id = %s",
                                (article_id,)).fetchone()[0])


def _mark(admin, signal_id: int, **fields) -> dict:
    return api_send("POST", "/api/signals/feedback", admin, {"signal_id": signal_id, "comment": "", **fields})


def _settings(admin, **values) -> None:
    """Настройки контура ОС: с экрана сняты, меняет их команда на сервере."""
    from oiltech_digest import feedback_settings

    feedback_settings.save(values, author="test")


def _list_check(monkeypatch, model, agent: str, *proposal_ids: int) -> None:
    """Проверка набора агента, как её ставит сборка недельного списка, и воркер NL с подставной моделью."""
    rule_check.check_list(agent, list(proposal_ids), slice_id=None)
    monkeypatch.setattr(rule_check, "make_client", lambda: model)
    run_worker("external-ai")


def _decided_long_ago() -> None:
    """Решения агентов старше недели: в выборку потока они не идут, проверка мерит только эталон."""
    old = "to_char(now() - interval '10 days', 'YYYY-MM-DD\"T\"HH24:MI:SS')"
    with connection.get_connection() as conn:
        conn.execute("UPDATE background_jobs SET finished_at = now() - interval '10 days' WHERE kind = 'otbor'")
        conn.execute(f"UPDATE signals SET card_recipe = card_recipe || jsonb_build_object('filled_at', {old})"
                     " WHERE card_recipe ? 'filled_at'")
        conn.execute(f"UPDATE signals SET scores_recipe = scores_recipe || jsonb_build_object('filled_at', {old})"
                     " WHERE scores_recipe ? 'filled_at'")
        conn.commit()


def _set_check(admin, action_id: int) -> dict:
    """Строка журнала «Проверка набора», которая мерила предложение (последняя)."""
    rows = api_send("GET", "/api/feedback-journal?limit=200&tab=rules&week=all", admin, None)["entries"]
    return next(row for row in rows if row["kind"] == "list_check" and action_id in row["checked_proposals"])


def _usage(stage: str) -> list[tuple]:
    with connection.get_connection() as conn:
        return conn.execute("SELECT signal_id, cost_usd, recipe FROM ai_processing_runs WHERE stage = %s ORDER BY id",
                            (stage,)).fetchall()


def test_list_check_counts_shifts_on_the_reference_without_its_basis_and_gives_the_mcnemar_verdict(
        user, admin, contour, monkeypatch):
    texts = {"Отчёт Weatherford о программе бурения": "Weatherford начнёт бурение 40 скважин в Омане в 2027 году.",
             "Пресс-релиз ADNOC о контракте": "ADNOC Drilling получила контракт на 40 скважин на месторождении Хаил.",
             "Итоги квартала SLB": "SLB отчиталась о выручке за третий квартал 2026 года.",
             "Новый офис Halliburton": "Halliburton открыла офис в Дубае и наняла 40 инженеров.",
             "Тендер Baker Hughes": "Baker Hughes выиграла тендер на заканчивание 12 скважин в Кувейте.",
             "Подборка новостей недели": "Подборка новостей нефтесервиса за неделю: пять коротких заметок."}
    ids = {title: article(title, text) for title, text in texts.items()}
    a, b, c, d, e, basis = texts
    take, drop = answer(), reject("corporate_promo")
    decide(monkeypatch, {a: take, b: take, c: drop, d: drop, e: take, basis: take})
    _decided_long_ago()
    signals = {title: _signal(ids[title]) for title in texts}
    for title, verdict in ((a, "wrong_domain"), (b, "wrong_domain"), (c, "strong_signal"), (d, "approved"),
                           (e, "strong_signal")):
        _mark(admin, signals[title], verdict=verdict)
    # Предложение выведено из отметки на шестой карточке: её строка в проверку не входит.
    basis_mark = _mark(admin, signals[basis], verdict="wrong_domain")["event_id"]
    action_id = proposal("otbor", "decision", RULE, event_ids=(basis_mark,))
    answers = {a: (take, drop), b: (take, drop), c: (drop, take), d: (drop, take), e: (take, take),
               basis: (take, drop)}

    model = CheckModel(answers)
    _list_check(monkeypatch, model, "otbor", action_id)

    # Ответ без новых правил у всех из принятых решений той же инструкции: модель зовётся только «с».
    assert sorted(call["input"].splitlines()[0] for call in model.calls) == sorted(
        f"Заголовок: {title}" for title in (a, b, c, d, e))
    assert all(call["with"] for call in model.calls)
    check = _set_check(admin, action_id)["check"]
    assert (check["status"], check["rows"], check["toward"], check["away"], check["unchanged"]) == (
        "done", 5, 4, 0, 1)
    assert (check["verdict"], check["verdict_label"], check["p"]) == ("better", "лучше", 0.0625)
    assert check["baseline"] == {"accepted": 5, "computed": 0}
    assert {row[0] for row in _usage("rule_check")} == {signals[title] for title in (a, b, c, d, e)}

    # Инструкция «Отбора» сменилась: принятые решения шли по прежней, у нового списка считаются оба прогона.
    monkeypatch.setattr(otbor, "PROMPT_VERSION", "2026-11-13.test")
    model = CheckModel(answers)
    _list_check(monkeypatch, model, "otbor", action_id)
    assert len(model.calls) == 10
    assert _set_check(admin, action_id)["check"]["baseline"] == {"accepted": 0, "computed": 5}


def test_flow_sample_takes_last_week_otbor_decisions_evenly_by_category_and_pays_only_the_run_with_the_rules(
        user, admin, contour, monkeypatch):
    take, drop = answer(), reject("corporate_promo")
    tech, other = answer(category="technology"), answer(category="other")
    old = "Пилот SLB по заканчиванию двухнедельной давности"
    old_id = article(old, "SLB провела пилот интеллектуального заканчивания на трёх скважинах.")
    decide(monkeypatch, {old: tech})
    with connection.get_connection() as conn:
        conn.execute("UPDATE background_jobs SET finished_at = now() - interval '10 days' WHERE id = ("
                     "SELECT (otbor_recipe->>'job_id')::bigint FROM signals WHERE id = %s)", (_signal(old_id),))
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
    _list_check(monkeypatch, model, "otbor", action_id)

    assert sorted(call["input"].splitlines()[0] for call in model.calls) == sorted(f"Заголовок: {t}" for t in fresh)
    assert all(call["with"] for call in model.calls)
    flow = _set_check(admin, action_id)["check"]["flow"]
    assert (flow["total"], flow["changed"], flow["pct"]) == (6, 1, 16.7)
    assert flow["moves"] == [{"before": "брать, технология", "after": "не брать", "count": 1}]
    assert [(one["label"], one["before"], one["after"]) for one in flow["examples"]] == [
        ("Пилот SLB по интеллектуальному заканчиванию", "брать, технология", "не брать")]

    # Выборка меньше потока: поровну по категориям (бизнес, технология, «другое», «не брать»).
    _settings(admin, flow_sample_size=4)
    model = CheckModel(answers)
    _list_check(monkeypatch, model, "otbor", action_id)
    called = [call["input"].splitlines()[0].split(": ", 1)[1] for call in model.calls]
    assert len(called) == 4 and len([title for title in called if title in business]) == 1
    assert {"Пилот SLB по интеллектуальному заканчиванию", "Обзор рынка нефтесервиса Омана",
            "Котировки нефти на бирже"} < set(called)


class DedupJudge:
    """Подставной судья «Дедупа» в автопроверке: одно ли событие у пары (по заголовку карточки A), с правилом и
    без."""

    def __init__(self, answers, rule):
        self.answers, self.rule, self.calls = answers, rule, []

    def complete_json(self, instructions, user_input, schema, **kwargs):
        title = next(line.split(":", 1)[1].strip() for line in user_input.splitlines() if line.startswith("заголовок:"))
        with_rule = self.rule in instructions
        self.calls.append(with_rule)
        return AIResponse(data={"same_event": self.answers[title][with_rule], "reason": "так"}, model="test-dedup",
                          input_tokens=500, output_tokens=40)


def test_dedup_check_on_fewer_than_four_shifts_shows_no_visible_effect_and_approval_needs_a_reason(
        user, admin, contour, monkeypatch):
    titles = ["Контракт ADNOC на 40 скважин", "ADNOC Drilling: 40 скважин Хаил", "Пилот SLB в Омане",
              "Промышленный запуск SLB в Омане"]
    ids = {title: article(title, f"{title}. Подробности события.") for title in titles}
    decide(monkeypatch, {title: answer() for title in titles})
    signals = {title: _signal(ids[title]) for title in titles}
    _mark(admin, signals[titles[0]], verdict="merge_duplicate", duplicate_of_signal_id=signals[titles[1]])
    merged = _mark(admin, signals[titles[2]], verdict="merge_duplicate", duplicate_of_signal_id=signals[titles[3]])
    undone = api_request("POST", f"/api/feedback-journal/actions/{merged['action_id']}/undo", admin, None)
    assert undone.status_code == 200, undone.text
    rule = "Пилот и промышленный запуск: разные события."
    action_id = proposal("dedup", "same_event", rule)

    judge = DedupJudge({titles[0]: {False: False, True: True}, titles[1]: {False: False, True: True},
                        titles[2]: {False: False, True: True}, titles[3]: {False: False, True: True}}, rule)
    _list_check(monkeypatch, judge, "dedup", action_id)

    check = _set_check(admin, action_id)["check"]
    assert (check["rows"], check["toward"], check["away"], check["verdict"], check["p"]) == (2, 1, 1, "unseen", None)
    assert sorted(judge.calls) == [False, False, True, True]
    refused = api_request("POST", f"/api/feedback-journal/proposals/{action_id}/decision", admin,
                          {"decision": "approve"})
    assert (refused.status_code, refused.json()["detail"]) == (
        409, "Эффект не виден: согласовать можно, написав причину словами")


def test_summary_check_shows_before_and_after_next_to_the_expert_text_without_a_count(user, admin, contour,
                                                                                    monkeypatch):
    titles = {"Weatherford wins Oman contract": "Weatherford won a contract to drill 274 wells in Oman.",
              "SLB launches digital twin": "SLB launched a digital twin for drilling in October 2026."}
    ids = {title: article(title, text, language="en") for title, text in titles.items()}
    decide(monkeypatch, {title: answer() for title in titles})
    expert = {"Weatherford wins Oman contract": "Заказчик: оператор в Омане; Weatherford бурит 274 скважины.",
              "SLB launches digital twin": "Оператор получил цифровой двойник бурения от SLB."}
    for title, text in expert.items():
        _mark(admin, _signal(ids[title]), verdict="approved", corrected_thesis=text)
    rule = "Суть начинай с заказчика работ."
    action_id = proposal("summary", "summary", rule)

    model = CheckModel({title: ({"summary": f"Было: {title}"}, {"summary": f"Стало: {title}"}) for title in titles},
                       key="title:", rule=rule)
    _list_check(monkeypatch, model, "summary", action_id)

    check = _set_check(admin, action_id)["check"]
    assert (check["status"], check["no_count"], check["toward"], check["away"]) == ("done", True, 0, 0)
    # Числа нет: итог «эффект не виден», согласовать с причиной словами.
    assert check["verdict"] == "unseen"
    assert sorted((one["expert"], one["before"], one["after"]) for one in check["samples"]) == sorted(
        (expert[title], f"Было: {title}", f"Стало: {title}") for title in titles)


def test_search_check_compares_a_repeated_search_with_hints_and_without_against_the_top_list(user, admin, contour,
                                                                                            monkeypatch):
    tag(DRILLING)
    titles = ["Бурение на обсадной колонне в Омане", "Интеллектуальное заканчивание на шельфе",
              "Обычная новость о бурении"]
    ids = {title: article(title, f"{title}. Подробности события.") for title in titles}
    decide(monkeypatch, {title: answer(category="technology") for title in titles})
    signals = {title: _signal(ids[title]) for title in titles}
    with connection.get_connection() as conn:
        conn.execute("UPDATE signals SET theme = %s WHERE id = ANY(%s)", (DRILLING, list(signals.values())))
        conn.commit()
    _mark(admin, signals[titles[0]], verdict="strong_signal")
    _mark(admin, signals[titles[1]], verdict="approved")
    action_id = proposal("search", "topics", "бурение на обсадной колонне", topic=DRILLING)
    with connection.get_connection() as conn:
        urls = dict(conn.execute("SELECT s.id, a.url FROM signals s JOIN articles a ON a.id = s.origin_article_id"
                                 " WHERE s.id = ANY(%s)", (list(signals.values()),)).fetchall())

    class Search(SearchModel):
        def research_json(self, instructions, user_input, schema, **kwargs):
            hinted = "бурение на обсадной колонне" in user_input
            self.events = [event(titles[0], urls[signals[titles[0]]])] if hinted else [
                event(titles[1], urls[signals[titles[1]]])]
            return super().research_json(instructions, user_input, schema, **kwargs)

    search = Search([])
    monkeypatch.setattr(signal_research, "make_client", lambda offline=False: search)
    _list_check(monkeypatch, None, "search", action_id)

    assert len(search.calls) == 2
    check = _set_check(admin, action_id)["check"]
    assert (check["rows"], check["toward"], check["away"], check["unchanged"]) == (2, 1, 1, 0)
    assert check["verdict"] == "unseen"
    assert {(one["label"], one["with"], one["without"]) for one in check["samples"]} == {
        (titles[0], True, False), (titles[1], False, True)}
    assert all(row[0] is None and float(row[1]) > 0 for row in _usage("rule_check"))


def test_ceiling_postpones_checks_until_next_month_and_the_admin_sees_a_warning(user, admin, contour, monkeypatch):
    _settings(admin, monthly_ceiling_usd=1)
    with connection.get_connection() as conn:
        conn.execute("INSERT INTO ai_processing_runs (stage, provider, cost_usd, status) VALUES ('feedback_review',"
                     " 'openai', 2, 'ok')")
        conn.commit()
    action_id = proposal("card", "maturity", "PoC не промышленное внедрение.")

    assert rule_check.check_list("card", [action_id], slice_id=None)["status"] == "postponed"
    check = _set_check(admin, action_id)["check"]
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
    assert _set_check(admin, action_id)["check"]["status"] in ("queued", "done")


def test_first_monday_checks_the_whole_rule_set_of_each_agent_against_the_bare_instruction(user, admin, contour,
                                                                                          monkeypatch):
    titles = ["Контракт ADNOC на 40 скважин", "ADNOC Drilling: 40 скважин Хаил"]
    ids = {title: article(title, f"{title}. Подробности события.") for title in titles}
    decide(monkeypatch, {title: answer() for title in titles})
    _mark(admin, _signal(ids[titles[0]]), verdict="merge_duplicate", duplicate_of_signal_id=_signal(ids[titles[1]]))
    rule = "Один контракт оператора: одно событие."
    approved("dedup", "same_event", rule)
    _settings(admin, slice_weekday="1", slice_time="09:00")
    monday = datetime(2026, 12, 7, 9, 30, tzinfo=MSK)

    monkeypatch.setattr(feedback_slice, "_now", lambda: monday)
    # Срез этого понедельника тоже идёт (отметка администратора новая): его разбор улучшать нечего.
    monkeypatch.setattr(feedback_review, "make_client", lambda: RecordingModel(
        {"feedback_review": {"improvements": []}, "feedback_rules": {"rules": []}}))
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
    assert seed["approval"]["hint"] == "Проверки набора нет: предложение проверится в следующем недельном списке"

    # Проверка идёт только при сборке недельного списка: шаг планировщика предложение вне списка не проверяет.
    rule_check.scheduler_step(datetime.now(MSK), monthly=False)
    with connection.get_connection() as conn:
        assert conn.execute("SELECT count(*) FROM rule_checks").fetchone()[0] == 0


def test_otbor_check_compares_the_reject_reason_named_in_the_noise_mark(user, admin, contour, monkeypatch):
    title = "Реклама нового сервиса Halliburton"
    article_id = article(title, "Halliburton рассказывает о преимуществах своего сервиса без события и цифр.")
    decide(monkeypatch, {title: answer()})
    # «Шум» администратора с причиной справочника: эталон «не брать» с этой причиной («решение и причина», #133).
    _mark(admin, _signal(article_id), verdict="reject", reason="Корпоративное и реклама, события нет")
    _decided_long_ago()
    action_id = proposal("otbor", "decision", RULE)

    model = CheckModel({title: (answer(), reject("corporate_promo"))})
    _list_check(monkeypatch, model, "otbor", action_id)

    check = _set_check(admin, action_id)["check"]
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
    signal_id = _signal(article_id)
    with connection.get_connection() as conn:
        conn.execute("UPDATE signals SET theme = %s WHERE id = %s", (DRILLING, signal_id))
        conn.commit()
    _mark(admin, signal_id, verdict="strong_signal")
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
    _list_check(monkeypatch, None, "search", action_id)

    check = _set_check(admin, action_id)["check"]
    assert (check["rows"], check["toward"], check["away"], check["verdict"]) == (0, 0, 0, "unseen")
    assert "поиск не ответил" in check["note"]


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
    _list_check(monkeypatch, card_model, "card", stage_rule)

    assert sorted(call["with"] for call in card_model.calls) == [True, True]
    flow = _set_check(admin, stage_rule)["check"]["flow"]
    assert (flow["total"], flow["changed"], flow["pct"]) == (2, 1, 50.0)
    assert flow["moves"] == [{"before": "Стадия (зрелость): прототип", "after": "Стадия (зрелость): пилот/ОПИ",
                              "count": 1}]

    band_rule = proposal("scores", "criteria", "Контракт на сотни скважин: сильный сигнал.", category="business")
    scores_model = CheckModel({first: (None, scores(even("business", 96))),
                               second: (None, scores(even("business", 70)))}, rule="сотни скважин")
    _list_check(monkeypatch, scores_model, "scores", band_rule)

    assert sorted(call["with"] for call in scores_model.calls) == [True, True]
    flow = _set_check(admin, band_rule)["check"]["flow"]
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
    _list_check(monkeypatch, model, "summary", action_id)

    assert [call["with"] for call in model.calls] == [True, True]
    flow = _set_check(admin, action_id)["check"]["flow"]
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
    _list_check(monkeypatch, judge, "dedup", action_id)

    assert judge.calls == [True, True]
    flow = _set_check(admin, action_id)["check"]["flow"]
    assert (flow["total"], flow["changed"]) == (2, 1)
    assert flow["moves"] == [{"before": "разные события", "after": "одно событие", "count": 1}]
    assert [one["label"] for one in flow["examples"]] == [titles[0]]


def test_card_and_scores_checks_measure_the_field_and_the_band_against_accepted_answers(
        user, admin, pipeline, monkeypatch):
    from oiltech_digest.db import feedback_store
    from tests.card_pipeline_support import accepted, card_answer, even, fill_cards, run_scores, scores

    title = "Контракт Weatherford в Омане"
    text = "Weatherford получила контракт на бурение 274 скважин в Омане. SLB подписала контракт 24 сентября 2026."
    ids, _ = accepted(monkeypatch, {title: answer(industry="oilfield_services")}, {title: text})
    fill_cards(monkeypatch, {title: card_answer(maturity="прототип")})
    run_scores(monkeypatch, {title: scores(even("business", 70))})
    signal_id = _signal(ids[title])
    _decided_long_ago()

    # Согласованное улучшение карточки: стадия «пилот/ОПИ» вместо «прототип» агента (эталон «Карточки»).
    from oiltech_digest import feedback_review

    card = feedback_store.review_cards([signal_id])[signal_id]
    change = feedback_review._change("technology_maturity", {"technology_maturity": "пилот/ОПИ"}, card,
                                     quote="уже пилот", event_ids=[])
    improvement = feedback_store.create_action("signal_proposal", "pending", signal_id=signal_id,
                                               details={"changes": [change]})
    api_send("POST", f"/api/feedback-journal/proposals/{improvement}/decision", admin, {"decision": "approve"})
    stage_rule = proposal("card", "maturity", "Испытание у оператора: пилот/ОПИ.")
    card_model = CheckModel({title: (card_answer(maturity="прототип"), card_answer(maturity="пилот/ОПИ"))},
                            rule="Испытание у оператора")
    from oiltech_digest import signal_card

    monkeypatch.setattr(signal_card, "make_client", lambda: card_model)
    _list_check(monkeypatch, card_model, "card", stage_rule)
    check = _set_check(admin, stage_rule)["check"]
    assert (check["rows"], check["toward"], check["away"], check["baseline"]) == (
        1, 1, 0, {"accepted": 1, "computed": 0})

    # Оценка администратора «Сильный сигнал» при ступени «полезный»: эталон баллов.
    _mark(admin, signal_id, verdict="strong_signal")
    band_rule = proposal("scores", "criteria", "Контракт на сотни скважин: сильный сигнал.", category="business")
    scores_model = CheckModel({title: (scores(even("business", 70)), scores(even("business", 96)))},
                              rule="сотни скважин")
    _list_check(monkeypatch, scores_model, "scores", band_rule)
    check = _set_check(admin, band_rule)["check"]
    assert (check["rows"], check["toward"], check["away"]) == (1, 1, 0)
    [sample] = check["samples"]
    assert (sample["expected"], sample["before"], sample["after"]) == ("strong", "useful", "strong")
    assert [call["with"] for call in scores_model.calls] == [True]
