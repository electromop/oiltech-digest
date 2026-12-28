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
from tests.expert_rules_support import agent_rules, alarm, approve, checked, decide, proposal
from tests.os_journal_support import journal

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
    [first] = agent_rules(admin, "card")["rules"]
    accepted(admin, "maturity", STAGE_WIDER, kind="refine", replaces=(int(first["id"]),))
    rejected = proposal("card", "region", REGION)
    checked(rejected)
    assert decide(admin, rejected, "dismiss").status_code == 200
    undecided(THEME)
    waiting = proposal("card", "theme", "Ещё ждёт решения.")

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
    # Участник историю видит, менять не может; ждущее решения предложение в истории не стоит.
    assert not any(row["can_remove"] or row["can_restore"] or row["can_offer"] for row in library(colleague).values())
    assert waiting not in {row["proposal_id"] for row in rules.values()}


def remove(person, number: int):
    return person.post(f"/api/feedback-journal/library/{number}/remove")


def restore(person, number: int, **body):
    return person.post(f"/api/feedback-journal/library/{number}/restore", json=body)


def card_rules(person) -> tuple[int, list[str]]:
    """Версия набора «Карточки» и тексты действующих правил."""
    found = agent_rules(person, "card")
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
    assert card_rules(admin) == (3, [THEME])
    removed = library(admin)[STAGE]
    assert (removed["status"], removed["by"], removed["can_restore"]) == ("removed", f"user{admin.id}@example.test", True)
    assert removed["since"] < removed["until"]
    assert remove(admin, number).status_code == 409

    response = restore(admin, number)

    assert response.status_code == 200, response.text
    assert card_rules(admin) == (4, [THEME, STAGE])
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
    assert card_rules(admin)[1] == [STAGE_WIDER]
    assert restore(admin, old, instead_of=[new]).status_code == 200
    assert card_rules(admin)[1] == [STAGE]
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

    assert sorted(card_rules(admin)[1]) == sorted([STAGE, THEME])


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
    waiting = {row["rule"]["text"]: row for row in journal(admin, tab="rules", week="all") if row["status"] == "pending"}
    assert set(waiting) == {REGION, THEME}
    assert not any(row["approval"]["allowed"] for row in waiting.values())
    assert decide(admin, waiting[THEME]["id"]).status_code == 409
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

    assert card_rules(admin)[1] == [STAGE]
    # Обратный путь: третье выросло из первого, вместе они не действуют.
    assert [one["text"] for one in library(admin)[last]["displaces"]] == [STAGE]
    assert restore(admin, third).status_code == 409
    assert restore(admin, third, instead_of=[first]).status_code == 200
    assert card_rules(admin)[1] == [last]
