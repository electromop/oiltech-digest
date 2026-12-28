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
from oiltech_digest.db.feedback_store import (APPLIED, APPLIED_STATUS, APPROVED, DECISION, DISMISSED, PENDING,
                                              RULE_PROPOSAL, STALE, UNDO, UNDONE)
from oiltech_digest.feedback_journal_base import STATUS_RU, JournalNotFound, JournalRefused

# У предложения правила только два решения: без «Изменить».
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
            "topic": rule.get("topic"), "name": rule.get("name"), "text": rule.get("text") or ""}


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
    return rule_check_verdict.admission(check, shift_pct=flow_shift_pct())


def label_discrepancies(check_id: int, labels: list[dict[str, Any]], *, author: str | None) -> dict[str, Any]:
    """Разметка расхождений выборки потока администратором: у расхождения ответ «верно новое», «верно прежнее» или «оба
    неверны». Ответы приходят по одному и сохраняются сразу, разметку можно прервать; в тест как строки эталона они идут,
    когда ответ есть у всех показанных расхождений, итог пересчитывает код, модели не зовутся. Только у проверки списка,
    где разметка нужна (по прогонам «эффект не виден», сдвиг потока больше порога), пока её предложения ждут решения;
    ответ можно поправить и после."""
    check = rule_check_store.get(check_id)
    if check is None or check["mode"] != rule_check_store.LIST:
        raise JournalNotFound(f"проверки набора №{int(check_id)} нет")
    if not feedback_store.pending_proposals(_checked_proposals(check)):
        raise JournalRefused("предложения этой проверки уже решены: размечать нечего")
    shift = flow_shift_pct()
    details = check["details"] or {}
    if check["status"] != rule_check_store.DONE or (
            not rule_check_verdict.labels_needed(check, shift_pct=shift) and not details.get("labels")):
        raise JournalRefused("разметка нужна только при «эффект не виден» и сдвиге потока больше "
                             f"{rule_check_verdict.percent(shift)}%")
    shown = [one["key"] for one in (details.get("flow") or {}).get("discrepancies") or []]
    alien = [str(one.get("key")) for one in labels if one.get("key") not in shown]
    if alien:
        raise JournalRefused(f"расхождения {', '.join(alien[:3])} в выборке потока этой проверки нет")
    rule_check_store.label(int(check["id"]), {str(one["key"]): str(one["answer"]) for one in labels}, author=author)
    return {"check_id": int(check["id"]),
            **(rule_check_verdict.of_check(rule_check_store.get(int(check["id"]))) or {})}


def return_meaning(meaning_id: int, *, author: str | None, user_id: int | None) -> dict[str, Any]:
    """«Вернуть в предложения» из «Истории»: смысл больше не «не предлагать», предложение по нему заводится снова и
    ждёт решения. Проверки набора у него нет: оно пойдёт во вход следующего недельного сведения, и согласовать его
    можно, если сведение его повторит (модели здесь не зовутся)."""
    with connection.get_connection() as conn:
        meaning = rejected_meanings_store.get(meaning_id, for_update=True, conn=conn)
        if meaning is None:
            raise JournalNotFound(f"отклонённого смысла №{int(meaning_id)} нет")
        if meaning["returned_at"] is not None:
            raise JournalRefused("этот смысл уже возвращён в предложения")
        source = feedback_store.get_action(int(meaning["proposal_id"]), conn=conn) if meaning["proposal_id"] else None
        rule = {key: meaning[key] for key in ("agent", "step", "category", "topic", "text")}
        rule["name"] = (((source or {}).get("details") or {}).get("rule") or {}).get("name")
        action_id = create_proposal(
            rule, rule_kind=meaning["rule_kind"] or "new", replaces=meaning["replaces"] or [],
            event_ids=meaning["event_ids"] or [], quote=meaning["quote"], slice_id=None, author=author,
            details={"returned_from": int(meaning["id"]), "signals": [int(one) for one in meaning["signal_ids"] or []]},
            conn=conn)
        rejected_meanings_store.mark_returned(meaning["id"], proposal_id=action_id, author=author, conn=conn)
        conn.commit()
    return {"proposal_id": action_id}


def offer_again(proposal_id: int, *, author: str | None, user_id: int | None) -> dict[str, Any]:
    """«В предложения» из истории правил: то, что ни разу не согласовали (отклонённое или не решённое в срок), снова ждёт
    решения. Проверки у него нет: её получит, если следующее недельное сведение правило повторит."""
    proposal = feedback_store.get_action(proposal_id)
    if proposal is None or proposal["kind"] != RULE_PROPOSAL:
        raise JournalNotFound(f"предложения правила №{int(proposal_id)} нет")
    if proposal["status"] == DISMISSED:
        meaning = rejected_meanings_store.of_proposals([proposal_id]).get(int(proposal_id))
        if meaning is None or meaning["returned_at"] is not None:
            raise JournalRefused("правило уже возвращено в предложения")
        return return_meaning(int(meaning["id"]), author=author, user_id=user_id)
    if proposal["status"] != STALE:
        raise JournalRefused("вернуть в предложения можно только то, что ни разу не согласовали")
    with connection.get_connection() as conn:
        found = feedback_store.get_action(proposal_id, for_update=True, conn=conn)
        details = found["details"] or {}
        if details.get("offered_as"):
            raise JournalRefused("правило уже возвращено в предложения")
        rule = dict(details.get("rule") or {})
        acting = {int(one["id"]) for one in (expert_rules_store.current_set(rule["agent"], conn=conn) or {}).get("rules") or []}
        replaces = [int(one) for one in details.get("replaces") or []]
        # Уточнять и сводить можно только действующие правила: если набор с тех пор сменился, это новое правило.
        live = bool(replaces) and set(replaces) <= acting
        action_id = create_proposal(
            rule, rule_kind=(details.get("rule_kind") or "new") if live else "new", replaces=replaces if live else [],
            event_ids=found["event_ids"] or [], quote=found["quote"], slice_id=None, author=author,
            details={"returned_from_proposal": int(found["id"]), "signals": details.get("signals") or [],
                     "quotes": details.get("quotes") or []}, conn=conn)
        feedback_store.set_status(int(found["id"]), STALE, details={"offered_as": action_id}, conn=conn)
        conn.commit()
    return {"proposal_id": action_id}


def take_back(proposal_id: int, *, author: str | None, user_id: int | None) -> dict[str, Any]:
    """Взять решение назад: предложение снова ждёт, с той же проверкой. Согласованное: его правило выходит из набора, а
    то, что оно уточнило, свело или сняло, возвращается; согласованное после него остаётся. Отклонённое: смысл больше
    не «не предлагать»."""
    with connection.get_connection() as conn:
        proposal = feedback_store.get_action(proposal_id, for_update=True, conn=conn)
        if proposal is None or proposal["kind"] != RULE_PROPOSAL:
            raise JournalNotFound(f"предложения правила №{int(proposal_id)} нет")
        details = proposal["details"] or {}
        step: dict[str, Any] = {}
        if proposal["status"] == DISMISSED:
            meaning = rejected_meanings_store.of_proposals([proposal["id"]]).get(int(proposal["id"]))
            if meaning is not None and meaning["returned_at"] is None:
                rejected_meanings_store.mark_returned(meaning["id"], proposal_id=proposal["id"], author=author, conn=conn)
        elif proposal["status"] == APPLIED_STATUS:
            step = _withdraw(proposal, details, author=author, user_id=user_id, conn=conn)
        else:
            raise JournalRefused(f"брать назад нечего: предложение {STATUS_RU.get(proposal['status'])}")
        feedback_store.set_status(proposal["id"], PENDING, conn=conn)
        feedback_store.create_action(UNDO, APPLIED_STATUS, parent_id=proposal["id"], agents=proposal["agents"],
                                     author=author, user_id=user_id, details=step, conn=conn)
        conn.commit()
    return {"status": PENDING}


def _withdraw(proposal: dict[str, Any], details: dict[str, Any], *, author: str | None, user_id: int | None,
              conn) -> dict[str, Any]:
    """Согласованное предложение выходит из набора. Его версия ещё действует: снова действует прежняя; после неё
    согласовали другое: новая версия без него."""
    applied = expert_rules_store.set_of_action(proposal["id"], conn=conn)
    if applied is None:
        raise JournalRefused("у предложения нет версии набора, отменять нечего")
    try:
        if applied["current"]:
            return {"rollback": expert_rules_store.rollback(int(applied["id"]), conn=conn)}
        own = expert_rules_store.rule_of_action(proposal["id"], conn=conn)
        return {"reissue": expert_rules_store.reissue(
            applied["agent"], drop=[own] if own else [], add=details.get("replaces") or [], action_id=None, author=author,
            user_id=user_id, conn=conn)}
    except RulesRefused as exc:
        raise JournalRefused(str(exc)) from exc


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
    proposal = feedback_store.get_action(proposal_id)
    if proposal is None or proposal["kind"] != RULE_PROPOSAL:
        raise JournalNotFound(f"предложения правила №{int(proposal_id)} нет")
    if proposal["status"] != APPLIED_STATUS:
        raise JournalRefused(f"откатить можно только применённое правило: сейчас {STATUS_RU.get(proposal['status'])}")
    applied = expert_rules_store.set_of_action(proposal["id"])
    if applied is None:
        raise JournalRefused("у предложения нет версии набора, откатывать нечего")
    return rollback_set(int(applied["id"]), author=author, user_id=user_id)


def rollback_set(set_id: int, *, author: str | None, user_id: int | None,
                 whole_list: bool = False, since: int | None = None) -> dict[str, Any]:
    """Откатить действующую версию набора (из предложения или из тревоги сторожа): действует прежняя. whole_list (из
    тревоги): снимаются и все версии, которые подряд до неё выпустили согласования того же недельного списка (сдвиг
    решений дал набор целиком); since: и все версии, начиная с этой (сторож сравнивал их вместе). Предложения, которые
    выпустили снятые версии, «отменены» с шагом отката в пути."""
    applied = expert_rules_store.set_by_id(set_id)
    steps = len(_rollback_chain(applied, whole_list=whole_list, since=since)[0]) if applied else 1
    with connection.get_connection() as conn:
        try:
            done = expert_rules_store.rollback(set_id, conn=conn, steps=steps)
        except RulesRefused as exc:
            raise JournalRefused(str(exc)) from exc
        for version in done["undone"]:
            # Версию выпустило согласование предложения или «Убрать» и «Вернуть» в истории правил.
            source = (feedback_store.get_action(int(version["action_id"]), for_update=True, conn=conn)
                      if version["action_id"] else None)
            if source is None:
                continue
            if source["kind"] == RULE_PROPOSAL and source["status"] == APPLIED_STATUS:
                feedback_store.set_status(source["id"], UNDONE, conn=conn)
            feedback_store.create_action(UNDO, APPLIED_STATUS, parent_id=source["id"], agents=source["agents"],
                                         author=author, user_id=user_id, details={"rollback": done}, conn=conn)
        now = expert_rules_store.current_set(done["agent"], conn=conn) or {}
        expert_rules_store.settle_proposals(applied["rule_ids"], now.get("rule_ids") or [], conn=conn)
        conn.commit()
    return {"status": UNDONE, **done}


def _rollback_chain(applied_set: dict[str, Any], *, whole_list: bool, since: int | None = None
                    ) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Что снимет откат: версии от этой назад (одна; since: до этой версии включительно; whole_list: и те, что подряд до
    них выпустили согласования предложений того же недельного списка) и версия, которая станет действующей (None:
    версия 0, правил нет)."""
    chain = expert_rules_store.lineage(int(applied_set["id"]))
    undone = [one for one in chain if since and int(one["version"]) >= since] or chain[:1]
    listed: set[int] = set()
    if whole_list and undone[-1].get("action_id"):
        found = feedback_store.list_of(int(undone[-1]["action_id"]))
        listed = {int(one) for one in ((found or {}).get("details") or {}).get("proposals") or []}
    for version in chain[len(undone):]:
        if not version.get("action_id") or int(version["action_id"]) not in listed:
            break
        undone.append(version)
    return undone, chain[len(undone)] if len(chain) > len(undone) else None


def _checked_proposals(check: dict[str, Any]) -> list[int]:
    """Предложения, которые мерила проверка набора: их называет её строка журнала."""
    action = feedback_store.get_action(int(check["action_id"])) if check.get("action_id") else None
    return [int(one) for one in ((action or {}).get("details") or {}).get("proposals") or []]


def flow_shift_pct() -> float:
    """Порог сдвига потока (настройка контура): больше него при «эффект не виден» сначала разметка."""
    from oiltech_digest import feedback_settings

    return float(feedback_settings.current()["flow_shift_pct"])


# --- Набор правил для вкладки --------------------------------------------------------------------


def rollback_preview(applied_set: dict[str, Any] | None, *, whole_list: bool = False,
                     since: int | None = None) -> dict[str, Any] | None:
    """Что сделает откат действующей версии (подтверждение на экране): какие версии снимутся (whole_list: и
    согласованные подряд из того же недельного списка; since: и все, начиная с этой), к какой версии, какие правила перестанут действовать для новых
    решений и какие (уточнённые, сведённые или снятые этими версиями) снова будут действовать. Не действующая версия:
    None."""
    if not applied_set or not applied_set.get("current"):
        return None
    undone, previous = _rollback_chain(applied_set, whole_list=whole_list, since=since)
    now = [int(one) for one in applied_set.get("rule_ids") or []]
    kept = [int(one) for one in (previous or {}).get("rule_ids") or []]
    stops, returns = [one for one in now if one not in kept], [one for one in kept if one not in now]
    rules = {int(row["id"]): row for row in expert_rules_store.issued_rules()}
    return {"agent_label": expert_rules.agent_label(applied_set["agent"]), "from_version": int(applied_set["version"]),
            "to_version": int(previous["version"]) if previous else 0,
            "versions": [int(one["version"]) for one in undone],
            "stops": [_named(rules[one]) for one in stops if one in rules],
            "returns": [_named(rules[one]) for one in returns if one in rules]}


def _named(rule: dict[str, Any]) -> dict[str, Any]:
    """Правило в подтверждении отката: имя, текст и отметки, на которых оно стоит."""
    return {"id": int(rule["id"]), "name": rule["name"], "text": rule["text"],
            "event_ids": [int(one) for one in rule["event_ids"] or []],
            "quotes": [one for one in rule["quotes"] or [rule["quote"]] if one]}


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


