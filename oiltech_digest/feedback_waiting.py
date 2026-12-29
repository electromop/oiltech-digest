"""Раздел «Ждут решения» экрана «Обратная связь»: всё, что ждёт администратора, одним ответом.

Пять видов: предложения правил агентам (с проверкой набора, которая их мерила, и отметками, на которых они стоят),
предупреждения сторожа о действующей версии набора, правки участников, ежемесячная выборка отклонённого «Отбором» на
просмотр и отрицательные отклики потребителя выпуска (обе только администратору). Выборка и отклики к сведению: в число
решений не входят. Решённое остаётся в ответе с итогом (outcome), пока не придёт следующий список правил: видно, сколько
сделано, и решение можно взять назад (undo). Решают и читают отклики только администраторы: проверка прав в API.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from typing import Any

from oiltech_digest import (consumer_reactions_journal, expert_rules, feedback_cards, feedback_rule_library,
                            feedback_rules, feedback_settings, feedback_slice, participant_edits,
                            participant_edits_journal, rule_check_verdict)
from oiltech_digest.db import (expert_rules_store, feedback_journal_store, feedback_store, feedback_waiting_store,
                               rejected_meanings_store, rule_check_store)
from oiltech_digest.db.feedback_store import (APPLIED_STATUS, APPROVED, DISMISSED, DONE, PARTICIPANT_EDIT, PENDING,
                                              RULE_PROPOSAL, SAMPLE_TASK, UNDONE, WATCH_ALARM)
from oiltech_digest.feed_window import MSK
from oiltech_digest.feedback_journal_base import JournalNotFound, JournalRefused
from oiltech_digest.feedback_journal_base import iso as _iso
from oiltech_digest.feedback_marks import NOT_NEEDED
from oiltech_digest.ingestion.normalize import web_url

RULE, ALARM, EDIT, SAMPLE, REACTION = "rule", "alarm", "edit", "sample", "reaction"
# Решения: их число стоит на разделе. Выборка и отклики к сведению.
DECISIONS = (RULE, ALARM, EDIT)
# Столько ждущих правок участников отдаём сразу, старые первыми: остальные откроются следом за решёнными.
EDITS = 200
# Чем кончилось решение, по статусу строки журнала.
_OUTCOMES = {
    RULE_PROPOSAL: {APPLIED_STATUS: "approve", DISMISSED: "dismiss", UNDONE: "removed"},
    PARTICIPANT_EDIT: {APPROVED: "accept", DISMISSED: "reject"},
    SAMPLE_TASK: {DONE: "seen"},
}


def overview(*, is_admin: bool, now: datetime | None = None) -> dict[str, Any]:
    """Всё, что ждёт решения, и решённое с последнего списка правил; проверки наборов по номерам; срок нынешнего
    списка (следующий разбор отметок), предупреждения о потолке расходов и число решений на разделе."""
    now = now or datetime.now(timezone.utc)
    since, settings = list_start(now), feedback_settings.current()
    rows = feedback_waiting_store.rows(since)
    rules, checks = _rules([row for row in rows if row["kind"] == RULE_PROPOSAL], is_admin,
                           float(settings["flow_shift_pct"]))
    edits = [row for row in rows if row["kind"] == PARTICIPANT_EDIT]
    later = {row["id"] for row in [one for one in edits if one["status"] == PENDING][EDITS:]}
    decisions = [*rules, *_alarms([row for row in rows if row["kind"] == WATCH_ALARM], is_admin),
                 *_edits([row for row in edits if row["id"] not in later], is_admin)]
    if is_admin:
        # Отклонённые публикации и отклики потребителя видит только администратор.
        decisions += [*(_sample(row) for row in rows if row["kind"] == SAMPLE_TASK), *_reactions(since)]
    return {
        "now": _iso(now), "next_slice_at": feedback_slice.next_slice_at(now, settings).isoformat(),
        "warnings": feedback_slice.warnings(now, settings) if is_admin else [],
        "edit_days": int(settings["participant_edit_days"]),
        "edits_later": len(later),
        "counts": {"waiting": len(later) + sum(1 for one in decisions
                                               if one["kind"] in DECISIONS and one["outcome"] is None),
                   "applied": next((count for _monday, count in feedback_journal_store.change_weeks(NOT_NEEDED)), 0),
                   "rules": len(feedback_rule_library.listing(is_admin=False)["rules"])},
        "checks": {str(number): _check(check, is_admin) for number, check in checks.items()}, "decisions": decisions,
    }


def undo(action_id: int, *, author: str | None, user_id: int | None) -> dict[str, Any]:
    """Взять решение назад, пока оно видно в разделе: предложение правила или правка участника снова ждут. Решение по
    прошлому списку правил так не отменяется: его правило уже в истории, изменение карточки в «Уже применено»."""
    row = feedback_store.get_action(action_id)
    if row is None or row["kind"] not in (RULE_PROPOSAL, PARTICIPANT_EDIT):
        raise JournalNotFound(f"решения №{int(action_id)} нет")
    decided = feedback_waiting_store.decided_at(action_id)
    if row["status"] != PENDING and decided is not None and decided < list_start(datetime.now(timezone.utc)):
        raise JournalRefused("решение по прошлому списку: " + (
            "убрать или вернуть правило можно в «Истории правил»" if row["kind"] == RULE_PROPOSAL
            else "отменить изменение карточки можно в «Уже применено»"))
    take_back = feedback_rules.take_back if row["kind"] == RULE_PROPOSAL else participant_edits.take_back
    return take_back(action_id, author=author, user_id=user_id)


def list_start(now: datetime) -> datetime:
    """Когда пришёл нынешний список правил: решённое с этого дня ещё видно в разделе. Списка не было: начало недели."""
    found = feedback_store.last_list_slice()
    if found is not None:
        return found["finished_at"] or found["created_at"]
    local = now.astimezone(MSK)
    return datetime.combine(local.date() - timedelta(days=local.isoweekday() - 1), time(), MSK)


def _base(kind: str, row: dict[str, Any], is_admin: bool) -> dict[str, Any]:
    outcome = _outcome(row, is_admin)
    return {"key": f"{kind}:{row['id']}", "kind": kind, "id": int(row["id"]), "at": _iso(row["created_at"]),
            "outcome": outcome, "can_decide": is_admin and outcome is None}


def _outcome(row: dict[str, Any], is_admin: bool) -> dict[str, Any] | None:
    """Чем кончилось решение; кто решил, видно только администратору."""
    if row["status"] == PENDING:
        return None
    found = _OUTCOMES.get(row["kind"], {}).get(row["status"])
    if row["kind"] == WATCH_ALARM:
        found = "rollback" if (row["details"] or {}).get("rolled_back") else "keep"
    return {"id": found, "at": _iso(row["decided_at"]), "by": row["decided_by"] if is_admin else None,
            "reason": (row["decision_details"] or {}).get("reason")}


# --- Предложения правил --------------------------------------------------------------------------


def _rules(rows: list[dict[str, Any]], is_admin: bool,
           shift_pct: float) -> tuple[list[dict[str, Any]], dict[int, dict[str, Any]]]:
    checks = rule_check_store.for_proposals([row["id"] for row in rows])
    sources = feedback_cards.basis([(row["event_ids"] or [], _quotes(row)) for row in rows], is_admin=is_admin)
    meanings = rejected_meanings_store.of_proposals([row["id"] for row in rows if row["status"] == DISMISSED])
    # Отклонённое уже вернули в предложения из истории правил: оно ждёт новой строкой, второй раз его не вернуть.
    offered = {number for number, one in meanings.items() if one["returned_at"] is not None}
    built = [_rule(row, checks.get(int(row["id"])), basis, is_admin and int(row["id"]) not in offered, is_admin,
                   shift_pct) for row, basis in zip(rows, sources)]
    return built, {int(one["id"]): one for one in checks.values()}


def _check(check: dict[str, Any], is_admin: bool) -> dict[str, Any]:
    """Проверка набора для экрана: сдвиги к оценкам эксперта и от них (вместе с разметкой карточек, если её закончили),
    итог и как часто такой перевес выходит случайно, образцы, прошлая неделя с новыми правилами и ответы на разметку.
    Образцы и расхождения называют и отклонённые публикации, поэтому участнику их нет."""
    details = check.get("details") or {}
    flow = details.get("flow")
    verdict = rule_check_verdict.of_check(check) or {}
    marked = rule_check_verdict.labeled(check)
    return {"id": int(check["id"]), "status": check["status"], "rows": int(check["row_count"]),
            "verdict": verdict.get("verdict"), "p": verdict.get("p"), "toward_total": int(check["toward"]) + marked["new"],
            "away_total": int(check["away"]) + marked["old"], "unchanged": int(check["unchanged"]),
            "no_count": bool(details.get("no_count")), "samples": (details.get("samples") or []) if is_admin else [],
            "flow": flow if is_admin or not flow else {**flow, "discrepancies": [], "texts": []},
            "answers": rule_check_store.answers_of(check)}


def _rule(row: dict[str, Any], check: dict[str, Any] | None, basis: list[dict[str, Any]], undoable: bool,
          is_admin: bool, shift_pct: float) -> dict[str, Any]:
    details = row["details"] or {}
    rule = details.get("rule") or {}
    base = _base(RULE, row, is_admin)
    return {
        **base, "agent": rule.get("agent"), "rule": feedback_rules.describe(rule),
        "rule_kind": details.get("rule_kind") or "new",
        "replaced": [{"id": one.get("id"), "name": one.get("name"), "text": one.get("text")}
                     for one in details.get("replaced") or []],
        "check_id": int(check["id"]) if check else None,
        "approval": rule_check_verdict.admission(check, shift_pct=shift_pct) if base["outcome"] is None else None,
        "marks": len(row["event_ids"] or []),
        "cards": len(details.get("signals") or []) or len({one["signal_id"] for one in basis}),
        "basis": basis, "quotes": _quotes(row),
        "can_undo": undoable and (base["outcome"] or {}).get("id") in ("approve", "dismiss"),
    }


def _quotes(row: dict[str, Any]) -> list[str]:
    return (row["details"] or {}).get("quotes") or ([row["quote"]] if row["quote"] else [])


# --- Предупреждения сторожа ----------------------------------------------------------------------


def _alarms(rows: list[dict[str, Any]], is_admin: bool) -> list[dict[str, Any]]:
    """Предупреждение: какие доли решений агента сдвинулись, после каких версий и что сделает откат (какие правила
    перестанут действовать, с отметками, на которых они стоят, и какие вернутся)."""
    found = []
    for row in rows:
        details = row["details"] or {}
        applied = expert_rules_store.set_by_id(int(details["set_id"])) if details.get("set_id") else None
        since = details.get("since_version")
        found.append({
            **_base(ALARM, row, is_admin), "agent": details.get("agent"),
            "agent_label": expert_rules.agent_label(details.get("agent") or ""), "version": details.get("version"),
            "since_version": since, "shifts": details.get("shifts") or [],
            "windows": {**(details.get("windows") or {}), "days": details.get("days")},
            "rollback": feedback_rules.rollback_preview(applied, whole_list=True, since=since), "can_undo": False})
    return found


# --- Правки участников и выборка -----------------------------------------------------------------


def _edits(rows: list[dict[str, Any]], is_admin: bool) -> list[dict[str, Any]]:
    built = {one["id"]: one for one in
             participant_edits_journal.by_ids([int(row["id"]) for row in rows], is_admin=is_admin)}
    return [{**_base(EDIT, row, is_admin), "agent": None, **built[int(row["id"])]}
            for row in rows if int(row["id"]) in built]


def _sample(row: dict[str, Any]) -> dict[str, Any]:
    details = row["details"] or {}
    return {**_base(SAMPLE, row, True), "agent": "otbor", "month": details.get("month"), "can_undo": False,
            "publications": [{**one, "url": web_url(one.get("url"))} for one in details.get("publications") or []]}


# --- Отклики потребителя -------------------------------------------------------------------------


def read_reactions(signal_id: int, reaction_ids: list[int], *, author: str | None, user_id: int | None) -> None:
    """Отклики на карточке прочитаны: те, что показал экран. Пришедшие после него останутся в ленте."""
    card = next((one for one in consumer_reactions_journal.cards() if one["signal_id"] == int(signal_id)), None)
    if card is None or not set(reaction_ids) <= {row["id"] for row in card["reactions"]}:
        raise JournalRefused("таких откликов на карточке нет, обновите экран")
    feedback_waiting_store.record_seen(signal_id, reaction_ids, author=author, user_id=user_id)


def _reactions(since: datetime) -> list[dict[str, Any]]:
    """Карточки с отрицательными откликами: ещё не прочитанные и прочитанные с последнего списка правил. Новый отклик на
    прочитанной карточке возвращает её в ленту, только с новым."""
    seen = feedback_waiting_store.seen_reactions()
    found = []
    for one in consumer_reactions_journal.cards():
        read = seen.get(one["signal_id"])
        fresh = [row for row in one["reactions"] if read is None or row["id"] not in read["ids"]]
        if not fresh and read["at"] < since:
            continue
        outcome = None if fresh else {"id": "seen", "at": _iso(read["at"]), "by": read["by"], "reason": None}
        shown = fresh or one["reactions"]
        found.append({"key": f"{REACTION}:{one['signal_id']}", "kind": REACTION, "id": one["signal_id"], "at": one["at"],
                      "outcome": outcome, "can_decide": outcome is None, "can_undo": False, "agent": None,
                      "signal_id": one["signal_id"], "signal_title": one["signal_title"], "showcase": one["showcase"],
                      "reactions": shown, "result": consumer_reactions_journal.summary(shown)})
    return found
