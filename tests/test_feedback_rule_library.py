"""История правил экрана «Обратная связь»: HTTP API платформы на тестовой базе.

Каждое правило стоит в истории один раз и говорит, что с ним сейчас: действует, убрано, заменено новым, отклонено или
не решено в срок. Администратор убирает действующее правило и возвращает прежнее, агент слушается сразу. Правило,
которое ни разу не согласовывали, возвращается в предложения и ждёт проверки.
"""

from __future__ import annotations

import json

from oiltech_digest import cli, expert_rules
from oiltech_digest.db import connection, feedback_store
from tests.digest_user_path_support import issue  # noqa: F401: фикстура
from tests.expert_rules_support import agent_rules, alarm, approve, checked, decide, proposal, take_back
from tests.os_journal_support import settings, waiting

STAGE = "PoC не промышленное внедрение."
STAGE_WIDER = "PoC, пилот и опытная партия не промышленное внедрение."
REGION = "Регион события: по месту работ, а не по штаб-квартире заказчика."
THEME = "Обзор рынка одной технологии относится к теме рынка."


def library(person) -> dict[str, dict]:
    """История правил: текст правила → строка."""
    response = person.get("/api/feedback-journal/library")
    assert response.status_code == 200, response.text
    rows = response.json()["rules"]
    assert len({row["text"] for row in rows}) == len(rows), "правило в истории стоит дважды"
    return {row["text"]: row for row in rows}


def accepted(admin, step: str, text: str, **fields) -> int:
    """Согласованное правило «Карточки»; номер предложения."""
    action_id = proposal("card", step, text, **fields)
    checked(action_id)
    approve(admin, action_id)
    return action_id


def undecided(text: str) -> int:
    """Предложение, которое не решили до следующего списка."""
    action_id = proposal("card", "theme", text)
    with connection.get_connection() as conn:
        feedback_store.set_status(action_id, feedback_store.STALE, conn=conn,
                                  details={"stale_reason": "перенесено в список среза №9", "carried_to_slice": 9})
        conn.commit()
    return action_id


def rule_id(admin, text: str) -> int:
    return int(library(admin)[text]["rule_id"])


def test_every_rule_is_listed_once_with_its_present_state(issue):
    admin, colleague = issue["admin"], issue["colleague"]
    accepted(admin, "maturity", STAGE)
    [first] = agent_rules("card")["rules"]
    accepted(admin, "maturity", STAGE_WIDER, kind="refine", replaces=(int(first["id"]),))
    rejected = proposal("card", "region", REGION)
    checked(rejected)
    assert decide(admin, rejected, "dismiss").status_code == 200
    undecided(THEME)
    pending = proposal("card", "theme", "Ещё ждёт решения.")

    rules = library(admin)

    assert {text: row["status"] for text, row in rules.items()} == {
        STAGE_WIDER: "acting", STAGE: "replaced", REGION: "rejected", THEME: "missed"}
    acting, replaced = rules[STAGE_WIDER], rules[STAGE]
    assert (acting["agent"], acting["agent_label"], acting["step_label"]) == ("card", "«Карточка»", "стадия")
    assert acting["since"] and acting["until"] is None and replaced["until"]
    # Что перестанет действовать, если прежнее вернуть.
    assert replaced["displaces"] == [{"rule_id": acting["rule_id"], "name": None, "text": STAGE_WIDER}]
    assert [(row["can_remove"], row["can_restore"], row["can_offer"]) for row in (
        acting, replaced, rules[REGION], rules[THEME])] == [
        (True, False, False), (False, True, False), (False, False, True), (False, False, True)]
    # Участник историю видит, если раздел ему открыли, менять не может; ждущее решения предложение в истории не стоит.
    settings(admin, tab_visible_to="all")
    assert not any(row["can_remove"] or row["can_restore"] or row["can_offer"] for row in library(colleague).values())
    assert pending not in {row["proposal_id"] for row in rules.values()}


def remove(person, number: int):
    return person.post(f"/api/feedback-journal/library/{number}/remove")


def restore(person, number: int, **body):
    return person.post(f"/api/feedback-journal/library/{number}/restore", json=body)


def card_rules() -> tuple[int, list[str]]:
    """Версия набора «Карточки» и тексты действующих правил."""
    found = agent_rules("card")
    return found["version"], [rule["text"] for rule in found["rules"]]


def test_an_acting_rule_is_removed_and_returned_at_once(issue):
    """«Убрать» и «Вернуть» выпускают новую версию набора с автором: агент слушается со следующего вызова."""
    admin, colleague = issue["admin"], issue["colleague"]
    accepted(admin, "maturity", STAGE)
    accepted(admin, "theme", THEME)
    number = rule_id(admin, STAGE)
    assert remove(colleague, number).status_code == 403 and restore(colleague, number).status_code == 403
    assert remove(admin, 9999).status_code == 404 and restore(admin, number).status_code == 409

    response = remove(admin, number)

    assert response.status_code == 200, response.text
    assert card_rules() == (3, [THEME])
    removed = library(admin)[STAGE]
    assert (removed["status"], removed["by"], removed["can_restore"]) == ("removed", f"user{admin.id}@example.test", True)
    assert removed["since"] < removed["until"]
    assert remove(admin, number).status_code == 409

    response = restore(admin, number)

    assert response.status_code == 200, response.text
    assert card_rules() == (4, [THEME, STAGE])
    returned = library(admin)[STAGE]
    assert (returned["status"], returned["rule_id"], returned["until"]) == ("acting", number, None)
    assert returned["since"] > removed["until"]


def test_a_replaced_rule_returns_instead_of_the_one_that_replaced_it(issue):
    """Два правила об одном не действуют вместе: прежнее возвращается вместо нового, и только когда экран назвал, что
    перестанет действовать."""
    admin = issue["admin"]
    accepted(admin, "maturity", STAGE)
    accepted(admin, "maturity", STAGE_WIDER, kind="refine", replaces=(rule_id(admin, STAGE),))
    old, new = rule_id(admin, STAGE), rule_id(admin, STAGE_WIDER)

    refused = restore(admin, old)

    assert (refused.status_code, refused.json()["detail"]) == (
        409, f"вместо этого правила сейчас действует «{STAGE_WIDER}», подтвердите замену")
    assert restore(admin, old, instead_of=[old]).status_code == 409
    assert card_rules()[1] == [STAGE_WIDER]
    assert restore(admin, old, instead_of=[new]).status_code == 200
    assert card_rules()[1] == [STAGE]
    assert {text: row["status"] for text, row in library(admin).items()} == {STAGE: "acting", STAGE_WIDER: "removed"}


def test_a_merged_pair_returns_together(issue):
    """Новое правило свело два прежних: без второго прежнего его смысл пропал бы."""
    admin = issue["admin"]
    accepted(admin, "maturity", STAGE)
    accepted(admin, "theme", THEME)
    both = "Стадию и тему ставить по предмету работ."
    accepted(admin, "maturity", both, kind="merge", replaces=(rule_id(admin, STAGE), rule_id(admin, THEME)))
    assert [one["text"] for one in library(admin)[STAGE]["returns_with"]] == [THEME]

    assert restore(admin, rule_id(admin, STAGE), instead_of=[rule_id(admin, both)]).status_code == 200

    assert sorted(card_rules()[1]) == sorted([STAGE, THEME])


def test_a_rule_returns_only_under_the_limit_of_twenty(issue):
    admin = issue["admin"]
    accepted(admin, "maturity", STAGE)
    number = rule_id(admin, STAGE)
    assert remove(admin, number).status_code == 200
    for step in range(expert_rules.LIMIT):
        accepted(admin, "theme", f"Правило темы номер {step}.")

    refused = restore(admin, number)

    assert refused.status_code == 409 and "не больше 20" in refused.json()["detail"]
    assert library(admin)[STAGE]["status"] == "removed"


def offer(person, proposal_id: int):
    return person.post(f"/api/feedback-journal/library/proposals/{proposal_id}/offer")


def test_a_rule_that_was_never_approved_returns_to_the_proposals_and_waits_for_a_check(issue):
    admin, colleague = issue["admin"], issue["colleague"]
    rejected = proposal("card", "region", REGION)
    checked(rejected)
    assert decide(admin, rejected, "dismiss").status_code == 200
    missed = undecided(THEME)
    approved_before = accepted(admin, "maturity", STAGE)
    assert offer(colleague, rejected).status_code == 403
    assert offer(admin, 9999).status_code == 404 and offer(admin, approved_before).status_code == 409

    offered = [offer(admin, one) for one in (rejected, missed)]

    assert [response.status_code for response in offered] == [200, 200], [response.text for response in offered]
    # В истории их больше нет: оба ждут решения. Проверки у них ещё нет, согласовать сразу нельзя.
    assert set(library(admin)) == {STAGE}
    rows = {row["rule"]["text"]: row for row in waiting(admin)["decisions"] if row["outcome"] is None}
    assert set(rows) == {REGION, THEME}
    assert not any(row["approval"]["allowed"] for row in rows.values())
    assert decide(admin, rows[THEME]["id"]).status_code == 409
    assert offer(admin, rejected).status_code == 409 and offer(admin, missed).status_code == 409


def test_a_rollback_from_an_alarm_also_undoes_what_was_removed_and_returned_by_hand(issue):
    """Последней версией набора бывает «Убрать» или «Вернуть»: откат снимает и её, история говорит, когда и кем."""
    admin = issue["admin"]
    accepted(admin, "maturity", STAGE)
    accepted(admin, "theme", THEME)
    number = rule_id(admin, STAGE)
    assert remove(admin, number).status_code == 200

    assert admin.post(f"/api/feedback-journal/alarms/{alarm('card')}/rollback", json={"confirm": True}).status_code == 200

    assert {text: row["status"] for text, row in library(admin).items()} == {STAGE: "acting", THEME: "acting"}
    assert remove(admin, number).status_code == 200 and restore(admin, number).status_code == 200
    assert admin.post(f"/api/feedback-journal/alarms/{alarm('card')}/rollback", json={"confirm": True}).status_code == 200
    removed = library(admin)[STAGE]
    assert (removed["status"], removed["by"], removed["can_restore"]) == ("removed", f"user{admin.id}@example.test", True)
    assert removed["until"] is not None


def test_the_command_names_the_rules_that_appeared_before_names(issue, tmp_path, capsys):
    """Правила, предложенные до имён, называет разовая команда по файлу: сначала сухой прогон, потом запись."""
    admin = issue["admin"]
    approved_before, missed = accepted(admin, "maturity", STAGE), undecided(THEME)
    names = tmp_path / "names.json"
    names.write_text(json.dumps({str(approved_before): "Обещание не внедрение", str(missed): "Рынок одной технологии.",
                                 "9999": "Нет такого"}), encoding="utf-8")

    cli.main(["rule-names", "--file", str(names)])

    shown = capsys.readouterr().out
    assert "сухой прогон" in shown and f"№{approved_before}: Обещание не внедрение" in shown and "нет правил: 9999" in shown
    assert {row["name"] for row in library(admin).values()} == {None}
    cli.main(["rule-names", "--file", str(names), "--apply"])
    assert {text: row["name"] for text, row in library(admin).items()} == {
        STAGE: "Обещание не внедрение", THEME: "Рынок одной технологии"}


def test_a_chain_of_refinements_names_the_rule_that_acts_now(issue):
    """Правило уточнили дважды. Вместо первого действует третье, оно и уступит место; потом третье вернётся вместо первого."""
    admin = issue["admin"]
    last = "PoC, пилот, опытная партия и макет не промышленное внедрение."
    accepted(admin, "maturity", STAGE)
    accepted(admin, "maturity", STAGE_WIDER, kind="refine", replaces=(rule_id(admin, STAGE),))
    accepted(admin, "maturity", last, kind="refine", replaces=(rule_id(admin, STAGE_WIDER),))
    first, third = rule_id(admin, STAGE), rule_id(admin, last)
    assert [one["rule_id"] for one in library(admin)[STAGE]["displaces"]] == [third]

    assert restore(admin, first, instead_of=[third]).status_code == 200

    assert card_rules()[1] == [STAGE]
    # Обратный путь: третье выросло из первого, вместе они не действуют.
    assert [one["text"] for one in library(admin)[last]["displaces"]] == [STAGE]
    assert restore(admin, third).status_code == 409
    assert restore(admin, third, instead_of=[first]).status_code == 200
    assert card_rules()[1] == [last]


def removal(admin, text: str) -> int:
    """Предложение «Снять правило» с готовой проверкой; его номер."""
    action_id = proposal("card", "maturity", text, kind="remove", replaces=(rule_id(admin, text),))
    checked(action_id)
    return action_id


def test_a_rule_whose_approval_was_taken_back_and_rejected_is_offered_not_returned(issue):
    """Согласовали, взяли назад, отклонили: последнее слово «нет». Включить такое правило сразу нельзя, только в
    предложения."""
    admin = issue["admin"]
    number = accepted(admin, "maturity", STAGE)
    issued = rule_id(admin, STAGE)
    assert take_back(admin, number).status_code == 200
    assert STAGE not in library(admin)
    waits = restore(admin, issued)
    assert (waits.status_code, "ждёт в «Ждут решения»" in waits.json()["detail"]) == (409, True)

    assert decide(admin, number, "dismiss").status_code == 200

    row = library(admin)[STAGE]
    assert (row["status"], row["can_restore"], row["can_offer"]) == ("rejected", False, True)
    refused = restore(admin, issued)
    assert (refused.status_code, "верните его в предложения" in refused.json()["detail"]) == (409, True)
    assert card_rules()[1] == []
    assert offer(admin, number).status_code == 200
    # Прежнее предложение уже вернулось новой строкой: второй раз то же правило в «Ждут решения» не встаёт.
    assert take_back(admin, number).status_code == 409
    [again] = [row for row in waiting(admin)["decisions"] if row["outcome"] is None]
    assert again["rule"]["text"] == STAGE
    assert not next(row for row in waiting(admin)["decisions"] if row["id"] == number)["can_undo"]


def test_a_rule_taken_back_and_left_undecided_is_offered_not_returned(issue):
    admin = issue["admin"]
    number = accepted(admin, "maturity", STAGE)
    issued = rule_id(admin, STAGE)
    assert take_back(admin, number).status_code == 200
    with connection.get_connection() as conn:
        feedback_store.set_status(number, feedback_store.STALE, conn=conn)
        conn.commit()

    row = library(admin)[STAGE]

    assert (row["status"], row["can_restore"], row["can_offer"]) == ("missed", False, True)
    assert restore(admin, issued).status_code == 409


def carry_on(number: int, text: str) -> int:
    """Следующий список продолжил нерешённое предложение другими словами; номер нового."""
    action_id = proposal("card", "maturity", text)
    checked(action_id)
    with connection.get_connection() as conn:
        feedback_store.set_status(number, feedback_store.STALE, conn=conn)
        feedback_store.set_status(action_id, feedback_store.PENDING, details={"carries": [number]}, conn=conn)
        conn.commit()
    return action_id


def test_a_rule_taken_back_and_carried_on_in_other_words_leaves_the_history(issue):
    """Согласование взяли назад, а список продолжил правило другими словами: в истории стоит только новое."""
    admin = issue["admin"]
    number = accepted(admin, "maturity", STAGE)
    issued = rule_id(admin, STAGE)
    assert take_back(admin, number).status_code == 200
    carried = carry_on(number, STAGE_WIDER)
    assert library(admin) == {}

    approve(admin, carried)

    assert {text: row["status"] for text, row in library(admin).items()} == {STAGE_WIDER: "acting"}
    assert restore(admin, issued).status_code == 409 and card_rules()[1] == [STAGE_WIDER]


def test_the_same_rule_never_acts_twice(issue):
    """Правило сняли откатом, список предложил его снова, а его тем временем вернули в истории: второе согласование
    отказывает, иначе «Убрать» сняло бы только одно из двух."""
    admin = issue["admin"]
    accepted(admin, "maturity", STAGE)
    number = rule_id(admin, STAGE)
    assert admin.post(f"/api/feedback-journal/alarms/{alarm('card')}/rollback", json={"confirm": True}).status_code == 200
    again = proposal("card", "maturity", STAGE)
    checked(again)
    assert restore(admin, number).status_code == 200
    # Действующее стоит в истории, даже пока такое же предложение ждёт решения.
    assert (library(admin)[STAGE]["status"], library(admin)[STAGE]["can_remove"]) == ("acting", True)

    refused = decide(admin, again)

    assert (refused.status_code, refused.json()["detail"]) == (409, f"такое же правило уже действует: «{STAGE}»")
    assert card_rules()[1] == [STAGE]
    assert remove(admin, number).status_code == 200 and card_rules()[1] == []
    assert decide(admin, again).status_code == 200
    assert restore(admin, number).status_code == 409 and card_rules()[1] == [STAGE]


def test_two_refinements_of_one_rule_do_not_act_together(issue):
    """Правило уточнили, вернули прежним и уточнили снова другими словами: оба уточнения об одном."""
    admin = issue["admin"]
    other = "Опытная партия и макет не промышленное внедрение."
    accepted(admin, "maturity", STAGE)
    first = rule_id(admin, STAGE)
    accepted(admin, "maturity", STAGE_WIDER, kind="refine", replaces=(first,))
    assert restore(admin, first, instead_of=[rule_id(admin, STAGE_WIDER)]).status_code == 200
    accepted(admin, "maturity", other, kind="refine", replaces=(first,))
    wider = library(admin)[STAGE_WIDER]
    assert [one["text"] for one in wider["displaces"]] == [other]

    refused = restore(admin, wider["rule_id"])

    assert (refused.status_code, other in refused.json()["detail"]) == (409, True)
    assert restore(admin, wider["rule_id"], instead_of=[rule_id(admin, other)]).status_code == 200
    assert card_rules()[1] == [STAGE_WIDER]


def test_a_removal_taken_back_does_not_put_the_old_rule_next_to_the_one_that_grew_from_it(issue):
    admin = issue["admin"]
    accepted(admin, "maturity", STAGE)
    first = rule_id(admin, STAGE)
    accepted(admin, "maturity", STAGE_WIDER, kind="refine", replaces=(first,))
    assert restore(admin, first, instead_of=[rule_id(admin, STAGE_WIDER)]).status_code == 200
    removed = removal(admin, STAGE)
    assert decide(admin, removed).status_code == 200
    assert restore(admin, rule_id(admin, STAGE_WIDER)).status_code == 200

    refused = take_back(admin, removed)

    assert (refused.status_code, refused.json()["detail"]) == (
        409, f"об этом же уже действует «{STAGE_WIDER}»: сначала уберите его в «Истории правил»")
    assert card_rules()[1] == [STAGE_WIDER]


def test_an_old_rule_returns_together_with_the_one_merged_into_the_same_later(issue):
    """Правило уточнили, потом свели с другим. Возвращается первое: другое остаётся, иначе его смысл пропал бы молча."""
    admin = issue["admin"]
    both = "Стадию и тему ставить по предмету работ."
    accepted(admin, "maturity", STAGE)
    first = rule_id(admin, STAGE)
    accepted(admin, "maturity", STAGE_WIDER, kind="refine", replaces=(first,))
    accepted(admin, "theme", THEME)
    accepted(admin, "maturity", both, kind="merge", replaces=(rule_id(admin, STAGE_WIDER), rule_id(admin, THEME)))
    assert [one["text"] for one in library(admin)[STAGE]["returns_with"]] == [THEME]

    assert restore(admin, first, instead_of=[rule_id(admin, both)]).status_code == 200

    assert sorted(card_rules()[1]) == sorted([STAGE, THEME])


def test_an_acting_rule_stays_in_the_history_while_its_removal_waits(issue):
    admin = issue["admin"]
    accepted(admin, "maturity", STAGE)
    waits = removal(admin, STAGE)

    row = library(admin)[STAGE]

    assert (row["status"], row["can_remove"]) == ("acting", True)
    assert decide(admin, waits, "dismiss").status_code == 200
    assert library(admin)[STAGE]["status"] == "acting"


def test_the_history_tells_the_step_that_really_removed_the_rule(issue):
    """Между согласованием и заменой было чужое решение, которое взяли назад: правило заменено новым, а не убрано."""
    admin = issue["admin"]
    accepted(admin, "maturity", STAGE)
    first = rule_id(admin, STAGE)
    beside = accepted(admin, "theme", THEME)
    assert take_back(admin, beside).status_code == 200
    accepted(admin, "maturity", STAGE_WIDER, kind="refine", replaces=(first,))

    rules = library(admin)

    assert rules[STAGE]["status"] == "replaced"
    assert rules[STAGE]["until"] == rules[STAGE_WIDER]["since"]


def test_a_later_rollback_does_not_move_the_day_a_rule_was_removed(issue):
    """Правило убрали, потом откат снял и версию, где его ещё не было, и версию, где оно было: день прежний."""
    admin = issue["admin"]
    accepted(admin, "theme", THEME)
    accepted(admin, "maturity", STAGE)
    number, since = rule_id(admin, STAGE), agent_rules("card")["version"]
    assert remove(admin, number).status_code == 200
    before = library(admin)[STAGE]
    warning = alarm("card", since_version=since)

    assert admin.post(f"/api/feedback-journal/alarms/{warning}/rollback", json={"confirm": True}).status_code == 200

    after = library(admin)[STAGE]
    assert card_rules()[1] == [THEME]
    assert (after["status"], after["until"], after["since"]) == ("removed", before["until"], before["since"])


def test_a_rollback_of_a_taken_back_decision_leaves_its_day_in_the_history(issue):
    """Последней версией набора бывает согласование, взятое назад: у неё нет своей строки в журнале, а у отката должна
    быть."""
    admin = issue["admin"]
    first = accepted(admin, "maturity", STAGE)
    second = accepted(admin, "theme", THEME)
    assert take_back(admin, first).status_code == 200
    assert card_rules()[1] == [THEME]

    assert admin.post(f"/api/feedback-journal/alarms/{alarm('card')}/rollback", json={"confirm": True}).status_code == 200

    row = library(admin)[STAGE]
    assert sorted(card_rules()[1]) == sorted([STAGE, THEME])
    assert (row["status"], row["by"]) == ("acting", f"user{admin.id}@example.test") and row["since"]
    # Правило снова действует: его предложение согласовано, а не ждёт решения второй раз.
    assert {row["id"]: row["outcome"]["id"] for row in waiting(admin)["decisions"] if row["kind"] == "rule"} == {
        first: "approve", second: "approve"}


def test_a_missed_rule_offered_again_and_carried_on_leaves_no_dead_button(issue):
    """Не решённое в срок вернули в предложения, а следующий список продолжил его другими словами: прежняя строка с
    кнопкой, которая всегда отказывает, в истории не остаётся."""
    admin = issue["admin"]
    missed = undecided(THEME)
    assert offer(admin, missed).status_code == 200
    [copy] = [row["id"] for row in waiting(admin)["decisions"] if row["outcome"] is None]
    with connection.get_connection() as conn:
        feedback_store.set_status(copy, feedback_store.STALE, conn=conn)
        conn.commit()
    carried = proposal("card", "theme", "Обзор рынка идёт в тему рынка.")
    with connection.get_connection() as conn:
        feedback_store.set_status(carried, feedback_store.PENDING, details={"carries": [copy]}, conn=conn)
        conn.commit()

    assert library(admin) == {}
