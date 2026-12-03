"""Правила эксперта, шов 1: HTTP API платформы на тестовой базе.

Предложение правила ждёт решения администратора в журнале ОС. «Согласовать» выпускает новую версию набора правил агента
сразу, откат делает действующей прежнюю; больше 20 действующих правил у агента согласовать нельзя. Согласовать можно по
итогу проверки набора агента: «лучше» сразу, «хуже» нельзя, «эффект не виден» с причиной словами, а при сдвиге потока
больше порога сначала разметка расхождений. Решения, разметка и откат только у администратора. Прошлые сигналы при
согласовании и откате не пересчитываются, модели после сборки списка не зовутся.
"""

from __future__ import annotations

from oiltech_digest.db import connection
from tests.digest_user_path_support import issue  # noqa: F401: фикстура
from tests.expert_rules_support import agent_rules, approve, checked, decide, proposal, rollback
from tests.os_journal_support import business, cards, entry, journal

STAGE_HINTS = ("«expected to contribute» значит ожидаемый, не подтверждённый эффект; «evaluate feasibility» значит "
               "применимость ещё оценивается; «PoC» не промышленное внедрение.")


def _labels(found: dict) -> list[str]:
    return [step["label"] for step in found["path"]]


def test_approval_issues_a_new_rule_set_version_and_rollback_makes_the_previous_one_current(issue):
    admin, colleague = issue["admin"], issue["colleague"]
    first = proposal("card", "maturity", STAGE_HINTS)
    second = proposal("card", "theme", "Обзор рынка одной технологии относится к теме рынка.", category="business")
    checked(first)
    checked(second)

    pending = entry(colleague, f"action:{first}")
    assert (pending["kind"], pending["status"], pending["can_decide"]) == ("rule_proposal", "pending", False)
    assert (pending["rule"]["agent_label"], pending["rule"]["step_label"], pending["rule"]["text"]) == (
        "«Карточка»", "стадия", STAGE_HINTS)
    assert pending["approval"]["verdict"] == "better" and entry(admin, f"action:{first}")["can_decide"] is True

    assert approve(admin, first)["version"] == 1
    assert approve(admin, second)["version"] == 2
    card = agent_rules(colleague, "card")
    assert card["version"] == 2
    assert [(rule["step"], rule["category"], rule["text"]) for rule in card["rules"]] == [
        ("maturity", None, STAGE_HINTS), ("theme", "business", "Обзор рынка одной технологии относится к теме рынка.")]
    applied = entry(admin, f"action:{second}")
    assert (applied["status"], applied["version"], applied["can_rollback"]) == ("applied", 2, True)
    assert _labels(applied)[1:] == ["Согласовано", "Применено системой: версия 2 набора правил агента «Карточка»"]
    # Откатить можно только действующую версию.
    assert entry(admin, f"action:{first}")["can_rollback"] is False
    assert rollback(admin, first).status_code == 409
    # Без подтверждения откат не идёт: правила версии перестали бы действовать, вернуть их можно только новым
    # предложением.
    assert rollback(admin, second, confirm=False).status_code == 409
    assert applied["rollback"] == {"agent_label": "«Карточка»", "from_version": 2, "to_version": 1,
                                   "stops": [{"id": applied["rollback"]["stops"][0]["id"],
                                              "text": "Обзор рынка одной технологии относится к теме рынка."}]}

    response = rollback(admin, second)
    assert response.status_code == 200, response.text
    assert (response.json()["from_version"], response.json()["to_version"]) == (2, 1)
    card = agent_rules(colleague, "card")
    assert (card["version"], [rule["text"] for rule in card["rules"]]) == (1, [STAGE_HINTS])
    undone = entry(admin, f"action:{second}")
    assert (undone["status"], _labels(undone)[-1]) == ("undone", "Откат: действует версия 1 вместо 2")
    assert entry(admin, f"action:{first}")["can_rollback"] is True
    assert rollback(admin, first).json()["to_version"] == 0
    assert agent_rules(colleague, "card")["rules"] == []
    # Следующее согласование: новый номер версии, прежние номера не переиспользуются.
    third = proposal("card", "region", "Регион события: по месту работ, а не по штаб-квартире заказчика.")
    checked(third)
    assert approve(admin, third)["version"] == 3


def test_more_than_twenty_active_rules_of_an_agent_cannot_be_approved_but_a_merge_can(issue):
    admin = issue["admin"]
    approved = []
    for number in range(20):
        action_id = proposal("otbor", "decision", f"Правило отбора номер {number + 1}: брать отчёт о бурении.")
        checked(action_id, "otbor")
        approve(admin, action_id)
        approved.append(action_id)
    rules = agent_rules(admin, "otbor")["rules"]
    assert len(rules) == 20

    extra = proposal("otbor", "decision", "Двадцать первое правило: брать итоги тендеров на бурение.")
    checked(extra, "otbor")
    refused = decide(admin, extra)
    assert refused.status_code == 409
    assert "не больше 20" in refused.json()["detail"]
    assert entry(admin, f"action:{extra}")["status"] == "pending"

    merge = proposal("otbor", "decision", "Брать отчёты о бурении и итоги тендеров на бурение.", kind="merge",
                     replaces=(rules[0]["id"], rules[1]["id"]))
    checked(merge, "otbor")
    assert approve(admin, merge)["version"] == 21
    assert len(agent_rules(admin, "otbor")["rules"]) == 19
    assert approve(admin, extra)["version"] == 22


WORSE = "Набор правил агента на эталоне хуже: отклоните лишнее, через неделю набор проверится заново"
NO_CHECK = "Проверки набора нет: предложение проверится в следующем недельном списке"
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

    assert entry(admin, f"action:{better}")["approval"] == {
        "verdict": "better", "allowed": True, "needs_reason": False, "labels_needed": 0, "hint": None}
    assert entry(admin, f"action:{worse}")["approval"]["allowed"] is False
    assert entry(admin, f"action:{unseen}")["approval"]["needs_reason"] is True
    for action_id, refusal in ((worse, WORSE), (outside, NO_CHECK), (unseen, REASON)):
        refused = decide(admin, action_id)
        assert (refused.status_code, refused.json()["detail"]) == (409, refusal)
        assert entry(admin, f"action:{action_id}")["status"] == "pending"
    assert agent_rules(admin, "scores")["version"] == 0

    assert approve(admin, better)["version"] == 1
    assert approve(admin, unseen, reason="Правило из выпуска эксперта: пилот не внедрение.")["version"] == 2
    assert _labels(entry(admin, f"action:{unseen}"))[1] == (
        "Согласовано при «эффект не виден»: «Правило из выпуска эксперта: пилот не внедрение.»")


def test_a_big_flow_shift_without_visible_effect_is_labelled_first_and_the_labels_go_into_the_test(issue):
    """«Эффект не виден» и сдвиг больше 5% решений потока: сначала администратор размечает расхождения («новое
    решение верно?»); разметка идёт в тест как строки эталона, итог пересчитывает код, модели не зовутся."""
    admin, colleague = issue["admin"], issue["colleague"]
    action_id = proposal("otbor", "decision", "Рядовой контракт на сервис без новизны: не брать.")
    moved = [{"key": f"flow:{number}", "signal_id": number, "label": f"Контракт №{number}",
              "before": "брать, бизнес", "after": "не брать"} for number in (101, 102, 103)]
    check_id = checked(action_id, "otbor", toward=2, away=0, flow={
        "total": 50, "changed": 3, "pct": 6.0, "moves": [{"before": "брать, бизнес", "after": "не брать", "count": 3}],
        "discrepancies": moved})
    jobs_before = _jobs()

    found = entry(admin, f"action:{action_id}")["approval"]
    assert (found["allowed"], found["labels_needed"]) == (False, 3)
    [set_check] = [row for row in journal(admin, tab="rules", week="all") if row["kind"] == "list_check"]
    assert (set_check["can_label"], set_check["check"]["labels_needed"]) == (True, 3)
    assert [row["can_label"] for row in journal(colleague, tab="rules", week="all") if row["kind"] == "list_check"] == [
        False]
    assert found["hint"] == "Сдвиг потока 6% больше 5%: сначала разметьте расхождения, осталось 3 из 3"
    assert decide(admin, action_id, reason="Рядовое не сигнал").status_code == 409
    labels = {"labels": [{"key": one["key"], "correct": True} for one in moved]}
    assert colleague.post(f"/api/feedback-journal/checks/{check_id}/labels", json=labels).status_code == 403
    alien = admin.post(f"/api/feedback-journal/checks/{check_id}/labels",
                       json={"labels": [{"key": "flow:999", "correct": True}]})
    assert alien.status_code == 409

    labelled = admin.post(f"/api/feedback-journal/checks/{check_id}/labels", json=labels)
    assert labelled.status_code == 200, labelled.text

    # 2 к 0 по эталону и 3 верных новых решения потока: 5 к 0, «лучше» без причины.
    found = entry(admin, f"action:{action_id}")["approval"]
    assert (found["verdict"], found["allowed"], found["needs_reason"]) == ("better", True, False)
    assert approve(admin, action_id)["version"] == 1
    assert _jobs() == jobs_before


def test_rule_proposal_has_only_approve_and_dismiss_and_dismiss_remembers_the_meaning(issue):
    """У предложения правила только «Согласовать» и «Отклонить» (ОС v2): формулировку администратор не меняет;
    отклонённое запоминается отклонённым смыслом, его видно в «Истории» с «Вернуть в предложения»."""
    admin = issue["admin"]
    card_rule = proposal("card", "maturity", "PoC не промышленное внедрение.", event_ids=(), quote="PoC")
    checked(card_rule)

    for body in ({"decision": "modify", "text": "PoC и пилот: не промышленное внедрение."},
                 {"decision": "approve", "text": "Другой текст"}):
        refused = admin.post(f"/api/feedback-journal/proposals/{card_rule}/decision", json=body)
        assert (refused.status_code, refused.json()["detail"]) == (
            409, "у предложения правила только «Согласовать» и «Отклонить»")
    assert agent_rules(admin, "card")["rules"] == []

    dismissed = decide(admin, card_rule, "dismiss")
    assert dismissed.status_code == 200, dismissed.text
    assert dismissed.json()["status"] == "dismissed"
    row = entry(admin, f"action:{card_rule}")
    assert (row["status"], row["status_label"], row["path"], row["can_decide"]) == ("dismissed", "отклонено", [], False)
    [meaning] = admin.get("/api/feedback-journal/week", params={"week": "all"}).json()["meanings"]
    assert (meaning["rule"]["text"], meaning["rule"]["agent_label"], meaning["proposal_id"], meaning["can_return"]) == (
        "PoC не промышленное внедрение.", "«Карточка»", card_rule, True)


def test_rule_decisions_labels_and_rollback_are_admin_only_and_the_rules_are_visible_to_all(issue):
    admin, colleague = issue["admin"], issue["colleague"]
    action_id = proposal("dedup", "same_event", "Пилот и промышленный запуск: разные события.")
    check_id = checked(action_id, "dedup", rows=4, toward=1, away=0)

    assert decide(colleague, action_id).status_code == 403
    assert rollback(colleague, action_id).status_code == 403
    assert colleague.post(f"/api/feedback-journal/checks/{check_id}/labels",
                          json={"labels": [{"key": "flow:1", "correct": True}]}).status_code == 403
    # Проверки заново по кнопке нет: после сборки списка модели не зовутся.
    assert admin.post(f"/api/feedback-journal/proposals/{action_id}/check").status_code == 404
    approve(admin, action_id, reason="Пилот и запуск эксперт считает разными событиями.")
    assert rollback(colleague, action_id).status_code == 403

    seen = agent_rules(colleague, "dedup")
    assert (seen["label"], seen["version"], [rule["text"] for rule in seen["rules"]]) == (
        "«Дедуп»", 1, ["Пилот и промышленный запуск: разные события."])
    assert colleague.get("/api/feedback-journal/rules").json()["can_rollback"] is False
    assert [row["key"] for row in journal(colleague, agent="dedup", kind="rule_proposal")] == [f"action:{action_id}"]


def test_approval_and_rollback_do_not_recompute_past_signals(issue):
    admin = issue["admin"]
    signal_id = business(issue["a"]["hi"], technology_maturity="прототип", score_band="useful", score=70)
    before = cards(admin)[signal_id]
    jobs_before = _jobs()
    action_id = proposal("card", "maturity", "PoC не промышленное внедрение.")
    checked(action_id)

    approve(admin, action_id)
    assert rollback(admin, action_id).status_code == 200
    after = cards(admin)[signal_id]
    assert {key: after[key] for key in ("technology_maturity", "score", "maturity")} == {
        key: before[key] for key in ("technology_maturity", "score", "maturity")}
    # Ни согласование, ни откат задач агентам не ставят: правило действует для новых вызовов.
    assert _jobs() == jobs_before


def _jobs() -> list[tuple[str, int]]:
    with connection.get_connection() as conn:
        return conn.execute("SELECT kind, count(*) FROM background_jobs GROUP BY kind ORDER BY kind").fetchall()
