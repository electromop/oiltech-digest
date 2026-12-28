"""История правил экрана «Обратная связь»: каждое правило один раз и что с ним сейчас.

Действует, убрано, заменено новым, отклонено или не решено в срок. Состояние согласованного правила выводится из версий
наборов агента (expert_rule_sets): правило действует, если входит в действующую версию; когда и чем оно вышло, говорит
версия, в которой его уже нет, или откат. Отклонённое лежит отклонённым смыслом, не решённое в срок: предложением
прошлого списка, которое следующий список не повторил. Ждущее решения предложение в истории не стоит: его место в
разделе «Ждут решения».

«Убрать» и «Вернуть» выпускают новую версию набора с автором: агент слушается со следующего вызова, прошлые решения не
пересчитываются. Прежнее правило, которое заменили новым, возвращается вместо нового: два правила об одном вместе не
действуют.
"""

from __future__ import annotations

from typing import Any

from oiltech_digest import expert_rules
from oiltech_digest.db import connection, expert_rules_store, feedback_store, rejected_meanings_store
from oiltech_digest.db.expert_rules_store import RulesRefused
from oiltech_digest.db.feedback_store import DONE, RULE_REMOVED, RULE_RESTORED
from oiltech_digest.feedback_describe import plain
from oiltech_digest.feedback_journal_base import JournalNotFound, JournalRefused
from oiltech_digest.feedback_journal_base import iso as _iso

ACTING, REMOVED, REPLACED, REJECTED, MISSED = "acting", "removed", "replaced", "rejected", "missed"
_ORDER = {ACTING: 0, REMOVED: 1, REPLACED: 1, REJECTED: 2, MISSED: 3}


def listing(*, is_admin: bool) -> dict[str, Any]:
    """Все правила: действующие, затем убранные и заменённые, отклонённые, не решённые в срок; внутри новые сверху."""
    pending = {(row["rule"].get("agent"), plain(row["rule"].get("text"))) for row in expert_rules_store.proposals("pending")}
    carried = {int(one) for row in expert_rules_store.proposals("pending", "applied", "dismissed", "stale", "undone")
               for one in row["carries"]}
    rows = [*_issued(), *_rejected(), *(row for row in _missed() if row["proposal_id"] not in carried)]
    found: dict[tuple[str, str], dict[str, Any]] = {}
    for row in sorted(rows, key=lambda one: (_ORDER[one["status"]], -_moment(one), -(one["proposal_id"] or 0))):
        # Тот же текст у того же агента (отклонили, а потом согласовали снова): в истории последнее состояние.
        key = (row["agent"], plain(row["text"]))
        if key not in pending:
            found.setdefault(key, row)
    return {"limit": expert_rules.LIMIT, "rules": [_shown(row, is_admin) for row in found.values()]}


def _moment(row: dict[str, Any]) -> float:
    value = row["until"] or row["since"] or row["proposed_at"]
    return value.timestamp() if value else 0.0


def _shown(row: dict[str, Any], is_admin: bool) -> dict[str, Any]:
    status, agent, category = row["status"], row["agent"], row["category"]
    return {
        **row, "since": _iso(row["since"]), "until": _iso(row["until"]), "proposed_at": _iso(row["proposed_at"]),
        "agent_label": expert_rules.agent_label(agent), "step_label": expert_rules.step_label(agent, row["step"]),
        "category_label": expert_rules.CATEGORIES.get(category) if category else None,
        "can_remove": is_admin and status == ACTING, "can_restore": is_admin and status in (REMOVED, REPLACED),
        "can_offer": is_admin and status in (REJECTED, MISSED),
    }


def _row(rule: dict[str, Any], *, status: str, rule_id: int | None = None, proposal_id: int | None = None, since=None, until=None,
         by: str | None = None, proposed_at=None, reason: str | None = None, name: str | None = None, event_ids=(), quotes=(),
         replaced_by: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"rule_id": rule_id, "proposal_id": proposal_id, "agent": rule["agent"], "step": rule["step"],
            "category": rule.get("category"), "topic": rule.get("topic"), "name": name, "text": rule["text"], "status": status,
            "since": since, "until": until, "by": by, "proposed_at": proposed_at, "reason": reason,
            "event_ids": [int(one) for one in event_ids or []], "quotes": [one for one in quotes or [] if one],
            "replaced_by": replaced_by}


# --- Согласованные правила -----------------------------------------------------------------------


def _issued() -> list[dict[str, Any]]:
    """Правила, которые хоть раз вошли в набор. Решение отменили, и предложение снова ждёт: не в истории."""
    rules = {int(row["id"]): row for row in expert_rules_store.issued_rules()}
    chains = expert_rules_store.set_chains()
    latest: dict[int, int] = {}
    for rule_id, row in rules.items():
        if row["action_id"] is not None:
            latest[int(row["action_id"])] = max(rule_id, latest.get(int(row["action_id"]), 0))
    found = []
    for rule_id, row in rules.items():
        action_id = row["action_id"]
        if row["proposal_status"] == "pending" or (action_id is not None and latest[int(action_id)] != rule_id):
            continue
        state = _state(rule_id, rules, chains.get(row["agent"]) or [])
        found.append(_row(row, rule_id=rule_id, proposal_id=action_id, name=row["name"], event_ids=row["event_ids"],
                          quotes=row["quotes"] or [row["quote"]], proposed_at=row["proposed_at"] or row["created_at"],
                          reason=row["reason"], **state))
    return found


def _state(rule_id: int, rules: dict[int, dict[str, Any]], chain: list[dict[str, Any]]) -> dict[str, Any]:
    """Действует ли правило, с какого дня, а если нет, когда и чем вышло: последней версией, где его уже нет, или
    откатом последней версии, где оно было."""
    by_id = {int(one["id"]): one for one in chain}
    held = [one for one in chain if rule_id in one["rule_ids"]]
    if not held:
        return {"status": REMOVED}
    current = next((one for one in held if one["current"]), None)
    last = current or held[-1]
    first = last
    while first["previous_id"] and rule_id in by_id.get(int(first["previous_id"]), {}).get("rule_ids", []):
        first = by_id[int(first["previous_id"])]
    if current is not None:
        return {"status": ACTING, "since": first["created_at"], "by": first["author"]}
    left = [one for one in chain if one["previous_id"] == last["id"] and rule_id not in one["rule_ids"]]
    exit_ = max(left, key=lambda one: one["created_at"], default=None)
    if last["undone_at"] is not None and (exit_ is None or last["undone_at"] > exit_["created_at"]):
        return {"status": REMOVED, "since": first["created_at"], "until": last["undone_at"], "by": last["undone_by"]}
    if exit_ is None:
        return {"status": REMOVED, "since": first["created_at"]}
    state = {"since": first["created_at"], "until": exit_["created_at"], "by": exit_["author"]}
    newer = next((rules[one] for one in exit_["rule_ids"] if one not in last["rule_ids"] and one in rules
                  and rule_id in [int(old) for old in rules[one]["replaces"] or []]), None)
    if newer is None:
        return {"status": REMOVED, **state}
    return {"status": REPLACED, **state,
            "replaced_by": {"rule_id": int(newer["id"]), "name": newer["name"], "text": newer["text"]}}


# --- Ни разу не согласованные --------------------------------------------------------------------


def _rejected() -> list[dict[str, Any]]:
    """Отклонённые смыслы. «Снять правило», которое отклонили, правилом не было."""
    rows = [row for row in rejected_meanings_store.active() if (row["rule_kind"] or "new") != "remove"]
    names = {int(row["id"]): row for row in expert_rules_store.proposals("dismissed")}
    return [_row(row, status=REJECTED, proposal_id=row["proposal_id"], until=row["created_at"], by=row["author"],
                 name=(names.get(int(row["proposal_id"] or 0)) or {}).get("rule", {}).get("name"),
                 proposed_at=(names.get(int(row["proposal_id"] or 0)) or {}).get("created_at"), event_ids=row["event_ids"],
                 quotes=(names.get(int(row["proposal_id"] or 0)) or {}).get("quotes") or [row["quote"]]) for row in rows]


def _missed() -> list[dict[str, Any]]:
    """Предложения, которые не решили до следующего списка."""
    return [_row(row["rule"], status=MISSED, proposal_id=int(row["id"]), until=row["updated_at"], name=row["rule"].get("name"),
                 proposed_at=row["created_at"], event_ids=row["event_ids"], quotes=row["quotes"] or [row["quote"]])
            for row in expert_rules_store.proposals("stale") if row["rule_kind"] != "remove" and row["rule"].get("text")]


def give_names(names: dict[int, str], *, apply: bool) -> dict[str, Any]:
    """Короткие имена правил, предложенных до того, как их стал давать недельный разбор: номер предложения → имя.
    Возвращает, что назвал бы (или назвал при apply), и номера, у которых правила нет."""
    known = {int(row["id"]): row["rule"] for row in
             expert_rules_store.proposals("pending", "applied", "dismissed", "stale", "undone") if row["rule"].get("text")}
    wanted = {number: expert_rules.rule_name(name) for number, name in names.items()}
    named = [{"proposal_id": number, "name": name, "text": known[number]["text"]} for number, name in sorted(wanted.items())
             if name and number in known]
    if apply:
        expert_rules_store.write_names({one["proposal_id"]: one["name"] for one in named})
    return {"named": named, "unknown": sorted(number for number in wanted if number not in known),
            "unfit": sorted(number for number, name in wanted.items() if number in known and not name)}


# --- «Убрать» и «Вернуть» ------------------------------------------------------------------------


def remove(rule_id: int, *, author: str | None, user_id: int | None) -> dict[str, Any]:
    """Убрать действующее правило из набора его агента."""
    return _change(rule_id, RULE_REMOVED, drop=[int(rule_id)], add=[], author=author, user_id=user_id)


def restore(rule_id: int, *, instead_of: int | None, author: str | None, user_id: int | None) -> dict[str, Any]:
    """Вернуть прежнее правило. Если его заменило новое и оно действует, прежнее встаёт на его место: instead_of должен
    назвать это новое правило, иначе отказ с его текстом (экран показывает, что перестанет действовать)."""
    rules = {int(row["id"]): row for row in expert_rules_store.issued_rules()}
    if int(rule_id) not in rules:
        raise JournalNotFound(f"правила №{int(rule_id)} нет")
    agent = rules[int(rule_id)]["agent"]
    acting = [int(one["id"]) for one in (expert_rules_store.current_set(agent) or {}).get("rules") or []]
    if int(rule_id) in acting:
        raise JournalRefused("правило и так действует")
    newer = next((one for one in acting if int(rule_id) in _replaced(one, rules)), None)
    if newer is None:
        return _change(rule_id, RULE_RESTORED, drop=[], add=[int(rule_id)], author=author, user_id=user_id)
    if instead_of != newer:
        raise JournalRefused(f"вместо этого правила сейчас действует «{rules[newer]['text']}», подтвердите замену")
    # Новое свело несколько прежних: возвращаются все, иначе смысл остальных пропал бы вместе с ним.
    direct = [int(one) for one in rules[newer]["replaces"] or []]
    return _change(rule_id, RULE_RESTORED, drop=[newer], add=direct if int(rule_id) in direct else [int(rule_id)],
                   author=author, user_id=user_id)


def _replaced(rule_id: int, rules: dict[int, dict[str, Any]]) -> set[int]:
    """Правила, которые это заменило, по цепочке уточнений и сведений."""
    found: set[int] = set()
    waiting = [int(one) for one in (rules.get(rule_id) or {}).get("replaces") or []]
    while waiting:
        one = waiting.pop()
        if one not in found:
            found.add(one)
            waiting += [int(old) for old in (rules.get(one) or {}).get("replaces") or []]
    return found


def _change(rule_id: int, kind: str, *, drop: list[int], add: list[int], author: str | None,
            user_id: int | None) -> dict[str, Any]:
    with connection.get_connection() as conn:
        rules = expert_rules_store.rules_by_ids([int(rule_id), *drop, *add], conn=conn)
        rule = rules.get(int(rule_id))
        if rule is None:
            raise JournalNotFound(f"правила №{int(rule_id)} нет")
        action_id = feedback_store.create_action(kind, DONE, parent_id=rule["action_id"], agents=[rule["agent"]], author=author,
                                                 user_id=user_id, details={"rule_id": int(rule_id), "drop": drop, "add": add},
                                                 conn=conn)
        try:
            issued = expert_rules_store.reissue(rule["agent"], drop=drop, add=add, action_id=action_id, author=author,
                                                user_id=user_id, conn=conn)
        except RulesRefused as exc:
            raise JournalRefused(str(exc)) from exc
        expert_rules_store.settle_proposals(drop, add, conn=conn)
        conn.commit()
    return issued

