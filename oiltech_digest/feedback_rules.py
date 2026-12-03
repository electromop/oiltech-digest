"""Правила эксперта в журнале ОС: предложение правила агенту, решение
администратора, применение системой новой версией набора и откат.

Предложение правила (rule_proposal) приходит из недельного списка (feedback_weekly: добавить, уточнить, свести, снять)
или из отклонённых смыслов («Вернуть в предложения»). Набор агента целиком (действующий и все предложения списка)
один раз меряет проверка при сборке списка (rule_check, строка list_check); после неё модели не зовутся. У предложения
только «Согласовать» и «Отклонить». Допуск по итогу проверки (rule_check_verdict.admission): «лучше» можно, «хуже»
нельзя, «эффект не виден» с причиной словами, а при большом сдвиге потока сначала разметка расхождений. Согласованное
система сразу применяет: новая версия набора правил агента (expert_rules_store.apply_rule, у «снять»: remove_rules).
«Отклонить» запоминает смысл навсегда (rejected_meanings_store): недельное сведение его больше не предлагает, пока его
не вернут из «Истории». Не нажато: не применено, через неделю предложение снова идёт в сравнение. Больше LIMIT
действующих правил у агента согласовать нельзя. Откат делает действующей прежнюю версию набора. Прошлые решения агентов
не пересчитываются ни при согласовании, ни при откате: новая версия действует для новых вызовов.
"""

from __future__ import annotations

from typing import Any

from oiltech_digest import expert_rules, rule_check_verdict
from oiltech_digest.db import (connection, expert_rules_store, feedback_store, rejected_meanings_store,
                               rule_check_store)
from oiltech_digest.db.expert_rules_store import RulesRefused
from oiltech_digest.db.feedback_store import (APPLIED, APPLIED_STATUS, APPROVED, DECISION, DISMISSED, LIST_CHECK,
                                              MODIFIED, PENDING, RULE_PROPOSAL, SET_CHECK, STALE, UNDO, UNDONE,
                                              WATCH_ALARM)

RULE_KINDS = {"new": "новое правило", "refine": "уточнение правила", "merge": "сведение правил",
              "remove": "снятие правила"}
# Строки журнала о правилах агентов: их собирает этот модуль (тревогу сторожа: agent_watch).
JOURNAL_KINDS = (RULE_PROPOSAL, SET_CHECK, LIST_CHECK, WATCH_ALARM)
# У предложения правила только два решения (ОС v2): без «Изменить».
RULE_DECISIONS = {"approve": APPROVED, "dismiss": DISMISSED}
WEEKLY_AUTHOR = "Недельное сведение"


def topics() -> list[str]:
    """Темы поиска радара: у правила поиска тема только из них."""
    from oiltech_digest import signal_discovery

    return signal_discovery.search_topic_names()


def describe(rule: dict[str, Any]) -> dict[str, Any]:
    """Правило для экрана: подписи агента, шага и категории."""
    agent, step, category = rule.get("agent") or "", rule.get("step") or "", rule.get("category")
    return {"agent": agent, "agent_label": expert_rules.agent_label(agent), "step": step,
            "step_label": expert_rules.step_label(agent, step), "category": category,
            "category_label": expert_rules.CATEGORIES.get(category) if category else None,
            "topic": rule.get("topic"), "text": rule.get("text") or ""}


# --- Предложение ---------------------------------------------------------------------------------


def create_proposal(rule: dict[str, Any], *, rule_kind: str, replaces: list[int], event_ids: list[int],
                    quote: str | None, slice_id: int | None, author: str, details: dict[str, Any] | None = None,
                    conn) -> int:
    """Предложение правила в журнал ОС (ждёт решения администратора), внутри транзакции вызывающего. Тексты
    правил, которые оно уточняет или сводит, снимком: набор потом может смениться."""
    replaced = expert_rules_store.rules_by_ids(replaces, conn=conn)
    action_id = feedback_store.create_action(
        RULE_PROPOSAL, PENDING, slice_id=slice_id, event_ids=event_ids, quote=quote, agents=[rule["agent"]],
        author=author, conn=conn,
        details={**(details or {}), "rule": rule, "rule_kind": rule_kind, "replaces": sorted(set(replaces)),
                 "replaced": [describe(replaced[one]) | {"id": one} for one in sorted(set(replaces))
                              if one in replaced]})
    if slice_id is not None:
        feedback_store.add_proposals(int(slice_id), 1, conn=conn)
    return action_id


# --- Решение администратора ----------------------------------------------------------------------


def decide(proposal_id: int, decision: str, *, author: str | None, user_id: int | None, text: str | None = None,
           reason: str | None = None) -> dict[str, Any]:
    """«Согласовать» или «Отклонить». Согласованное система сразу применяет: новая версия набора агента; отклонённое
    запоминается отклонённым смыслом. Согласовать можно по итогу проверки набора агента (approval); reason: причина
    словами, если эффект не виден. Отказ (JournalRefused): решение не записано, предложение ждёт. text: не принимается
    (формулировку правила администратор не меняет)."""
    from oiltech_digest.feedback_journal import STATUS_RU, JournalNotFound, JournalRefused

    status = RULE_DECISIONS.get(decision)
    if status is None or text:
        raise JournalRefused("у предложения правила только «Согласовать» и «Отклонить»")
    with connection.get_connection() as conn:
        proposal = feedback_store.get_action(proposal_id, for_update=True, conn=conn)
        if proposal is None or proposal["kind"] != RULE_PROPOSAL:
            raise JournalNotFound(f"предложения правила №{int(proposal_id)} нет")
        if proposal["status"] != PENDING:
            raise JournalRefused(f"предложение уже не ждёт решения: {STATUS_RU.get(proposal['status'])}")
        details = proposal["details"] or {}
        rule = dict(details.get("rule") or {})
        if status == DISMISSED:
            feedback_store.set_status(proposal["id"], DISMISSED, conn=conn)
            meaning_id = rejected_meanings_store.add(
                rule, rule_kind=details.get("rule_kind") or "new", replaces=details.get("replaces") or [],
                event_ids=proposal["event_ids"] or [], signal_ids=details.get("signals") or [], quote=proposal["quote"],
                proposal_id=proposal["id"], author=author, user_id=user_id, conn=conn)
            feedback_store.create_action(DECISION, DISMISSED, parent_id=proposal["id"], agents=proposal["agents"],
                                         author=author, user_id=user_id, details={"meaning_id": meaning_id}, conn=conn)
            conn.commit()
            return {"status": DISMISSED, "meaning_id": meaning_id}
        allowed = approval(rule_check_store.for_proposals([proposal["id"]]).get(int(proposal["id"])))
        reason = " ".join(str(reason or "").split())
        if not allowed["allowed"] or (allowed["needs_reason"] and not reason):
            raise JournalRefused(allowed["hint"] or "согласовать сейчас нельзя")
        try:
            if details.get("rule_kind") == "remove":
                applied = expert_rules_store.remove_rules(rule["agent"], details.get("replaces") or [],
                                                          action_id=proposal["id"], author=author, user_id=user_id,
                                                          conn=conn)
            else:
                applied = expert_rules_store.apply_rule(
                    rule, replaces=details.get("replaces") or [], action_id=proposal["id"],
                    event_ids=proposal["event_ids"] or [], quote=proposal["quote"], author=author, user_id=user_id,
                    conn=conn)
        except RulesRefused as exc:
            raise JournalRefused(str(exc)) from exc
        feedback_store.create_action(
            DECISION, status, parent_id=proposal["id"], agents=proposal["agents"], author=author, user_id=user_id,
            details={"verdict": allowed["verdict"], **({"reason": reason} if allowed["needs_reason"] else {})},
            conn=conn)
        feedback_store.create_action(APPLIED, APPLIED_STATUS, parent_id=proposal["id"], agents=proposal["agents"],
                                     author=author, user_id=user_id, details=applied, conn=conn)
        feedback_store.set_status(proposal["id"], APPLIED_STATUS, details={"applied_rule": rule}, conn=conn)
        conn.commit()
    return {"status": APPLIED_STATUS, **applied}


def approval(check: dict[str, Any] | None) -> dict[str, Any]:
    """Допуск согласования по проверке набора агента, которая мерила предложение (порог сдвига потока: настройка)."""
    return rule_check_verdict.admission(check, shift_pct=_shift_pct())


def label_discrepancies(check_id: int, labels: list[dict[str, Any]], *, author: str | None) -> dict[str, Any]:
    """Разметка расхождений выборки потока администратором («новое решение верно?»): ответы идут в тест как строки
    эталона, итог пересчитывает код; модели не зовутся. Только у проверки списка, где разметка нужна (по прогонам
    «эффект не виден», сдвиг потока больше порога), пока её предложения ждут решения."""
    from oiltech_digest.feedback_journal import JournalNotFound, JournalRefused

    check = rule_check_store.get(check_id)
    if check is None or check["mode"] != rule_check_store.LIST:
        raise JournalNotFound(f"проверки набора №{int(check_id)} нет")
    action = feedback_store.get_action(int(check["action_id"])) if check["action_id"] else None
    waiting = [one for one in ((action or {}).get("details") or {}).get("proposals") or []
               if (found := feedback_store.get_action(int(one))) is not None and found["status"] == PENDING]
    if not waiting:
        raise JournalRefused("предложения этой проверки уже решены: размечать нечего")
    shift = _shift_pct()
    details = check["details"] or {}
    if check["status"] != rule_check_store.DONE or (
            not rule_check_verdict.labels_needed(check, shift_pct=shift) and not details.get("labels")):
        raise JournalRefused("разметка нужна только при «эффект не виден» и сдвиге потока больше "
                             f"{rule_check_verdict.percent(shift)}%")
    shown = {one["key"] for one in (details.get("flow") or {}).get("discrepancies") or []}
    alien = [str(one.get("key")) for one in labels if one.get("key") not in shown]
    if alien:
        raise JournalRefused(f"расхождения {', '.join(alien[:3])} в выборке потока этой проверки нет")
    rule_check_store.label(int(check["id"]), {str(one["key"]): bool(one["correct"]) for one in labels},
                           author=author)
    return {"check_id": int(check["id"]),
            **(rule_check_verdict.of_check(rule_check_store.get(int(check["id"]))) or {})}


def return_meaning(meaning_id: int, *, author: str | None, user_id: int | None) -> dict[str, Any]:
    """«Вернуть в предложения» из «Истории»: смысл больше не «не предлагать», предложение по нему заводится снова и
    ждёт решения; проверку набора оно получит в следующем недельном списке (модели здесь не зовутся)."""
    from oiltech_digest.feedback_journal import JournalNotFound, JournalRefused

    with connection.get_connection() as conn:
        meaning = rejected_meanings_store.get(meaning_id, for_update=True, conn=conn)
        if meaning is None:
            raise JournalNotFound(f"отклонённого смысла №{int(meaning_id)} нет")
        if meaning["returned_at"] is not None:
            raise JournalRefused("этот смысл уже возвращён в предложения")
        rule = {key: meaning[key] for key in ("agent", "step", "category", "topic", "text")}
        action_id = create_proposal(
            rule, rule_kind=meaning["rule_kind"] or "new", replaces=meaning["replaces"] or [],
            event_ids=meaning["event_ids"] or [], quote=meaning["quote"], slice_id=None, author=author,
            details={"returned_from": int(meaning["id"]), "signals": [int(one) for one in meaning["signal_ids"] or []]},
            conn=conn)
        rejected_meanings_store.mark_returned(meaning["id"], proposal_id=action_id, author=author, conn=conn)
        conn.commit()
    return {"proposal_id": action_id}


def meanings_view(is_admin: bool) -> list[dict[str, Any]]:
    """Отклонённые смыслы для «Истории»: что отклонено, кем и когда, вернули ли в предложения."""
    return [{"id": int(row["id"]), "rule": describe(row), "rule_kind": row["rule_kind"] or "new",
             "author": row["author"], "at": row["created_at"].isoformat(), "proposal_id": row["proposal_id"],
             "signals": len(row["signal_ids"] or []), "marks": len(row["event_ids"] or []), "quote": row["quote"],
             "returned_at": row["returned_at"].isoformat() if row["returned_at"] else None,
             "returned_by": row["returned_by"], "returned_proposal_id": row["returned_proposal_id"],
             "can_return": is_admin and row["returned_at"] is None}
            for row in rejected_meanings_store.listing()]


def rollback(proposal_id: int, *, author: str | None, user_id: int | None) -> dict[str, Any]:
    """Откатить версию набора, которую выпустило согласование предложения: действующей снова становится прежняя.
    Откатить можно только действующую версию; прошлые решения агентов не пересчитываются."""
    from oiltech_digest.feedback_journal import STATUS_RU, JournalNotFound, JournalRefused

    proposal = feedback_store.get_action(proposal_id)
    if proposal is None or proposal["kind"] != RULE_PROPOSAL:
        raise JournalNotFound(f"предложения правила №{int(proposal_id)} нет")
    if proposal["status"] != APPLIED_STATUS:
        raise JournalRefused(f"откатить можно только применённое правило: сейчас {STATUS_RU.get(proposal['status'])}")
    applied = expert_rules_store.set_of_action(proposal["id"])
    if applied is None:
        raise JournalRefused("у предложения нет версии набора, откатывать нечего")
    return rollback_set(int(applied["id"]), author=author, user_id=user_id)


def rollback_set(set_id: int, *, author: str | None, user_id: int | None) -> dict[str, Any]:
    """Откатить действующую версию набора (из предложения или из тревоги сторожа): действует прежняя; предложение,
    которое её выпустило, «отменено» с шагом отката в пути."""
    from oiltech_digest.feedback_journal import JournalRefused

    with connection.get_connection() as conn:
        try:
            done = expert_rules_store.rollback(set_id, conn=conn)
        except RulesRefused as exc:
            raise JournalRefused(str(exc)) from exc
        applied = conn.execute("SELECT action_id FROM expert_rule_sets WHERE id = %s", (int(set_id),)).fetchone()
        proposal = feedback_store.get_action(int(applied[0]), for_update=True, conn=conn) if applied and applied[0] \
            else None
        if proposal is not None and proposal["kind"] == RULE_PROPOSAL and proposal["status"] == APPLIED_STATUS:
            feedback_store.set_status(proposal["id"], UNDONE, conn=conn)
            feedback_store.create_action(UNDO, APPLIED_STATUS, parent_id=proposal["id"], agents=proposal["agents"],
                                         author=author, user_id=user_id, details={"rollback": done}, conn=conn)
        conn.commit()
    return {"status": UNDONE, **done}


# --- Строки журнала ------------------------------------------------------------------------------


def journal_entry(row: dict[str, Any], own_steps: list[dict[str, Any]], basis: list[dict[str, Any]],
                  check: dict[str, Any] | None, is_admin: bool, base: dict[str, Any]) -> dict[str, Any]:
    """Строка журнала о правилах агента: предложение, проверка набора списка, ежемесячная проверка набора или тревога
    сторожа решений."""
    if row["kind"] == RULE_PROPOSAL:
        return entry(row, own_steps, basis, check, is_admin, base)
    if row["kind"] == LIST_CHECK:
        return list_check_entry(row, check, base, is_admin=is_admin)
    if row["kind"] == WATCH_ALARM:
        from oiltech_digest import agent_watch

        return agent_watch.entry(row, is_admin, base)
    return set_check_entry(row, check, base)


def list_check_entry(row: dict[str, Any], check: dict[str, Any] | None, base: dict[str, Any], *,
                     is_admin: bool) -> dict[str, Any]:
    """Проверка набора агента при сборке недельного списка: действующий набор против набора со всеми предложениями
    агента; итог решает, какие решения по ним доступны. Разметить расхождения потока может администратор, пока её
    предложения ждут решения и разметка нужна (или уже начата)."""
    from oiltech_digest.feedback_journal import _step

    details = row["details"] or {}
    agent = details.get("agent") or ""
    proposals = [int(one) for one in details.get("proposals") or []]
    label = (f"Проверка набора правил агента {expert_rules.agent_label(agent)}: версия {details.get('version')} и "
             "все предложения списка против неё")
    view = check_view(check)
    can_label = bool(is_admin and view and view["status"] == rule_check_store.DONE
                     and (view["labels_needed"] or view["labels"])
                     and any((found := feedback_store.get_action(one)) is not None and found["status"] == PENDING
                             for one in proposals))
    return {**base, "rule": None, "check": view, "version": details.get("version"),
            "set_agent": agent, "set_agent_label": expert_rules.agent_label(agent), "checked_proposals": proposals,
            "can_label": can_label, "path": [_step(label, row["created_at"], None)]}


def entry(row: dict[str, Any], own_steps: list[dict[str, Any]], basis: list[dict[str, Any]],
          check: dict[str, Any] | None, is_admin: bool, base: dict[str, Any]) -> dict[str, Any]:
    """Предложение правила: правило, на чём основано, путь и решения; допуск согласования по проверке набора агента,
    которая его мерила (check)."""
    from oiltech_digest.feedback_journal import _iso, _step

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
        **base, "rule": describe(modified or rule), "proposed_rule": describe(rule) if modified else None,
        "rule_kind": details.get("rule_kind") or "new", "replaced": details.get("replaced") or [],
        "approval": approval(check) if row["status"] == PENDING else None,
        "version": int(applied_set["version"]) if applied_set else None, "basis": basis, "path": path,
        "can_decide": is_admin and row["status"] == PENDING,
        "can_rollback": is_admin and applied_set is not None and bool(applied_set["current"]),
        "rollback": rollback_preview(applied_set) if is_admin else None,
        "seed": details.get("seed"), "at": _iso(row["created_at"]),
        # Недельный список (ОС v2): на скольких карточках и отметках стоит, цитаты, противоречащие отметки у «снять»,
        # какое предложение прошлого списка продолжает.
        "cards": len(details.get("signals") or []), "marks": len(row["event_ids"] or []),
        "quotes": details.get("quotes") or ([row["quote"]] if row["quote"] else []),
        "against": details.get("against") or [], "carries": details.get("carries") or [],
        "list_slice": row["slice_id"],
        # Не решённое предложение заменил следующий недельный список: статус словами, а не «устарело».
        **({"status_label": f"перенесено в список среза №{details['carried_to_slice']}"}
           if row["status"] == STALE and details.get("carried_to_slice") else {}),
    }


def set_check_entry(row: dict[str, Any], check: dict[str, Any] | None, base: dict[str, Any]) -> dict[str, Any]:
    """Итог ежемесячной проверки всего набора правил агента против голой инструкции."""
    from oiltech_digest.feedback_journal import _step

    details = row["details"] or {}
    agent = details.get("agent") or ""
    label = (f"Проверка набора правил агента {expert_rules.agent_label(agent)} (версия {details.get('version')}) "
             "против голой инструкции")
    return {**base, "rule": None, "check": check_view(check), "version": details.get("version"),
            "set_agent": agent, "set_agent_label": expert_rules.agent_label(agent),
            "path": [_step(label, row["created_at"], None)]}


def check_view(check: dict[str, Any] | None) -> dict[str, Any] | None:
    """Проверка набора для экрана: статус, сдвиги эталона и итог по Макнемару (с разметкой расхождений), образцы,
    выборка потока с примерами и что разметил администратор."""
    if check is None:
        return None
    details = check.get("details") or {}
    verdict = rule_check_verdict.of_check(check) or {}
    labels = details.get("labels") or {}
    return {"id": int(check["id"]), "status": check["status"], "mode": check["mode"], "rows": int(check["row_count"]),
            "verdict": verdict.get("verdict"), "p": verdict.get("p"),
            "verdict_label": rule_check_verdict.LABELS.get(verdict.get("verdict") or ""),
            "toward": int(check["toward"]), "away": int(check["away"]), "unchanged": int(check["unchanged"]),
            "note": check.get("note"), "no_count": bool(details.get("no_count")),
            "baseline": details.get("baseline"), "samples": details.get("samples") or [],
            # Выборка потока: что поменяется и куда; примеры «было / стало»: первые расхождения.
            "flow": {**details["flow"], "examples": (details["flow"].get("discrepancies") or [])[:5]}
            if details.get("flow") else None,
            "labels": {key: bool(one.get("correct")) for key, one in labels.items()},
            "labels_needed": rule_check_verdict.labels_needed(check, shift_pct=_shift_pct())
            if check["status"] == rule_check_store.DONE else 0,
            "search": details.get("search"), "finished_at": check["finished_at"].isoformat()
            if check.get("finished_at") else None}


def _shift_pct() -> float:
    from oiltech_digest import feedback_settings

    return float(feedback_settings.current()["flow_shift_pct"])


def _origin(row: dict[str, Any]) -> str:
    details = row["details"] or {}
    if details.get("seed"):
        return f"Предложено: {details['seed']}"
    if details.get("returned_from"):
        return f"Возвращено в предложения из отклонённых смыслов (№{details['returned_from']})"
    who = "недельным сведением" if row["author"] == WEEKLY_AUTHOR else "разбором ОС"
    return f"Предложено {who} (срез №{row['slice_id']})" if row["slice_id"] else f"Предложено {who}"


# --- Набор правил для вкладки --------------------------------------------------------------------


def rollback_preview(applied_set: dict[str, Any] | None) -> dict[str, Any] | None:
    """Что сделает откат действующей версии (подтверждение на экране, ОС v2): к какой версии и какие правила
    перестанут действовать для новых решений. Не действующая версия: None."""
    if not applied_set or not applied_set.get("current"):
        return None
    previous = expert_rules_store.set_by_id(applied_set["previous_id"]) if applied_set.get("previous_id") else None
    kept = {int(one) for one in (previous or {}).get("rule_ids") or []}
    stops = [int(one) for one in applied_set.get("rule_ids") or [] if int(one) not in kept]
    rules = expert_rules_store.rules_by_ids(stops)
    return {"agent_label": expert_rules.agent_label(applied_set["agent"]), "from_version": int(applied_set["version"]),
            "to_version": int(previous["version"]) if previous else 0,
            "stops": [{"id": one, "text": rules[one]["text"]} for one in stops if one in rules]}


def overview() -> dict[str, Any]:
    """Правила эксперта по агентам: шаги, действующая версия и её правила, прежние версии, потолок."""
    current = expert_rules_store.current_sets()
    agents = []
    for agent, spec in expert_rules.AGENTS.items():
        found = current.get(agent)
        agents.append({
            "agent": agent, "label": spec.label, "steps": [{"step": key, "label": label}
                                                           for key, label in spec.steps.items()],
            "version": int(found["version"]) if found else 0, "action_id": found["action_id"] if found else None,
            "rollback": rollback_preview(found),
            "rules": [describe(rule) | {"id": int(rule["id"]), "approved_by": rule["approved_by"],
                                        "approved_at": rule["created_at"].isoformat()} for rule in (found or {}).get(
                "rules") or []],
            "history": [{"version": int(one["version"]), "rules": len(one["rule_ids"]), "current": one["current"],
                         "previous_version": one["previous_version"] or 0, "author": one["author"],
                         "at": one["created_at"].isoformat(), "action_id": one["action_id"]}
                        for one in expert_rules_store.history(agent)],
        })
    return {"agents": agents, "limit": expert_rules.LIMIT}


