"""Решения по предложениям правил: HTTP API платформы на тестовой базе.

Предложение правила ждёт администратора в «Ждут решения». «Согласовать» выпускает новую версию набора правил агента
сразу, отменённое решение делает действующей прежнюю; больше 20 действующих правил у агента согласовать нельзя.
Согласовать можно по итогу проверки набора агента: «лучше» сразу, «хуже» нельзя, «эффект не виден» с причиной словами, а
при сдвиге потока больше порога сначала разметка расхождений. Прошлые сигналы при согласовании и отмене не
пересчитываются, модели после сборки списка не зовутся.
"""

from __future__ import annotations

from oiltech_digest.db import connection, rejected_meanings_store
from tests.digest_user_path_support import issue  # noqa: F401: фикстура
from tests.expert_rules_support import acting, agent_rules, approve, checked, decide, proposal, take_back
from tests.os_journal_support import business, cards, decision, outcomes, settings, waiting

STAGE_HINTS = ("«expected to contribute» значит ожидаемый, не подтверждённый эффект; «evaluate feasibility» значит "
               "применимость ещё оценивается; «PoC» не промышленное внедрение.")
REVIEW = "Обзор рынка одной технологии относится к теме рынка."


def _approval(person, action_id: int) -> dict:
    return decision(person, f"rule:{action_id}")["approval"]


def test_approval_issues_a_new_rule_set_version_and_taking_it_back_makes_the_previous_one_current(issue):
    admin, colleague = issue["admin"], issue["colleague"]
    first = proposal("card", "maturity", STAGE_HINTS)
    second = proposal("card", "theme", REVIEW, category="business")
    checked(first)
    checked(second)

    settings(admin, tab_visible_to="all")
    pending = decision(colleague, f"rule:{first}")
    assert (pending["outcome"], pending["can_decide"], pending["agent"]) == (None, False, "card")
    assert (pending["rule"]["step_label"], pending["rule"]["text"]) == ("стадия", STAGE_HINTS)
    assert pending["approval"]["verdict"] == "better" and decision(admin, f"rule:{first}")["can_decide"] is True

    assert approve(admin, first)["version"] == 1
    assert approve(admin, second)["version"] == 2
    card = agent_rules("card")
    assert (card["version"], [(rule["step"], rule["category"], rule["text"]) for rule in card["rules"]]) == (
        2, [("maturity", None, STAGE_HINTS), ("theme", "business", REVIEW)])

    assert take_back(admin, second).status_code == 200

    # Последнее согласование снято: снова действует прежняя версия, а не новая с тем же составом.
    assert (agent_rules("card")["version"], acting("card")) == (1, [STAGE_HINTS])
    assert outcomes(admin) == {f"rule:{first}": "approve", f"rule:{second}": None}
    assert take_back(admin, first).status_code == 200
    assert acting("card") == []
    # Следующее согласование: новый номер версии, прежние номера не переиспользуются.
    third = proposal("card", "region", "Регион события: по месту работ, а не по штаб-квартире заказчика.")
    checked(third)
    assert approve(admin, third)["version"] == 3


def test_more_than_twenty_active_rules_of_an_agent_cannot_be_approved_but_a_merge_can(issue):
    admin = issue["admin"]
    for number in range(20):
        action_id = proposal("otbor", "decision", f"Правило отбора номер {number + 1}: брать отчёт о бурении.")
        checked(action_id, "otbor")
        approve(admin, action_id)
    rules = agent_rules("otbor")["rules"]
    assert len(rules) == 20

    extra = proposal("otbor", "decision", "Двадцать первое правило: брать итоги тендеров на бурение.")
    checked(extra, "otbor")
    refused = decide(admin, extra)
    assert refused.status_code == 409 and "не больше 20" in refused.json()["detail"]
    assert outcomes(admin)[f"rule:{extra}"] is None

    merge = proposal("otbor", "decision", "Брать отчёты о бурении и итоги тендеров на бурение.", kind="merge",
                     replaces=(rules[0]["id"], rules[1]["id"]))
    checked(merge, "otbor")
    assert approve(admin, merge)["version"] == 21
    assert len(acting("otbor")) == 19
    assert approve(admin, extra)["version"] == 22


WORSE = "Набор правил агента на эталоне хуже: отклоните лишнее, через неделю набор проверится заново"
NO_CHECK = ("Проверки набора нет: предложение пойдёт во вход следующего недельного сведения; согласовать можно, "
            "если сведение его повторит")
REASON = "Эффект не виден: согласовать можно, написав причину словами"


def test_approval_follows_the_verdict_of_the_check_of_the_agent_set(issue):
    admin = issue["admin"]
    better = proposal("scores", "criteria", "Рекорд компании не новизна для отрасли.")
    worse = proposal("scores", "criteria", "Сумма договора не эффект для заказчика.")
    unseen = proposal("scores", "criteria", "Пилот без заказчика: зрелость ниже внедрения.")
    outside = proposal("scores", "criteria", "Бренд подрядчика не повышает балл.")
    checked(better, "scores", toward=6, away=1)
    checked(worse, "scores", toward=0, away=5)
    checked(unseen, "scores", toward=3, away=2, flow={"total": 100, "changed": 2, "pct": 2.0, "moves": [],
                                                      "discrepancies": []})

    assert _approval(admin, better) == {"verdict": "better", "allowed": True, "needs_reason": False, "labels_needed": 0,
                                        "hint": None}
    assert _approval(admin, worse)["allowed"] is False
    assert _approval(admin, unseen)["needs_reason"] is True
    for action_id, refusal in ((worse, WORSE), (outside, NO_CHECK), (unseen, REASON)):
        refused = decide(admin, action_id)
        assert (refused.status_code, refused.json()["detail"]) == (409, refusal)
        assert outcomes(admin)[f"rule:{action_id}"] is None
    assert agent_rules("scores")["version"] == 0

    reason = "Правило из выпуска эксперта: пилот не внедрение."
    assert approve(admin, better)["version"] == 1
    assert approve(admin, unseen, reason=reason)["version"] == 2
    assert decision(admin, f"rule:{unseen}")["outcome"]["reason"] == reason


def test_a_big_flow_shift_without_visible_effect_is_labelled_first_and_the_labels_go_into_the_test(issue):
    """«Эффект не виден» и сдвиг больше 5% решений потока: сначала администратор размечает все показанные расхождения
    («верно новое решение», «верно прежнее», «оба неверны»); разметка идёт в тест как строки эталона («оба неверны» не
    сдвиг), итог пересчитывает код, модели не зовутся."""
    admin, colleague = issue["admin"], issue["colleague"]
    action_id = proposal("otbor", "decision", "Рядовой контракт на сервис без новизны: не брать.")
    moved = [{"key": f"flow:{number}", "signal_id": number, "label": f"Контракт №{number}",
              "before": "брать, бизнес", "after": "не брать"} for number in (101, 102, 103)]
    check_id = checked(action_id, "otbor", toward=2, away=0, flow={
        "total": 50, "changed": 3, "sample_pct": 6.0, "pct": 6.0,
        "moves": [{"before": "брать, бизнес", "after": "не брать", "count": 3}], "discrepancies": moved})
    jobs_before = _jobs()

    found = _approval(admin, action_id)
    assert (found["allowed"], found["labels_needed"]) == (False, 3)
    assert decide(admin, action_id, reason="Рядовое не сигнал").status_code == 409
    answers = {"labels": [{"key": "flow:101", "answer": "new"}, {"key": "flow:102", "answer": "new"},
                          {"key": "flow:103", "answer": "neither"}]}
    path = f"/api/feedback-journal/checks/{check_id}/labels"
    assert colleague.post(path, json=answers).status_code == 403
    assert admin.post(path, json={"labels": [{"key": "flow:999", "answer": "new"}]}).status_code == 409
    assert admin.post(path, json={"labels": [{"key": "flow:101", "answer": "maybe"}]}).status_code == 422

    # Первая разметка: «верно прежнее» у третьего расхождения: 4 к 1, эффект по-прежнему не виден.
    first = {"labels": [*answers["labels"][:2], {"key": "flow:103", "answer": "old"}]}
    assert admin.post(path, json=first).status_code == 200
    assert _approval(admin, action_id)["verdict"] == "unseen"

    # Разметку поправили: 2 к 0 по эталону и два верных новых решения потока: 4 к 0, «лучше» без причины.
    assert admin.post(path, json=answers).status_code == 200
    view = waiting(admin)["checks"][str(check_id)]
    assert (view["toward_total"], view["away_total"], view["answers"]["flow:103"]) == (4, 0, "neither")
    found = _approval(admin, action_id)
    assert (found["verdict"], found["allowed"], found["needs_reason"]) == ("better", True, False)
    assert approve(admin, action_id)["version"] == 1
    assert _jobs() == jobs_before


def test_decision_and_label_bodies_have_size_limits(issue):
    admin = issue["admin"]
    action_id = proposal("otbor", "decision", "Рядовой контракт на сервис без новизны: не брать.")
    check_id = checked(action_id, "otbor")
    too_many = {"labels": [{"key": f"flow:{number}", "answer": "new"} for number in range(21)]}
    assert admin.post(f"/api/feedback-journal/checks/{check_id}/labels", json=too_many).status_code == 422
    assert admin.post(f"/api/feedback-journal/checks/{check_id}/labels",
                      json={"labels": [{"key": "x" * 61, "answer": "new"}]}).status_code == 422
    assert decide(admin, action_id, reason="п" * 1001).status_code == 422


def test_dismissing_a_rule_proposal_remembers_its_meaning(issue):
    """У предложения правила только «Согласовать» и «Отклонить»: отклонённое запоминается, еженедельный разбор его больше
    не предлагает, пока его не вернут из истории."""
    admin = issue["admin"]
    card_rule = proposal("card", "maturity", "PoC не промышленное внедрение.", quote="PoC")
    checked(card_rule)
    assert decide(admin, card_rule, "modify").status_code == 422

    dismissed = decide(admin, card_rule, "dismiss")

    assert (dismissed.status_code, dismissed.json()["status"]) == (200, "dismissed")
    assert acting("card") == [] and outcomes(admin) == {f"rule:{card_rule}": "dismiss"}
    [meaning] = rejected_meanings_store.active()
    assert (meaning["text"], meaning["proposal_id"]) == ("PoC не промышленное внедрение.", card_rule)


def test_rule_decisions_and_labels_are_admin_only(issue):
    admin, colleague = issue["admin"], issue["colleague"]
    action_id = proposal("dedup", "same_event", "Пилот и промышленный запуск: разные события.")
    check_id = checked(action_id, "dedup", rows=4, toward=1, away=0)

    assert decide(colleague, action_id).status_code == 403
    assert colleague.post(f"/api/feedback-journal/checks/{check_id}/labels",
                          json={"labels": [{"key": "flow:1", "answer": "new"}]}).status_code == 403
    # Проверки заново по кнопке нет: после сборки списка модели не зовутся.
    assert admin.post(f"/api/feedback-journal/proposals/{action_id}/check").status_code == 404
    approve(admin, action_id, reason="Пилот и запуск эксперт считает разными событиями.")
    assert take_back(colleague, action_id).status_code == 403
    assert acting("dedup") == ["Пилот и промышленный запуск: разные события."]


def test_approval_and_its_undoing_do_not_recompute_past_signals(issue):
    admin = issue["admin"]
    signal_id = business(issue["a"]["hi"], technology_maturity="прототип", score_band="useful", score=70)
    before = cards(admin)[signal_id]
    jobs_before = _jobs()
    action_id = proposal("card", "maturity", "PoC не промышленное внедрение.")
    checked(action_id)

    approve(admin, action_id)
    assert take_back(admin, action_id).status_code == 200
    after = cards(admin)[signal_id]
    assert {key: after[key] for key in ("technology_maturity", "score", "maturity")} == {
        key: before[key] for key in ("technology_maturity", "score", "maturity")}
    # Ни согласование, ни отмена задач агентам не ставят: правило действует для новых вызовов.
    assert _jobs() == jobs_before


def _jobs() -> list[tuple[str, int]]:
    with connection.get_connection() as conn:
        return conn.execute("SELECT kind, count(*) FROM background_jobs GROUP BY kind ORDER BY kind").fetchall()
