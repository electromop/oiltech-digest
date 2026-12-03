"""Журнал ОС (#189, спека #187; ОС v2): вкладка «Обратная связь», один журнал отметок и действий по обеим
витринам.

С ОС v2 журнал из вкладок: «Применено автоматически» (что отметки администратора сделали с карточкой сразу:
feedback_journal_applied), «Изменение правил агентов» (предложения правил эксперта и проверки наборов) и «История»
(отметки без действия, прежние предложения по карточке, задачи выборки). Общие фильтры: неделя (по умолчанию текущая,
с понедельника по воскресенье по Москве), витрина, агент, карточка по номеру или словам заголовка. Строка: заголовок
карточки, кто и когда, одна строка итога, статус по тому, что произошло, путь действия только где шагов больше двух.
Журнал видят все допущенные (настройка «кто видит вкладку»); решения, отмена и закрытие задачи только у
администратора (ADR 0004, поправка 12.11).
"""

from __future__ import annotations

import logging
from datetime import date, datetime, time, timedelta
from typing import Any

from oiltech_digest import (consumer_reactions_journal, feedback_changes, feedback_describe, feedback_journal_applied,
                            feedback_review_reactions, feedback_rules, feedback_rules_view, feedback_settings,
                            feedback_undo, participant_edits_journal)
from oiltech_digest.db import (connection, feedback_journal_store, feedback_store, participant_edits_store,
                               rule_check_store)
from oiltech_digest.db.feedback_marks_store import PART_LABELS
from oiltech_digest.db.feedback_store import (APPLIED, APPLIED_STATUS, APPROVED, DECISION, DISMISSED, DONE, IMMEDIATE,
                                              LIST_CHECK, MODIFIED, PARTICIPANT_EDIT, PENDING, PROPOSAL, RULE_PROPOSAL,
                                              SAMPLE_TASK, SET_CHECK, STALE, WATCH_ALARM)
from oiltech_digest.feed_window import MSK
# Отказ, «нет такого», статусы словами и шаг пути живут в базовом модуле: их берут и модули действий журнала.
from oiltech_digest.feedback_journal_base import STATUS_RU, JournalNotFound, JournalRefused  # noqa: F401
from oiltech_digest.feedback_journal_base import iso as _iso
from oiltech_digest.feedback_journal_base import step as _step
from oiltech_digest.feedback_card_proposals import AUTHOR as REVIEW_AUTHOR

logger = logging.getLogger(__name__)

DECISIONS = {"approve": APPROVED, "modify": MODIFIED, "dismiss": DISMISSED}
_DECISION_RU = {APPROVED: "Согласовано", MODIFIED: "Изменено", DISMISSED: "Отклонено, остаётся в журнале"}
# Оценки, у которых у администратора есть явное действие (#188): «Не тот блок», «Дубль», «Не релевантно».
_EXPLICIT_VERDICTS = ("wrong_block", "merge_duplicate", "wrong_domain")
_AWAITS = "Ждёт недельного среза"


# --- Явное действие администратора из формы ОС ---------------------------------------------------


def record_immediate(event_id: int, signal_id: int, changes: list[dict[str, Any]], *, author: str | None,
                     user_id: int | None) -> int | None:
    """Строка «сразу» к отметке администратора: что применено и каким было до него; по ней отмена из журнала."""
    changes = [change for change in changes if change]
    if not changes:
        return None
    agents = [_agent_of(change["field"]) for change in changes]
    return feedback_store.create_action(IMMEDIATE, DONE, signal_id=signal_id, event_ids=[event_id],
                                        agents=[agent for agent in agents if agent], details={"changes": changes},
                                        author=author, user_id=user_id)


def after_restore(signal_id: int, *, author: str | None, user_id: int | None) -> None:
    """«Вернуть» в «Убрано людьми» мимо журнала: уборка, которую вернули, в журнале отменена."""
    feedback_undo.after_restore(signal_id, author=author, user_id=user_id)


def _agent_of(field: str) -> str | None:
    if field == "correction":
        return "summary"
    if field == "returned":
        return "otbor"
    spec = feedback_changes.FIELDS.get(field)
    return spec.agent if spec else None


# --- Строки журнала ------------------------------------------------------------------------------


TABS = ("applied", "proposed", "consumer", "rules", "history")
# Вкладка → виды строк прежнего журнала: недельный список правил и проверки наборов; решённые предложения правил,
# отметки без действия, предложения по карточке и задачи выборки.
_TAB_KINDS = {"rules": (RULE_PROPOSAL, SET_CHECK, LIST_CHECK, WATCH_ALARM),
              "history": (RULE_PROPOSAL, PROPOSAL, SAMPLE_TASK, WATCH_ALARM)}
RULE_KIND_FILTER = ("new", "refine", "merge", "remove")
# Итог проверки набора агента у предложения правила: лучше, хуже, эффект не виден, готовой проверки нет.
VERDICT_FILTER = ("better", "worse", "unseen", "none")


def week_bounds(week: str | None, *, today: date | None = None) -> tuple[datetime | None, datetime | None, date | None]:
    """Неделя журнала с понедельника по воскресенье по Москве: (начало, конец, понедельник). week: любой день недели
    ГГГГ-ММ-ДД; пусто: текущая; «all»: без недели. ValueError: не дата."""
    if week == "all":
        return None, None, None
    day = date.fromisoformat(week) if week else (today or datetime.now(MSK).date())
    monday = day - timedelta(days=day.isoweekday() - 1)
    start = datetime.combine(monday, time(), MSK)
    return start, start + timedelta(days=7), monday


def entries(*, is_admin: bool, tab: str | None = None, status: str | None = None, showcase: str | None = None,
            agent: str | None = None, author: str | None = None, signal_id: int | None = None, q: str | None = None,
            kind: str | None = None, week: str | None = None, edit: str | None = None, undone: bool = False,
            reaction: str | None = None, rule_kind: str | None = None, verdict: str | None = None, limit: int = 100,
            offset: int = 0) -> dict[str, Any]:
    """Строки журнала по вкладке и фильтрам, новые сверху. Без вкладки: весь журнал прежнего вида (и без недели, если
    её не назвали)."""
    since, until, monday = week_bounds(week) if (tab or week) else (None, None, None)
    # Варианты фильтра «Автор»: у правок участников их авторы, у остальных вкладок авторы отметок.
    authors = participant_edits_store.authors() if tab == "proposed" else feedback_journal_store.mark_authors()
    found = {"authors": authors,
             "counts": {"rules": feedback_journal_store.rules_waiting(),
                        "proposed": participant_edits_store.pending_count()},
             "week": {"start": monday.isoformat(), "end": (monday + timedelta(days=6)).isoformat()} if monday else None}
    if tab == "applied":
        return {**found, "entries": feedback_journal_applied.entries(
            is_admin=is_admin, since=since, until=until, showcase=showcase, agent=agent, signal_id=signal_id, q=q,
            edit=edit, undone=undone, limit=limit, offset=offset)}
    if tab == "consumer":
        return {**found, "entries": consumer_reactions_journal.entries(
            since=since, until=until, showcase=showcase, agent=agent, signal_id=signal_id, q=q, reaction=reaction,
            limit=limit, offset=offset)}
    if tab == "proposed":
        return {**found, "entries": participant_edits_journal.entries(
            is_admin=is_admin, since=since, until=until, showcase=showcase, agent=agent, signal_id=signal_id, q=q,
            status=status, author=author, limit=limit, offset=offset)}
    take = int(limit) + int(offset)
    history_end, slice_end = feedback_journal_store.slice_bounds()
    common = {"showcase": showcase, "agent": agent, "author": author, "signal_id": signal_id, "since": since,
              "until": until, "q": q}
    with_marks = (tab in (None, "history")) and kind in (None, "mark")
    # Отметки с действием «сразу» живут во вкладке «Применено автоматически»: «История» отбирает их запросом, чтобы
    # пачка таких отметок не вытесняла остальные за предел страницы.
    marks = feedback_journal_store.journal_marks(status=status, limit=take, history_end=history_end,
                                                 slice_end=slice_end, without_action=tab == "history",
                                                 **common) if with_marks else []
    allowed = _TAB_KINDS.get(tab or "", feedback_store.TOP_KINDS)
    kinds = [kind] if kind in allowed else list(allowed)
    rules = {"rules": "list", "history": "history"}.get(tab or "")
    actions = [] if kind == "mark" else feedback_journal_store.journal_actions(
        status=status, kinds=kinds, limit=take, rules=rules, rule_kind=rule_kind if tab == "rules" else None, **common)
    rows = sorted([("mark", row) for row in marks] + [("action", row) for row in actions],
                  key=lambda item: (item[1]["created_at"], item[0] == "action", item[1]["id"]), reverse=True)
    if verdict and tab == "rules":
        rows = _with_verdict(rows, verdict)
    rows = rows[int(offset):int(offset) + int(limit)]
    mark_rows = [row for kind_, row in rows if kind_ == "mark"]
    action_rows = [row for kind_, row in rows if kind_ == "action"]
    steps = feedback_store.children([row["id"] for row in action_rows]
                                    + [row["im_id"] for row in mark_rows if row["im_id"]])
    proposals = feedback_store.proposals_for_events([row["id"] for row in mark_rows])
    basis = feedback_store.marks_by_id([one for row in action_rows for one in row["event_ids"]])
    reaction_basis = feedback_review_reactions.basis([one for row in action_rows
                                                      for one in (row["details"] or {}).get("reaction_ids") or []])
    checks = rule_check_store.latest([row["id"] for row in action_rows if row["kind"] in (SET_CHECK, LIST_CHECK)])
    # У предложения правила: проверка набора его агента, которая его мерила (допуск к согласованию).
    checks |= rule_check_store.for_proposals([row["id"] for row in action_rows if row["kind"] == RULE_PROPOSAL])
    built = [(_mark_entry(row, steps, proposals, (history_end, slice_end), is_admin) if kind_ == "mark"
              else _action_entry(row, steps, basis, is_admin, checks, reaction_basis)) for kind_, row in rows]
    return {**found, "entries": [_shaped(one) for one in built]}


def _with_verdict(rows: list[tuple[str, dict[str, Any]]], verdict: str) -> list[tuple[str, dict[str, Any]]]:
    """Предложения правил с этим итогом проверки набора их агента («none»: готовой проверки нет); прочие строки
    вкладки (проверки наборов, тревоги сторожа) остаются."""
    ids = [int(row["id"]) for kind_, row in rows if kind_ == "action" and row["kind"] == RULE_PROPOSAL]
    checks = rule_check_store.for_proposals(ids)
    return [(kind_, row) for kind_, row in rows
            if kind_ != "action" or row["kind"] != RULE_PROPOSAL
            or (feedback_rules.approval(checks.get(int(row["id"])))["verdict"] or "none") == verdict]


def _shaped(entry: dict[str, Any]) -> dict[str, Any]:
    """Строка по разбору интерфейса: статус словами по тому, что произошло, строка итога, путь только где шагов больше
    двух (иначе его заменяет строка итога)."""
    path = entry.get("path") or []
    return {**entry, "status_label": entry.get("status_label") or _status_label(entry),
            "result": entry.get("result") or _result(entry), "path": path if len(path) > 2 else []}


def _status_label(entry: dict[str, Any]) -> str:
    if entry["kind"] == "mark":
        if entry.get("action_id"):
            return STATUS_RU.get(entry["status"], entry["status"])
        if entry.get("awaits_slice"):
            return "ждёт среза"
        if entry.get("read_by_slice"):
            return "учтено срезом"
        return "в предложении" if entry.get("proposals") else "записано"
    return STATUS_RU.get(entry["status"], entry["status"])


def _result(entry: dict[str, Any]) -> str:
    if entry["kind"] == "mark":
        if entry.get("read_by_slice"):
            return "Учтено недельным срезом"
        return "; ".join(entry.get("system") or []) or "Записано, карточку не меняет"
    if entry["kind"] == SAMPLE_TASK:
        return f"Публикаций на просмотр: {len(entry.get('publications') or [])}"
    if entry["kind"] == PROPOSAL:
        return "; ".join(f"{one.get('label')}: {one.get('previous') or 'не определено'} → {one.get('shown')}"
                         for one in (entry.get("changes") or [])[:2])
    if entry["kind"] == RULE_PROPOSAL:
        text = str((entry.get("rule") or {}).get("text") or "")
        # «Снять» показывает текст действующего правила: строка итога называет, что с ним будет.
        return f"Снять правило: {text}" if entry.get("rule_kind") == "remove" else text
    return ""


def _mark_entry(row: dict[str, Any], steps: dict[int, list[dict[str, Any]]], proposals: dict[int, list[dict[str, Any]]],
                bounds: tuple[datetime | None, datetime | None], is_admin: bool) -> dict[str, Any]:
    """Отметка: что пришло и что с ней сделала система. bounds: конец истории (выкат одной формы ОС, до него среза не
    было) и конец окна последнего выполненного среза."""
    history_end, slice_end = bounds
    history = history_end is not None and row["created_at"] <= history_end
    path = [_step("Записано" if row["role"] != "admin" else "Записано: отметка администратора", row["created_at"],
                  row["author"])]
    system = _done_at_once(row, history)
    if row["im_id"] and system:
        path.append(_step("Сразу: " + "; ".join(system), row["created_at"], None))
        path += [_step(_undo_label(step), step["created_at"], step["author"]) for step in steps.get(row["im_id"], [])]
    elif system:
        path.append(_step(system[0], row["created_at"], None))
    found = proposals.get(int(row["id"])) or []
    for proposal in found:
        path.append(_step(f"В предложении №{proposal['id']}: {STATUS_RU.get(proposal['status'], proposal['status'])}",
                          None, None))
    # Срез читает записи блока ОС после выката одной формы ОС; путь отметки с явным действием ведёт «сразу».
    read = False
    if row["signal_id"] and row["is_block"] and not found and not system and not history:
        waits = slice_end is None or row["created_at"] > slice_end
        label = _AWAITS if waits else "Учтено недельным срезом: без предложения"
        path.append(_step(label, None, None))
        system = [label] if waits else []
        read = not waits
    acted = _acted(row)
    return {
        "key": f"mark:{row['id']}", "kind": "mark", "id": int(row["id"]), "at": _iso(row["created_at"]),
        "author": row["author"], "role": row["role"],
        "role_label": feedback_describe.role_label(row["role"], without="автор материала"),
        "signal_id": row["signal_id"],
        "signal_title": row["signal_title"], "showcase": row["showcase"], "agents": list(row["agents"] or []),
        "status": row["status"], "verdict": row["verdict"], "reason": row["reason"], "comment": row["comment"],
        "corrected_title": row["corrected_title"], "corrected_thesis": row["corrected_thesis"],
        "duplicate_of_signal_id": row["duplicate_of_signal_id"], "applied": row["applied"], "system": system,
        "awaits_slice": system == [_AWAITS], "read_by_slice": read, "path": path, "action_id": row["im_id"],
        # Отменять есть что, только пока на карточке лежит хоть одно изменение строки «сразу».
        "can_undo": is_admin and row["im_id"] is not None and row["im_status"] == DONE and acted.get("live", False),
        "proposals": found, **{key: value for key, value in acted.items() if key != "live"},
        "details": {key: row[key] for key in ("reason", "comment", "corrected_title", "corrected_thesis",
                                              "duplicate_of_signal_id") if row.get(key)},
    }


def _acted(row: dict[str, Any]) -> dict[str, Any]:
    """Отметка с действием «сразу»: статус и строка итога по тому, что произошло (как во вкладке «Применено
    автоматически»), а не «сделано» у отметки, по которой ничего не легло."""
    if not row["im_id"]:
        return {}
    details = row["im_details"] or {}
    changes, refused = details.get("changes") or [], details.get("refused") or []
    pending = [{"part": one.get("part"), "label": PART_LABELS.get(one.get("part"), "")}
               for one in details.get("pending") or []]
    status = feedback_journal_applied.status_of(row["im_status"], changes, refused, pending)
    shown = [{"text": feedback_describe.describe(change), "undone": bool(change.get("undone_at"))} for change in changes]
    return {"status_label": feedback_journal_applied.STATUS_LABELS[status],
            "result": feedback_journal_applied.result_line(shown, refused, pending),
            "live": any(not one["undone"] for one in shown)}


def _done_at_once(row: dict[str, Any], history: bool) -> list[str]:
    """Что легло на карточку сразу: по строке «сразу»; у правок и явных действий до журнала ОС (строки «сразу» и отмены
    из журнала у них нет): словами."""
    if row["im_id"]:
        details = row["im_details"] or {}
        return ([feedback_describe.describe(change) for change in details.get("changes") or []]
                + [f"Ждёт: {PART_LABELS.get(one.get('part'), one.get('part'))}"
                   for one in details.get("pending") or []]
                + [f"Не применено: {one.get('label')}: {one.get('reason')}" for one in details.get("refused") or []])
    has_correction = bool((row["corrected_title"] or "").strip() or (row["corrected_thesis"] or "").strip())
    if row["applied"] and has_correction and (history or row["role"] == "admin"):
        return ["Правка легла на карточку сразу (до журнала ОС)"]
    if row["applied"] and row["role"] == "admin" and row["verdict"] in _EXPLICIT_VERDICTS and not history:
        return ["Явное действие администратора (до журнала ОС)"]
    return []


def _action_entry(row: dict[str, Any], steps: dict[int, list[dict[str, Any]]], basis: dict[int, dict[str, Any]],
                  is_admin: bool, checks: dict[int, dict[str, Any]] | None = None,
                  reaction_basis: dict[int, dict[str, Any]] | None = None) -> dict[str, Any]:
    details = row["details"] or {}
    entry = {
        "key": f"action:{row['id']}", "kind": row["kind"], "id": int(row["id"]), "at": _iso(row["created_at"]),
        "author": row["author"] or REVIEW_AUTHOR, "role": None, "signal_id": row["signal_id"],
        "signal_title": row["signal_title"], "showcase": row["showcase"], "agents": list(row["agents"] or []),
        "status": row["status"], "quote": row["quote"], "event_ids": [int(one) for one in row["event_ids"] or []],
    }
    own_steps = steps.get(row["id"], [])
    if row["kind"] in feedback_rules_view.JOURNAL_KINDS:
        return feedback_rules_view.journal_entry(row, own_steps, [_basis(basis[one]) for one in entry["event_ids"]
                                                             if one in basis], (checks or {}).get(int(row["id"])),
                                            is_admin, entry)
    if row["kind"] == IMMEDIATE:
        system = [feedback_describe.describe(change) for change in details.get("changes") or []]
        path = [_step("Сразу: " + "; ".join(system), row["created_at"], row["author"])]
        path += [_step(_undo_label(step), step["created_at"], step["author"]) for step in own_steps]
        return {**entry, "system": system, "path": path, "action_id": int(row["id"]),
                "can_undo": is_admin and row["status"] == DONE}
    if row["kind"] == SAMPLE_TASK:
        publications = details.get("publications") or []
        path = [_step(f"Задача выборки: {len(publications)} отклонённых «Отбором» публикаций на просмотр",
                      row["created_at"], None)]
        path += [_step("Просмотрено", step["created_at"], step["author"]) for step in own_steps]
        return {**entry, "publications": publications, "month": details.get("month"), "path": path,
                "can_close": is_admin and row["status"] == PENDING}
    path = [_step(f"Предложено разбором ОС (срез №{row['slice_id']})" if row["slice_id"] else
                  "Предложено разбором ОС", row["created_at"], None)]
    path += [_path_step(step) for step in own_steps]
    stale = None
    if row["status"] == STALE:
        reason = details.get("stale_reason") or (f"заменено предложением №{details['superseded_by']}"
                                                if details.get("superseded_by") else "без решения")
        # Причина и в строке итога: путь из двух шагов строка не показывает.
        stale = f"Устарело: {reason}"
        path.append(_step(stale, row["updated_at"], None))
    proposed = details.get("changes") or []
    # «Изменить»: на карточку легла формулировка администратора, её и показываем; предложение разбора рядом.
    modified = next(((step["details"] or {}).get("changes") for step in own_steps
                     if step["kind"] == DECISION and step["status"] == MODIFIED), None)
    return {
        **entry, "changes": modified or proposed, "proposed_changes": proposed if modified else None, "path": path,
        "basis": [_basis(basis[one]) for one in entry["event_ids"] if one in basis],
        # Отклики потребителя выпуска (#200): отдельным списком рядом с отметками, без автора.
        "reactions": [(reaction_basis or {})[one] for one in details.get("reaction_ids") or []
                      if one in (reaction_basis or {})],
        "can_decide": is_admin and _decidable(row, own_steps),
        "can_undo": is_admin and row["status"] == APPLIED_STATUS,
        **({"result": stale} if stale else {}),
    }


def _path_step(step: dict[str, Any]) -> dict[str, Any]:
    """Шаг пути предложения: подпись по тому, что записано в шаге, а не по его статусу (статус меняет отмена)."""
    details = step["details"] or {}
    if step["kind"] == DECISION:
        return _step(_DECISION_RU.get(step["status"], step["status"]), step["created_at"], step["author"])
    if step["kind"] == APPLIED:
        refused = "; ".join(f"{one['label']}: {one['reason']}" for one in details.get("refused") or [])
        if details.get("changes"):
            text = "Применено системой" + (f". Не применено: {refused}" if refused else "")
        else:
            text = "Не применено" + (f": {refused}" if refused else "")
        return _step(text, step["created_at"], step["author"])
    return _step(_undo_label(step), step["created_at"], step["author"])


def _undo_label(step: dict[str, Any]) -> str:
    details = step.get("details") or {}
    text = "Отменено кнопкой «Вернуть»" if details.get("via") == "restore" else "Отменено"
    pairs = [change["root"] for change in details.get("undone") or [] if change.get("field") == "duplicate_of"]
    if pairs:
        text += "; для «Дедупа» записано «не одно событие» с №" + ", №".join(str(one) for one in pairs)
    if details.get("failed"):
        text += f"; не целиком: {details['failed']}"
    return text


def _basis(mark: dict[str, Any]) -> dict[str, Any]:
    return {"id": int(mark["id"]), "author": mark["author"], "role": mark["role"], "at": _iso(mark["created_at"]),
            "verdict": mark["verdict"], "reason": mark["reason"], "comment": mark["comment"],
            "corrected_title": mark["corrected_title"], "corrected_thesis": mark["corrected_thesis"],
            "duplicate_of_signal_id": mark["duplicate_of_signal_id"]}


# --- Решения администратора ----------------------------------------------------------------------


def _decidable(proposal: dict[str, Any], steps: list[dict[str, Any]]) -> bool:
    """Ждёт решения; или согласовано, а применить не вышло ничего (отказ по всем полям, сбой): решить можно снова."""
    if proposal["status"] == PENDING:
        return True
    applied = any(step["kind"] == APPLIED and (step["details"] or {}).get("changes") for step in steps)
    return proposal["status"] in (APPROVED, MODIFIED) and not applied


def decide(proposal_id: int, decision: str, *, author: str | None, user_id: int | None,
           changes: list[dict[str, Any]] | None = None, text: str | None = None,
           reason: str | None = None) -> dict[str, Any]:
    """«Согласовать», «изменить» (новая формулировка тех же полей) или «убрать». Согласованное и изменённое система
    применяет к карточке сразу записью журнала с именем администратора; убранное остаётся в журнале. Предложение
    правила: text: новая формулировка правила (отказ), reason: причина при «эффект не виден» (feedback_rules.decide).
    Правка участника: только «Принять» или «Отклонить» (participant_edits.decide)."""
    from oiltech_digest import feedback_card_proposals

    status = DECISIONS.get(decision)
    if status is None:
        raise JournalRefused("решение: согласовать, изменить или убрать")
    found = feedback_store.get_action(proposal_id)
    if found is not None and found["kind"] == RULE_PROPOSAL:
        return feedback_rules.decide(proposal_id, decision, author=author, user_id=user_id, text=text,
                                     reason=reason)
    if found is not None and found["kind"] == PARTICIPANT_EDIT:
        from oiltech_digest import participant_edits

        return participant_edits.decide(proposal_id, decision, author=author, user_id=user_id)
    with connection.get_connection() as conn:
        proposal = feedback_store.get_action(proposal_id, for_update=True, conn=conn)
        if proposal is None or proposal["kind"] != PROPOSAL:
            raise JournalNotFound(f"предложения №{int(proposal_id)} нет")
        if not _decidable(proposal, feedback_store.children([proposal["id"]])[proposal["id"]]):
            raise JournalRefused(f"предложение уже не ждёт решения: {STATUS_RU.get(proposal['status'])}")
        proposed = (proposal["details"] or {}).get("changes") or []
        final = proposed
        if status == MODIFIED:
            final = feedback_card_proposals.admin_changes(proposal["signal_id"], proposed, changes or [])
        feedback_store.set_status(proposal["id"], status, conn=conn)
        feedback_store.create_action(DECISION, status, signal_id=proposal["signal_id"], parent_id=proposal["id"],
                                     details={"changes": final} if status == MODIFIED else {}, author=author,
                                     user_id=user_id, conn=conn)
        conn.commit()
    if status == DISMISSED:
        return {"status": DISMISSED}
    return _apply_proposal(proposal, final, status=status, author=author, user_id=user_id)


def _apply_proposal(proposal: dict[str, Any], changes: list[dict[str, Any]], *, status: str, author: str | None,
                    user_id: int | None) -> dict[str, Any]:
    """Применить изменения по одному; что применено и что нет, ложится строкой «применение» в любом случае: и при
    отказе поля, и при сбое (иначе применённое осталось бы без записи и без отмены)."""
    applied, refused = [], []
    for change in sorted(changes, key=lambda one: one["field"] == "removed"):
        label = feedback_changes.FIELDS[change["field"]].label
        try:
            applied.append(feedback_changes.apply_change(proposal["signal_id"], change["field"], change["value"],
                                                         author=author, user_id=user_id))
        except feedback_changes.ChangeRefused as exc:
            refused.append({"field": change["field"], "label": label, "reason": str(exc)})
        except Exception as exc:  # noqa: BLE001 - сбой одного поля не теряет записи о применённых
            logger.exception("feedback_apply_failed proposal=%s field=%s", proposal["id"], change["field"])
            refused.append({"field": change["field"], "label": label, "reason": f"сбой: {str(exc)[:200]}"})
    final = APPLIED_STATUS if applied else status
    with connection.get_connection() as conn:
        feedback_store.create_action(APPLIED, final, signal_id=proposal["signal_id"], parent_id=proposal["id"],
                                     details={"changes": applied, "refused": refused}, author=author,
                                     user_id=user_id, conn=conn)
        feedback_store.set_status(proposal["id"], final, details={"refused": refused} if refused else None, conn=conn)
        conn.commit()
    return {"status": final, "applied": len(applied), "refused": refused}


def undo(action_id: int, *, author: str | None, user_id: int | None, change: int | None = None) -> dict[str, Any]:
    """Отменить явное действие администратора или применённое улучшение: прежнее состояние карточки, целиком или одно
    изменение (change: его номер в строке)."""
    return feedback_undo.undo(action_id, change=change, author=author, user_id=user_id)


def close_task(action_id: int, *, author: str | None, user_id: int | None) -> dict[str, Any]:
    """Задача выборки просмотрена: «сделано»."""
    with connection.get_connection() as conn:
        action = feedback_store.get_action(action_id, for_update=True, conn=conn)
        if action is None or action["kind"] != SAMPLE_TASK:
            raise JournalNotFound(f"задачи №{int(action_id)} нет")
        if action["status"] != PENDING:
            raise JournalRefused(f"задача уже не ждёт: {STATUS_RU.get(action['status'])}")
        feedback_store.set_status(action["id"], DONE, conn=conn)
        feedback_store.create_action(DECISION, DONE, parent_id=action["id"], author=author, user_id=user_id,
                                     conn=conn)
        conn.commit()
    return {"status": DONE}


def expire_stale() -> int:
    """Предложения и правки участников без решения дольше своего срока из настроек: «устарело», остаются в журнале и
    карточку не меняют."""
    settings = feedback_settings.current()
    # Предложение правила без решения не устаревает по сроку: его заменяет следующий недельный список («перенесено»).
    expired = feedback_store.expire_pending(kinds=(PROPOSAL,), older_than_days=int(settings["proposal_lifetime_days"]))
    return expired + feedback_store.expire_pending(kinds=(PARTICIPANT_EDIT,),
                                                   older_than_days=int(settings["participant_edit_days"]))
