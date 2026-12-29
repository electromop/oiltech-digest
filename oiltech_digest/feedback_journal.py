"""Журнал обратной связи: что в него пишут явные действия администратора, решения по правкам и правилам, отмена и
закрытие задач. Читают его разделы экрана «Обратная связь»: feedback_waiting («Ждут решения»), feedback_journal_applied
(«Уже применено») и feedback_rule_library («История правил»). Решает, отменяет и закрывает только администратор
(проверка прав в API)."""

from __future__ import annotations

from typing import Any

from oiltech_digest import feedback_changes, feedback_rules, feedback_settings, feedback_undo
from oiltech_digest.db import connection, feedback_store
from oiltech_digest.db.feedback_store import (DECISION, DONE, IMMEDIATE, PARTICIPANT_EDIT, PENDING, PROPOSAL,
                                              RULE_PROPOSAL, SAMPLE_TASK)
from oiltech_digest.feedback_journal_base import STATUS_RU, JournalNotFound, JournalRefused

# --- Явное действие администратора ---------------------------------------------------------------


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


# --- Решения администратора ----------------------------------------------------------------------


def decide(proposal_id: int, decision: str, *, author: str | None, user_id: int | None,
           reason: str | None = None) -> dict[str, Any]:
    """Решение администратора. Предложение правила: «Согласовать» или «Отклонить» (feedback_rules.decide; reason:
    причина при «эффект не виден»). Правка участника: «Принять» или «Отклонить» (participant_edits.decide). Прежние предложения
    по карточке больше не решаются."""
    found = feedback_store.get_action(proposal_id)
    kind = found["kind"] if found is not None else None
    if kind == RULE_PROPOSAL:
        return feedback_rules.decide(proposal_id, decision, author=author, user_id=user_id, reason=reason)
    if kind == PARTICIPANT_EDIT:
        from oiltech_digest import participant_edits

        return participant_edits.decide(proposal_id, decision, author=author, user_id=user_id)
    if kind == PROPOSAL:
        raise JournalRefused("прежние предложения по карточке больше не решаются: карточку меняет отметка администратора")
    raise JournalNotFound(f"предложения №{int(proposal_id)} нет")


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
    """Правки участников без решения дольше срока из настроек: «устарело», остаются в журнале и карточку не меняют.
    Предложение правила по сроку не устаревает: его заменяет следующий недельный список («перенесено»)."""
    return feedback_store.expire_pending(kinds=(PARTICIPANT_EDIT,),
                                         older_than_days=int(feedback_settings.current()["participant_edit_days"]))
