"""История правил экрана «Обратная связь»: каждое правило один раз и что с ним сейчас.

Действует, убрано, заменено новым, отклонено или не решено в срок. Состояние согласованного правила выводится из версий
наборов агента (expert_rule_sets) по времени: правило действует, если входит в действующую версию; когда и чем оно
снято, говорит последняя версия или откат, после которых его не стало. Отклонённое лежит отклонённым смыслом, не
решённое в срок: предложением прошлого списка, которое следующий список не повторил. Ждущее решения предложение в
истории не стоит: его место в разделе «Ждут решения».

«Убрать» и «Вернуть» выпускают новую версию набора с автором: агент слушается со следующего вызова, прошлые решения не
пересчитываются. Прежнее правило, которое заменили новым, возвращается вместо нового: два правила об одном вместе не
действуют.
"""

from __future__ import annotations

from typing import Any

from oiltech_digest import expert_rules
from oiltech_digest.db import connection, expert_rules_store, feedback_store, rejected_meanings_store
from oiltech_digest.db.expert_rules_store import RulesRefused
from oiltech_digest.db.feedback_store import (APPLIED_STATUS, DISMISSED, DONE, PENDING, RULE_REMOVED, RULE_RESTORED,
                                              STALE, UNDONE)
from oiltech_digest.expert_rule_kin import Kin, same
from oiltech_digest.feedback_journal_base import JournalNotFound, JournalRefused
from oiltech_digest.feedback_journal_base import iso as _iso

ACTING, REMOVED, REPLACED, REJECTED, MISSED = "acting", "removed", "replaced", "rejected", "missed"
_ORDER = {ACTING: 0, REMOVED: 1, REPLACED: 1, REJECTED: 2, MISSED: 3}
# Предложения правил в любом статусе.
_ANY = (PENDING, APPLIED_STATUS, DISMISSED, STALE, UNDONE)
# Согласование правила в силе или снято откатом и «Убрать»: такое правило возвращается сразу. Согласование взяли назад:
# место правила в истории по его предложению (ждёт, отклонено, не решено в срок). None: предложения не было.
_APPROVED = (APPLIED_STATUS, UNDONE, None)


def listing(*, is_admin: bool) -> dict[str, Any]:
    """Все правила: действующие, затем убранные и заменённые, отклонённые, не решённые в срок; внутри новые сверху."""
    proposals = expert_rules_store.proposals(*_ANY)
    rules = {int(row["id"]): row for row in expert_rules_store.issued_rules()}
    chains, kin = expert_rules_store.set_chains(), _kin(rules, proposals)
    carried = {int(one) for row in proposals for one in row["carries"]}
    rows = [*_issued(rules, chains, kin), *_rejected([row for row in proposals if row["status"] == DISMISSED]),
            *_missed([row for row in proposals if row["status"] == STALE and int(row["id"]) not in carried])]
    # «Снять правило» ждёт решения, а само правило действует и из истории не пропадает.
    seen = {same(row["rule"]) for row in proposals
            if row["status"] == PENDING and row["rule_kind"] != "remove" and row["rule"].get("text")}
    found = []
    # Один и тот же текст (отклонили, а потом согласовали снова) стоит один раз, последним состоянием; действующее стоит
    # всегда.
    for row in sorted(rows, key=lambda one: (one["status"] != ACTING, -_moment(one), -(one["proposal_id"] or 0))):
        if row["status"] == ACTING or same(row) not in seen:
            seen.add(same(row))
            found.append({**row, **_swap(row, rules, chains, kin)})
    found.sort(key=lambda one: (_ORDER[one["status"]], -_moment(one), -(one["proposal_id"] or 0)))
    return {"limit": expert_rules.LIMIT, "rules": [_shown(row, is_admin) for row in found]}


def _kin(rules: dict[int, dict[str, Any]], proposals: list[dict[str, Any]]) -> Kin:
    return Kin(rules.values(), {int(row["id"]): row["carries"] for row in proposals})


def _moment(row: dict[str, Any]) -> float:
    value = row["until"] or row["since"] or row["proposed_at"]
    return value.timestamp() if value else 0.0


def _shown(row: dict[str, Any], is_admin: bool) -> dict[str, Any]:
    status, agent, category = row["status"], row["agent"], row["category"]
    return {
        **row, "since": _iso(row["since"]), "until": _iso(row["until"]), "proposed_at": _iso(row["proposed_at"]),
        "by": row["by"] if is_admin else None,
        "agent_label": expert_rules.agent_label(agent), "step_label": expert_rules.step_label(agent, row["step"]),
        "category_label": expert_rules.CATEGORIES.get(category) if category else None,
        "can_remove": is_admin and status == ACTING, "can_restore": is_admin and status in (REMOVED, REPLACED),
        "can_offer": is_admin and status in (REJECTED, MISSED),
    }


def _row(rule: dict[str, Any], *, status: str, rule_id: int | None = None, proposal_id: int | None = None, since=None,
         until=None, by: str | None = None, proposed_at=None, reason: str | None = None, name: str | None = None,
         event_ids=(), quotes=()) -> dict[str, Any]:
    return {"rule_id": rule_id, "proposal_id": proposal_id, "agent": rule["agent"], "step": rule["step"],
            "category": rule.get("category"), "topic": rule.get("topic"), "name": name, "text": rule["text"],
            "status": status, "since": since, "until": until, "by": by, "proposed_at": proposed_at, "reason": reason,
            "event_ids": [int(one) for one in event_ids or []], "quotes": [one for one in quotes or [] if one]}


# --- Согласованные правила -----------------------------------------------------------------------


def _issued(rules: dict[int, dict[str, Any]], chains: dict[str, list[dict[str, Any]]],
            kin: Kin) -> list[dict[str, Any]]:
    """Правила, которые хоть раз вошли в набор. Согласование взяли назад, и правило не действует: оно не здесь."""
    moments = {agent: _moments(chain) for agent, chain in chains.items()}
    found = []
    for rule_id, row in rules.items():
        state = _state(rule_id, moments.get(row["agent"]) or [], kin)
        if state["status"] == ACTING or row["proposal_status"] in _APPROVED:
            found.append(_row(row, rule_id=rule_id, proposal_id=row["action_id"], name=row["name"],
                              reason=row["reason"], event_ids=row["event_ids"], quotes=row["quotes"] or [row["quote"]],
                              proposed_at=row["proposed_at"] or row["created_at"], **state))
    return found


def _moments(chain: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Что действовало у агента по времени: после каждого выпуска версии и после каждого отката, когда и кем."""
    by_id = {one["id"]: one for one in chain}
    found = [{"at": one["created_at"], "by": one["author"], "rule_ids": one["rule_ids"]} for one in chain]
    for one in chain:
        if one["undone_at"] is None:
            continue
        # Откат из предупреждения снимает несколько версий сразу: действует первая, которую он не снял.
        left = by_id.get(one["previous_id"])
        while left is not None and left["undone_at"] is not None and left["undone_at"] <= one["undone_at"]:
            left = by_id.get(left["previous_id"])
        found.append({"at": one["undone_at"], "by": one["undone_by"], "rule_ids": left["rule_ids"] if left else []})
    found.sort(key=lambda one: one["at"])
    now = next((one["rule_ids"] for one in chain if one["current"]), [])
    if not found or set(found[-1]["rule_ids"]) != set(now):
        # Откат без следа в журнале: день неизвестен, но действует то, что действует.
        found.append({"at": None, "by": None, "rule_ids": now})
    return found


def _state(rule_id: int, moments: list[dict[str, Any]], kin: Kin) -> dict[str, Any]:
    """Действует ли правило и с какого дня, а если нет, когда, кем и чем снято: последним, что его сняло."""
    state: dict[str, Any] = {"status": REMOVED}
    before: list[int] = []
    for one in moments:
        now = one["rule_ids"]
        if rule_id in now and rule_id not in before:
            state = {"status": ACTING, "since": one["at"], "by": one["by"]}
        elif rule_id in before and rule_id not in now:
            replaced = any(kin.grew_from(new, rule_id) for new in now if new not in before)
            state = {"status": REPLACED if replaced else REMOVED, "since": state.get("since"), "until": one["at"],
                     "by": one["by"]}
        before = now
    return state


# --- Ни разу не согласованные --------------------------------------------------------------------


def _rejected(dismissed: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Отклонённые смыслы. «Снять правило», которое отклонили, правилом не было."""
    proposals = {int(row["id"]): row for row in dismissed}
    found = []
    for row in rejected_meanings_store.active():
        if row["rule_kind"] == "remove":
            continue
        proposal = proposals.get(int(row["proposal_id"] or 0)) or {}
        found.append(_row(row, status=REJECTED, proposal_id=row["proposal_id"], until=row["created_at"], by=row["author"],
                          name=(proposal.get("rule") or {}).get("name"), proposed_at=proposal.get("created_at"),
                          event_ids=row["event_ids"], quotes=proposal.get("quotes") or [row["quote"]]))
    return found


def _missed(stale: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Предложения, которые не решили до следующего списка. Возвращённое в предложения стоит своей новой строкой."""
    return [_row(row["rule"], status=MISSED, proposal_id=int(row["id"]), until=row["updated_at"],
                 name=row["rule"].get("name"), proposed_at=row["created_at"], event_ids=row["event_ids"],
                 quotes=row["quotes"] or [row["quote"]])
            for row in stale if row["rule_kind"] != "remove" and row["rule"].get("text")
            and not row["details"].get("offered_as")]


def give_names(names: dict[int, str], *, apply: bool) -> dict[str, Any]:
    """Короткие имена правил, предложенных до того, как их стал давать недельный разбор: номер предложения → имя.
    Возвращает, что назвал бы (или назвал при apply), и номера, у которых правила нет."""
    known = {int(row["id"]): row["rule"] for row in expert_rules_store.proposals(*_ANY) if row["rule"].get("text")}
    wanted = {number: expert_rules.rule_name(name) for number, name in names.items()}
    named = [{"proposal_id": number, "name": name, "text": known[number]["text"]}
             for number, name in sorted(wanted.items()) if name and number in known]
    if apply:
        expert_rules_store.write_names({one["proposal_id"]: one["name"] for one in named})
    return {"named": named, "unknown": sorted(number for number in wanted if number not in known),
            "unfit": sorted(number for number, name in wanted.items() if number in known and not name)}


# --- «Убрать» и «Вернуть» ------------------------------------------------------------------------


def remove(rule_id: int, *, author: str | None, user_id: int | None) -> dict[str, Any]:
    """Убрать действующее правило из набора его агента."""
    return _change(rule_id, RULE_REMOVED, drop=[int(rule_id)], add=[], author=author, user_id=user_id)


def restore(rule_id: int, *, instead_of: list[int], author: str | None, user_id: int | None) -> dict[str, Any]:
    """Вернуть прежнее правило. Правила об одном вместе не действуют (expert_rule_kin): действующие уступят место, а
    соседние прежние, смысл которых ушёл бы с ними, вернутся. instead_of должен назвать всех, кто уйдёт, иначе отказ с
    их текстом (экран их показывает и спрашивает)."""
    rules = {int(row["id"]): row for row in expert_rules_store.issued_rules()}
    rule = rules.get(int(rule_id))
    if rule is None:
        raise JournalNotFound(f"правила №{int(rule_id)} нет")
    current = expert_rules_store.current_set(rule["agent"]) or {}
    acting = [int(one["id"]) for one in current.get("rules") or []]
    if int(rule_id) in acting:
        raise JournalRefused("правило и так действует")
    if rule["proposal_status"] not in _APPROVED:
        raise JournalRefused("согласование этого правила взяли назад: " + (
            "оно ждёт в «Ждут решения»" if rule["proposal_status"] == PENDING else "верните его в предложения"))
    drop, add = _kin(rules, expert_rules_store.proposals(*_ANY)).swap(int(rule_id), acting)
    if set(instead_of) != set(drop):
        named = ", ".join(f"«{rules[one]['text']}»" for one in drop)
        raise JournalRefused(f"вместо этого правила сейчас действу{'ю' if len(drop) > 1 else 'е'}т {named}, подтвердите "
                             "замену" if drop else "набор правил сменился, обновите экран")
    return _change(rule_id, RULE_RESTORED, drop=drop, add=add, author=author, user_id=user_id)


def _swap(row: dict[str, Any], rules: dict[int, dict[str, Any]], chains: dict[str, list[dict[str, Any]]],
          kin: Kin) -> dict[str, Any]:
    """Какие действующие правила уступят место, если вернуть это, и какие прежние вернутся вместе с ним."""
    if row["rule_id"] is None or row["status"] == ACTING:
        return {"displaces": [], "returns_with": []}
    acting = next((one["rule_ids"] for one in chains.get(row["agent"]) or [] if one["current"]), [])
    drop, add = kin.swap(row["rule_id"], [one for one in acting if one in rules])
    return {"displaces": [_short(rules[one]) for one in drop],
            "returns_with": [_short(rules[one]) for one in add if one != row["rule_id"]]}


def _short(rule: dict[str, Any]) -> dict[str, Any]:
    return {"rule_id": int(rule["id"]), "name": rule["name"], "text": rule["text"]}


def _change(rule_id: int, kind: str, *, drop: list[int], add: list[int], author: str | None,
            user_id: int | None) -> dict[str, Any]:
    with connection.get_connection() as conn:
        rules = expert_rules_store.rules_by_ids([int(rule_id), *drop, *add], conn=conn)
        rule = rules.get(int(rule_id))
        if rule is None:
            raise JournalNotFound(f"правила №{int(rule_id)} нет")
        action_id = feedback_store.create_action(
            kind, DONE, parent_id=rule["action_id"], agents=[rule["agent"]], author=author, user_id=user_id,
            details={"rule_id": int(rule_id), "drop": drop, "add": add}, conn=conn)
        try:
            issued = expert_rules_store.reissue(rule["agent"], drop=drop, add=add, action_id=action_id, author=author,
                                                user_id=user_id, conn=conn)
        except RulesRefused as exc:
            raise JournalRefused(str(exc)) from exc
        expert_rules_store.settle_proposals(drop, add, conn=conn)
        conn.commit()
    return issued

