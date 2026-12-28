"""Раздел «Ждут решения» экрана «Обратная связь»: HTTP API платформы на тестовой базе.

Один ответ несёт всё, что ждёт администратора: предложения правил с проверкой и отметками, на которых они стоят,
предупреждения сторожа, правки участников, выборку на просмотр и отклики потребителя. Решённое остаётся в ответе до
следующего еженедельного разбора, и решение можно взять назад.
"""

from __future__ import annotations

from oiltech_digest import exchange_packages, feedback_slice
from oiltech_digest.db import connection, feedback_store
from tests.digest_user_path_support import SEPT
from tests.digest_user_path_support import issue  # noqa: F401: фикстура
from tests.exchange_consumer import reactions
from tests.exchange_support import HEADERS, exchange, point  # noqa: F401: фикстура
from tests.expert_rules_support import agent_rules, alarm, approve, approved, checked, decide, proposal
from tests.os_journal_support import business, cards, settings
from tests.os_v2_support import mark, marks_contour  # noqa: F401: фикстура
from tests.otbor_support import contour  # noqa: F401: фикстура

ROUTINE = "Рядовой контракт на сервис без новизны: не брать."
DIGESTS = "Подборки новостей не брать."
DAY = "2026-10-06"


def waiting(person) -> dict:
    response = person.get("/api/feedback-journal/waiting")
    assert response.status_code == 200, response.text
    return response.json()


def decision(person, key: str) -> dict:
    [found] = [one for one in waiting(person)["decisions"] if one["key"] == key]
    return found


def react(exchange, number: int, items) -> None:
    sealed = exchange.consumer.seal(reactions(number, items))
    answer = exchange.consumer.send_reactions(point(), HEADERS, number, sealed)
    assert answer.status_code == 200, answer.text


def test_everything_that_waits_for_the_admin_comes_in_one_answer(exchange, marks_contour):
    admin, colleague = exchange.admin, exchange.colleague
    settings(admin, tab_visible_to="all")
    signal_id, edited = business(exchange.a["hi"]), business(exchange.a["mid"], region="Россия")
    event = mark(admin, signal_id, verdict="overrated", reason="Рядовой контракт, новизны нет.")["event_id"]
    rule = proposal("otbor", "decision", ROUTINE, category="business", event_ids=(event,), quote="Рядовой контракт")
    check = checked(rule, "otbor")
    approved("card", "theme", "Обзор рынка одной технологии: тема рынка.")
    shifted = alarm("card")
    mark(colleague, edited, verdict="approved", attributes={"region": "Европа"})
    exchange_packages.build_addition([signal_id], SEPT, by="test")
    exchange.take()
    react(exchange, 1, [(signal_id, "few_facts", True, DAY)])

    found = waiting(admin)

    by_kind = {one["kind"]: one for one in found["decisions"] if one["outcome"] is None}
    assert list(by_kind) == ["rule", "alarm", "edit", "reaction"]
    first = by_kind["rule"]
    assert (first["key"], first["agent"], first["rule"]["text"], first["rule"]["category"], first["check_id"]) == (
        f"rule:{rule}", "otbor", ROUTINE, "business", check)
    assert (first["approval"]["allowed"], first["outcome"], first["can_decide"]) == (True, None, True)
    # Откуда правило: отметка, её карточка и слова эксперта.
    [source] = first["basis"]
    assert (source["mark"], source["signal_id"], source["quote"]) == (event, signal_id, "Рядовой контракт")
    assert found["checks"][str(check)]["verdict"] == "better"
    assert (by_kind["alarm"]["key"], by_kind["alarm"]["agent"]) == (f"alarm:{shifted}", "card")
    [stopped] = by_kind["alarm"]["rollback"]["stops"]
    assert stopped["text"] == "Обзор рынка одной технологии: тема рынка."
    [change] = by_kind["edit"]["changes"]
    assert (by_kind["edit"]["signal_id"], change["label"], change["previous"], change["shown"]) == (
        edited, "Регион", "Россия", "Европа")
    assert (by_kind["reaction"]["signal_id"], by_kind["reaction"]["result"]) == (signal_id, "Мало фактов: 1")
    # Числа на разделах: отклики к сведению и в решения не входят; «Оценка завышена» не применилась (баллов ещё нет), это
    # тоже строка «Уже применено»; правило в истории одно.
    assert found["counts"] == {"waiting": 3, "applied": 1, "rules": 1}
    assert found["next_slice_at"] > found["now"]

    # Участник видит, что ждёт, но не решает, и откликов потребителя не видит.
    seen = [one for one in waiting(colleague)["decisions"] if one["outcome"] is None]
    assert [one["kind"] for one in seen] == ["rule", "alarm", "edit"] and not any(one["can_decide"] for one in seen)
    settings(admin, tab_visible_to="admin")
    assert colleague.get("/api/feedback-journal/waiting").status_code == 403


def take_back(person, action_id: int):
    return person.post(f"/api/feedback-journal/proposals/{action_id}/undo")


def outcomes(person) -> dict[str, str | None]:
    return {one["key"]: one["outcome"] and one["outcome"]["id"] for one in waiting(person)["decisions"]}


def acting(person, agent: str) -> list[str]:
    return [rule["text"] for rule in agent_rules(person, agent)["rules"]]


def new_list() -> None:
    """Пришёл следующий список правил: еженедельный разбор закончился."""
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    number = feedback_store.create_slice(trigger="schedule", status="running", window_from=now, window_to=now)
    feedback_store.finish_slice(number, status="done", details={"rejected": []})


def test_a_decision_stays_with_its_outcome_and_can_be_taken_back(issue):
    admin, colleague = issue["admin"], issue["colleague"]
    first, second = proposal("otbor", "decision", ROUTINE), proposal("otbor", "decision", DIGESTS)
    checked(first, "otbor", also=(second,))
    approve(admin, first)
    assert decide(admin, second, "dismiss").status_code == 200
    assert outcomes(admin) == {f"rule:{first}": "approve", f"rule:{second}": "dismiss"}
    assert waiting(admin)["counts"]["waiting"] == 0
    assert take_back(colleague, first).status_code == 403 and take_back(admin, 9999).status_code == 404

    taken = [take_back(admin, one) for one in (first, second)]

    assert [response.status_code for response in taken] == [200, 200], [response.text for response in taken]
    # Оба снова ждут с той же проверкой: правило не действует, отклонённый смысл не запомнен.
    assert outcomes(admin) == {f"rule:{first}": None, f"rule:{second}": None}
    assert acting(admin, "otbor") == []
    assert take_back(admin, first).status_code == 409
    approve(admin, second)
    approve(admin, first)
    assert acting(admin, "otbor") == [DIGESTS, ROUTINE]


def test_taking_back_an_earlier_approval_keeps_what_was_approved_after_it(issue):
    """Согласовали два правила подряд, а назад берут первое: второе остаётся, а прежнее, которое первое уточнило,
    возвращается."""
    admin = issue["admin"]
    approved("otbor", "decision", DIGESTS)
    [old] = agent_rules(admin, "otbor")["rules"]
    wider, other = "Подборки и дайджесты новостей не брать.", ROUTINE
    first = proposal("otbor", "decision", wider, kind="refine", replaces=(int(old["id"]),))
    second = proposal("otbor", "decision", other)
    checked(first, "otbor", also=(second,))
    approve(admin, first)
    approve(admin, second)
    assert acting(admin, "otbor") == [wider, other]

    assert take_back(admin, first).status_code == 200

    assert sorted(acting(admin, "otbor")) == sorted([DIGESTS, other])
    assert decision(admin, f"rule:{first}")["approval"]["allowed"] is True


def test_only_a_decision_on_the_current_list_can_be_taken_back(issue):
    """Пришёл следующий список: прежние решения ушли в историю, правило оттуда возвращают и убирают там."""
    admin = issue["admin"]
    rule = proposal("otbor", "decision", ROUTINE)
    checked(rule, "otbor")
    approve(admin, rule)
    new_list()

    refused = take_back(admin, rule)

    assert (refused.status_code, refused.json()["detail"]) == (
        409, "решение по прошлому списку: убрать или вернуть правило можно в «Истории правил»")
    assert outcomes(admin) == {} and acting(admin, "otbor") == [ROUTINE]


def test_a_decided_edit_can_be_taken_back_and_waits_again(issue, marks_contour):
    admin, colleague, a = issue["admin"], issue["colleague"], issue["a"]
    first, second = business(a["hi"], region="Россия"), business(a["mid"], region="Россия")
    for signal_id in (first, second):
        mark(colleague, signal_id, verdict="approved", attributes={"region": "Европа"})
    keys = {one["signal_id"]: one["id"] for one in waiting(admin)["decisions"]}
    assert decide(admin, keys[first]).status_code == 200
    assert decide(admin, keys[second], "dismiss").status_code == 200
    assert cards(admin)[first]["region"] == "Европа"
    assert sorted(outcomes(admin).values()) == ["accept", "reject"]

    assert [take_back(admin, keys[one]).status_code for one in (first, second)] == [200, 200]

    assert cards(admin)[first]["region"] == "Россия"
    assert set(outcomes(admin).values()) == {None}
    assert decide(admin, keys[first]).status_code == 200
    assert cards(admin)[first]["region"] == "Европа"


def test_an_alarm_is_closed_by_keeping_the_rules_or_by_rolling_them_back(issue):
    admin, colleague = issue["admin"], issue["colleague"]
    approved("otbor", "decision", ROUTINE)
    approved("card", "theme", "Обзор рынка одной технологии: тема рынка.")
    kept, rolled = alarm("otbor"), alarm("card")
    path = "/api/feedback-journal/alarms/{}/{}"
    assert colleague.post(path.format(kept, "keep")).status_code == 403
    assert admin.post(path.format(9999, "keep")).status_code == 404

    assert admin.post(path.format(kept, "keep")).status_code == 200
    assert admin.post(path.format(rolled, "rollback"), json={"confirm": True}).status_code == 200

    assert outcomes(admin) == {**outcomes(admin), f"alarm:{kept}": "keep", f"alarm:{rolled}": "rollback"}
    assert decision(admin, f"alarm:{kept}")["outcome"]["by"] == f"user{admin.id}@example.test"
    assert (acting(admin, "otbor"), acting(admin, "card")) == ([ROUTINE], [])
    assert waiting(admin)["counts"]["waiting"] == 0
    assert admin.post(path.format(kept, "keep")).status_code == 409


def test_consumer_reactions_leave_after_reading_and_a_new_one_returns_alone(exchange, contour):
    admin, colleague = exchange.admin, exchange.colleague
    signal_id = business(exchange.a["hi"])
    exchange_packages.build_addition([signal_id], SEPT, by="test")
    exchange.take()
    react(exchange, 1, [(signal_id, "few_facts", True, DAY)])
    [one] = waiting(admin)["decisions"]
    numbers = [row["id"] for row in one["reactions"]]
    path = f"/api/feedback-journal/reactions/{signal_id}/seen"
    assert colleague.post(path, json={"reactions": numbers}).status_code == 403
    assert admin.post(path, json={"reactions": [999]}).status_code == 409

    assert admin.post(path, json={"reactions": numbers}).status_code == 200

    assert outcomes(admin) == {f"reaction:{signal_id}": "seen"}
    # Потребитель ответил ещё раз: в ленте только новое.
    react(exchange, 2, [(signal_id, "card_error", True, DAY)])
    [one] = waiting(admin)["decisions"]
    assert (one["outcome"], one["result"], len(one["reactions"])) == (None, "Ошибка в карточке: 1", 1)


def test_cards_are_labelled_one_by_one_and_count_only_when_all_are_answered(issue):
    """Разметку можно прервать: каждый ответ сохраняется сразу, а в проверку идёт только полная разметка."""
    admin = issue["admin"]
    rule = proposal("otbor", "decision", ROUTINE)
    shown = [{"key": f"flow:{number}", "signal_id": number, "label": f"Контракт №{number}", "before": "брать, бизнес",
              "after": "не брать"} for number in (101, 102, 103)]
    check = checked(rule, "otbor", toward=2, away=0, flow={
        "total": 50, "changed": 3, "sample_pct": 6.0, "pct": 6.0, "moves": [], "discrepancies": shown})

    def answer(number: int, value: str) -> None:
        response = admin.post(f"/api/feedback-journal/checks/{check}/labels",
                              json={"labels": [{"key": f"flow:{number}", "answer": value}]})
        assert response.status_code == 200, response.text

    def state() -> tuple:
        found = waiting(admin)
        view, [one] = found["checks"][str(check)], found["decisions"]
        return view["answers"], one["approval"]["labels_needed"], view["toward_total"], view["away_total"], view["verdict"]

    answer(101, "old")
    assert state() == ({"flow:101": "old"}, 2, 2, 0, "unseen")
    answer(101, "new")
    answer(102, "new")
    assert state() == ({"flow:101": "new", "flow:102": "new"}, 1, 2, 0, "unseen")

    answer(103, "old")
    assert state() == ({"flow:101": "new", "flow:102": "new", "flow:103": "old"}, 0, 4, 1, "unseen")

    # Передумать можно и после: проверка пересчитывается с новым ответом.
    answer(103, "new")
    assert state()[1:] == (0, 5, 0, "better")
    approve(admin, rule)
