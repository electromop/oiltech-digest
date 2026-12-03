"""Строки журнала ОС о правилах агентов (вкладка «Изменение правил агентов»): предложение правила с допуском к
согласованию, проверка набора недельного списка (итог по тесту Макнемара, выборка потока, разметка расхождений),
ежемесячная проверка набора и тревога сторожа решений с откатом. Решения, разметка и откат: feedback_rules; итог
проверки: rule_check_verdict."""

from __future__ import annotations

from typing import Any

from oiltech_digest import expert_rules, feedback_rules, rule_check_verdict
from oiltech_digest.db import expert_rules_store, feedback_store, rule_check_store
from oiltech_digest.db.feedback_store import (APPLIED, APPLIED_STATUS, APPROVED, DECISION, DISMISSED, DONE, LIST_CHECK,
                                              MODIFIED, PENDING, RULE_PROPOSAL, SET_CHECK, STALE, UNDO, WATCH_ALARM)
from oiltech_digest.feedback_journal_base import iso as _iso
from oiltech_digest.feedback_journal_base import step as _step
from oiltech_digest.rule_check_verdict import percent

# Строки журнала о правилах агентов: их собирает этот модуль.
JOURNAL_KINDS = (RULE_PROPOSAL, SET_CHECK, LIST_CHECK, WATCH_ALARM)


def journal_entry(row: dict[str, Any], own_steps: list[dict[str, Any]], basis: list[dict[str, Any]],
                  check: dict[str, Any] | None, is_admin: bool, base: dict[str, Any]) -> dict[str, Any]:
    """Строка журнала о правилах агента: предложение, проверка набора списка, ежемесячная проверка набора или тревога
    сторожа решений."""
    if row["kind"] == RULE_PROPOSAL:
        return proposal_entry(row, own_steps, basis, check, is_admin, base)
    if row["kind"] == LIST_CHECK:
        return list_check_entry(row, check, base, is_admin=is_admin)
    if row["kind"] == WATCH_ALARM:
        return alarm_entry(row, is_admin, base)
    return set_check_entry(row, check, base)


def list_check_entry(row: dict[str, Any], check: dict[str, Any] | None, base: dict[str, Any], *,
                     is_admin: bool) -> dict[str, Any]:
    """Проверка набора агента при сборке недельного списка: действующий набор против набора со всеми предложениями
    агента; итог решает, какие решения по ним доступны. Разметить расхождения потока может администратор, пока её
    предложения ждут решения и разметка нужна (или уже начата)."""
    details = row["details"] or {}
    agent = details.get("agent") or ""
    proposals = [int(one) for one in details.get("proposals") or []]
    label = (f"Проверка набора правил агента {expert_rules.agent_label(agent)}: версия {details.get('version')} и "
             "все предложения списка против неё")
    view = check_view(check)
    can_label = bool(is_admin and view and view["status"] == rule_check_store.DONE
                     and (view["labels_needed"] or view["labels"]) and feedback_store.pending_proposals(proposals))
    return {**base, "rule": None, "check": view, "version": details.get("version"),
            "set_agent": agent, "set_agent_label": expert_rules.agent_label(agent), "checked_proposals": proposals,
            "can_label": can_label, "path": [_step(label, row["created_at"], None)]}


def proposal_entry(row: dict[str, Any], own_steps: list[dict[str, Any]], basis: list[dict[str, Any]],
                   check: dict[str, Any] | None, is_admin: bool, base: dict[str, Any]) -> dict[str, Any]:
    """Предложение правила: правило, на чём основано, путь и решения; допуск согласования по проверке набора агента,
    которая его мерила (check)."""
    details = row["details"] or {}
    rule = details.get("rule") or {}
    path = [_step(_origin(row), row["created_at"], None)]
    for step in own_steps:
        step_details = step["details"] or {}
        if step["kind"] == DECISION:
            label = {APPROVED: "Согласовано", MODIFIED: "Изменено",
                     DISMISSED: "Отклонено: смысл запомнен, недельное сведение его больше не предложит"}.get(
                step["status"], step["status"])
            if step_details.get("confirmed"):
                # До проверки набора (история): согласование с отдельным подтверждением.
                label += " с отдельным подтверждением (" + "; ".join(step_details["confirmed"]) + ")"
            if step_details.get("reason"):
                label += f" при «эффект не виден»: «{step_details['reason']}»"
            path.append(_step(label, step["created_at"], step["author"]))
        elif step["kind"] == APPLIED:
            removed = " без правила №" + ", №".join(map(str, step_details["removed"])) if step_details.get(
                "removed") else ""
            path.append(_step(f"Применено системой: версия {step_details.get('version')} набора правил агента "
                              f"{expert_rules.agent_label(rule.get('agent') or '')}{removed}", step["created_at"],
                              step["author"]))
        elif step["kind"] == UNDO:
            back = step_details.get("rollback") or {}
            path.append(_step(f"Откат: действует версия {back.get('to_version')} вместо {back.get('from_version')}",
                              step["created_at"], step["author"]))
    if row["status"] == STALE:
        path.append(_step(f"Устарело: {details.get('stale_reason') or 'без решения'}", row["updated_at"], None))
    applied_set = expert_rules_store.set_of_action(row["id"]) if row["status"] == APPLIED_STATUS else None
    modified = next(((step["details"] or {}).get("rule") for step in own_steps
                     if step["kind"] == DECISION and step["status"] == MODIFIED), None)
    return {
        **base, "rule": feedback_rules.describe(modified or rule), "proposed_rule": feedback_rules.describe(rule) if modified else None,
        "rule_kind": details.get("rule_kind") or "new", "replaced": details.get("replaced") or [],
        "approval": feedback_rules.approval(check) if row["status"] == PENDING else None,
        "version": int(applied_set["version"]) if applied_set else None, "basis": basis, "path": path,
        "can_decide": is_admin and row["status"] == PENDING,
        "can_rollback": is_admin and applied_set is not None and bool(applied_set["current"]),
        "rollback": feedback_rules.rollback_preview(applied_set) if is_admin else None,
        "seed": details.get("seed"), "at": _iso(row["created_at"]),
        # Недельный список (ОС v2): на скольких карточках и отметках стоит, цитаты, противоречащие отметки у «снять»,
        # какое предложение прошлого списка продолжает, сколько номеров отметок не из разметок этой ошибки отброшено.
        "cards": len(details.get("signals") or []), "marks": len(row["event_ids"] or []),
        "dropped_marks": int(details.get("dropped_marks") or 0),
        "quotes": details.get("quotes") or ([row["quote"]] if row["quote"] else []),
        "against": details.get("against") or [], "carries": details.get("carries") or [],
        "list_slice": row["slice_id"],
        # Не решённое предложение заменил следующий недельный список: статус словами, а не «устарело».
        **({"status_label": f"перенесено в список среза №{details['carried_to_slice']}"}
           if row["status"] == STALE and details.get("carried_to_slice") else {}),
    }


def set_check_entry(row: dict[str, Any], check: dict[str, Any] | None, base: dict[str, Any]) -> dict[str, Any]:
    """Итог ежемесячной проверки всего набора правил агента против голой инструкции."""
    details = row["details"] or {}
    agent = details.get("agent") or ""
    label = (f"Проверка набора правил агента {expert_rules.agent_label(agent)} (версия {details.get('version')}) "
             "против голой инструкции")
    return {**base, "rule": None, "check": check_view(check), "version": details.get("version"),
            "set_agent": agent, "set_agent_label": expert_rules.agent_label(agent),
            "path": [_step(label, row["created_at"], None)]}


def check_view(check: dict[str, Any] | None) -> dict[str, Any] | None:
    """Проверка набора для экрана: статус, сдвиги эталона и итог по Макнемару (сдвиги с разметкой расхождений,
    сторона большего перевеса и вероятность получить его случайно, уровень и порог числа сдвигов), сбои прогонов,
    образцы, выборка потока с примерами и ответы администратора на расхождения."""
    if check is None:
        return None
    details = check.get("details") or {}
    verdict = rule_check_verdict.of_check(check) or {}
    marked = rule_check_verdict.labeled(check)
    return {"id": int(check["id"]), "status": check["status"], "mode": check["mode"], "rows": int(check["row_count"]),
            "verdict": verdict.get("verdict"), "p": verdict.get("p"), "p_side": verdict.get("side"),
            "verdict_label": rule_check_verdict.LABELS.get(verdict.get("verdict") or ""),
            "level_pct": float(rule_check_verdict.LEVEL * 100), "min_shifts": rule_check_verdict.MIN_SHIFTS,
            "toward": int(check["toward"]), "away": int(check["away"]), "unchanged": int(check["unchanged"]),
            "toward_total": int(check["toward"]) + marked["new"], "away_total": int(check["away"]) + marked["old"],
            "labeled": marked, "errors": int(details.get("errors") or 0),
            "note": check.get("note"), "no_count": bool(details.get("no_count")),
            "baseline": details.get("baseline"), "samples": details.get("samples") or [],
            # Выборка потока: что поменяется и куда; примеры «было / стало»: первые расхождения.
            "flow": {**details["flow"], "examples": (details["flow"].get("discrepancies") or [])[:5]}
            if details.get("flow") else None,
            "labels": {key: one.get("answer") for key, one in (details.get("labels") or {}).items()},
            "relabeled": len(details.get("labels_before") or []),
            "labels_needed": rule_check_verdict.labels_needed(check, shift_pct=feedback_rules.flow_shift_pct())
            if check["status"] == rule_check_store.DONE else 0,
            "search": details.get("search"), "finished_at": check["finished_at"].isoformat()
            if check.get("finished_at") else None}


def _origin(row: dict[str, Any]) -> str:
    details = row["details"] or {}
    if details.get("seed"):
        return f"Предложено: {details['seed']}"
    if details.get("returned_from"):
        return f"Возвращено в предложения из отклонённых смыслов (№{details['returned_from']})"
    who = "недельным сведением" if row["author"] == feedback_rules.WEEKLY_AUTHOR else "разбором ОС"
    return f"Предложено {who} (срез №{row['slice_id']})" if row["slice_id"] else f"Предложено {who}"


def alarm_entry(row: dict[str, Any], is_admin: bool, base: dict[str, Any]) -> dict[str, Any]:
    """Тревога сторожа: агент, версия, какие доли сдвинулись (до и после, решений в окнах), «Откатить»."""
    details = row["details"] or {}
    agent = details.get("agent") or ""
    applied = expert_rules_store.set_by_id(int(details["set_id"])) if details.get("set_id") else None
    live = bool(applied and applied["current"])
    shifts = details.get("shifts") or []
    result = "; ".join(f"{one['label']}: {percent(one['before'])}{one['unit']} → {percent(one['after'])}{one['unit']}"
                       for one in shifts)
    back = details.get("rolled_back") or {}
    # Версию сменили мимо тревоги (откат, новое согласование): «устарело» шаг сторожа запишет утром, а слова уже сейчас.
    status_label = (f"откачено к версии {back.get('to_version')}" if row["status"] == DONE else
                    f"устарело: {details.get('stale_reason')}" if row["status"] == STALE else
                    "ждёт решения" if live else f"версия {details.get('version')} больше не действует")
    return {**base, "rule": None, "set_agent": agent, "set_agent_label": expert_rules.agent_label(agent),
            "version": details.get("version"), "shifts": shifts, "windows": {
                **(details.get("windows") or {}), "days": details.get("days")},
            "result": f"Версия {details.get('version')}: {result}", "status_label": status_label,
            "can_rollback": is_admin and row["status"] == PENDING and live,
            "rollback": feedback_rules.rollback_preview(applied, whole_list=True) if is_admin and live else None,
            "path": []}
