"""Отмена из журнала ОС (#189; ОС v2): прежнее состояние карточки по записи изменения, целиком или по одному
изменению.

Отменяемые изменения лежат в строке «сразу» (действие по отметке администратора, «Вернуть») или в применении
согласованного улучшения. Отмена одного изменения помечает его отменённым (undone_at); когда отменены все, строка
целиком «отменено». Изменения сначала захватываются под замком строки (два запроса не отменят одно дважды), затем
отменяются; что отменить не вышло, освобождается. Итог называет последствие: «Карточки разделены, «Дедуп» запомнил, что
это разные события».
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from psycopg.types.json import Json

from oiltech_digest import feedback_changes
from oiltech_digest.db import connection, feedback_store
from oiltech_digest.db.feedback_store import (APPLIED, APPLIED_STATUS, APPROVED, DISMISSED, DONE, IMMEDIATE,
                                              PARTICIPANT_EDIT, PENDING, PROPOSAL, UNDO, UNDONE)
from oiltech_digest.feedback_journal_base import STATUS_RU, JournalNotFound, JournalRefused

CONSEQUENCES = {
    "duplicate_of": "Карточки разделены, «Дедуп» запомнил, что это разные события",
    "signal_category": "Категория и баллы как были",
    "removed": "Карточка снова в витрине",
    "correction": "На карточке снова прежний текст: текст модели или прежняя правка",
    "scores": "Баллы как были",
    "returned": "Карточка снова в «Отклонённых»",
}


def undo(action_id: int, *, change: int | None = None, author: str | None, user_id: int | None) -> dict[str, Any]:
    """Отменить изменения строки журнала: одно (change: его номер в строке) или все ещё действующие. Итог: статус,
    сколько отменено, что не вышло, последствие словами."""
    action, target, claimed = _claim(action_id, change)
    changes = (target["details"] or {}).get("changes") or []
    undone, failed = [], None
    for index in reversed(claimed):
        try:
            feedback_changes.undo_change(action["signal_id"], changes[index], author=author, action_id=action["id"])
        except feedback_changes.ChangeRefused as exc:
            failed = str(exc)
            break
        except Exception:
            # Сбой посередине: что не снято с карточки, в журнале снова действует, отменить можно ещё раз.
            _settle(action, target, claimed, undone, author=author, user_id=user_id, failed="сбой")
            raise
        undone.append(index)
    status = _settle(action, target, claimed, undone, author=author, user_id=user_id, failed=failed)
    if not undone:
        raise JournalRefused(failed or "отменять нечего")
    return {"status": status, "undone": len(undone), "failed": failed,
            "consequence": "; ".join(dict.fromkeys(consequence(changes[index]) for index in reversed(undone)))}


def redo(action_id: int, change: int, *, author: str | None, user_id: int | None) -> dict[str, Any]:
    """Применить снова изменение, отменённое по ошибке: на карточку ложится то же значение, если её с тех пор не
    меняли."""
    with connection.get_connection() as conn:
        action = feedback_store.get_action(action_id, for_update=True, conn=conn)
        if action is None:
            raise JournalNotFound(f"действия №{int(action_id)} нет")
        target = action if action["kind"] == IMMEDIATE else _application(action) if action["kind"] == PROPOSAL else None
        changes = ((target or {}).get("details") or {}).get("changes") or []
        if change not in range(len(changes)) or not changes[change].get("undone_at"):
            raise JournalRefused("отменённого изменения с таким номером в строке нет")
        problem = _withdrawn_edit(action)
        if problem:
            raise JournalRefused(problem)
        target = feedback_store.get_action(target["id"], for_update=True, conn=conn)
        marks = feedback_store.marks_by_id(action["event_ids"] or [])
        reason = next((mark["reason"] for mark in marks.values()), None)
        try:
            feedback_changes.redo_change(action["signal_id"], changes[change], reason=reason, author=author)
        except feedback_changes.ChangeRefused as exc:
            raise JournalRefused(str(exc)) from exc
        _mark(target, [change], conn=conn, undone=False)
        if target["status"] == UNDONE:
            feedback_store.set_status(target["id"], DONE if target["kind"] == IMMEDIATE else APPLIED_STATUS, conn=conn)
        if target["id"] != action["id"] and action["status"] == UNDONE:
            feedback_store.set_status(action["id"], APPLIED_STATUS, conn=conn)
        feedback_store.create_action(UNDO, DONE, signal_id=action["signal_id"], parent_id=action["id"],
                                     details={"redone": [changes[change]]}, author=author, user_id=user_id, conn=conn)
        conn.commit()
    return {"status": DONE}


def _withdrawn_edit(action: dict[str, Any]) -> str | None:
    """Строка принятой правки участника, а решение по ней взяли назад: применяет её только новое решение."""
    parent = feedback_store.get_action(action["parent_id"]) if action["parent_id"] else None
    if parent is None or parent["kind"] != PARTICIPANT_EDIT or parent["status"] == APPROVED:
        return None
    if parent["status"] == PENDING:
        return "правка участника снова ждёт решения: примите её в «Ждут решения»"
    return f"правку участника {'отклонили' if parent['status'] == DISMISSED else 'не приняли'}: оставьте новую отметку"


def _application(proposal: dict[str, Any]) -> dict[str, Any] | None:
    """Применение прежнего предложения по карточке: в нём лежат его изменения."""
    steps = feedback_store.children([proposal["id"]])[proposal["id"]]
    return next((step for step in steps if step["kind"] == APPLIED), None)


def consequence(change: dict[str, Any]) -> str:
    field = str(change.get("field") or "")
    if field in CONSEQUENCES:
        return CONSEQUENCES[field]
    spec = feedback_changes.FIELDS.get(field)
    return f"{spec.label}: как было" if spec else "Как было"


def _claim(action_id: int, change: int | None) -> tuple[dict[str, Any], dict[str, Any], list[int]]:
    """Под замком строки: что отменять (номера изменений), всё ли можно отменить сейчас; захваченные помечены
    отменёнными, чтобы второй запрос их не взял."""
    with connection.get_connection() as conn:
        action = feedback_store.get_action(action_id, for_update=True, conn=conn)
        if action is None:
            raise JournalNotFound(f"действия №{int(action_id)} нет")
        if action["kind"] == IMMEDIATE and action["status"] == DONE:
            target = action
        elif action["kind"] == PROPOSAL and action["status"] == APPLIED_STATUS:
            target = next((step for step in feedback_store.children([action["id"]])[action["id"]]
                           if step["kind"] == APPLIED and step["status"] == APPLIED_STATUS), None)
            if target is None:
                raise JournalRefused("у предложения нет применения, отменять нечего")
            target = feedback_store.get_action(target["id"], for_update=True, conn=conn)
        else:
            raise JournalRefused(f"отменить можно только сделанное или применённое: сейчас "
                                 f"{STATUS_RU.get(action['status'])}")
        changes = (target["details"] or {}).get("changes") or []
        live = [index for index, one in enumerate(changes) if not one.get("undone_at")]
        if change is not None:
            if change not in range(len(changes)):
                raise JournalRefused(f"изменения №{int(change)} в строке нет")
            if change not in live:
                raise JournalRefused("это изменение уже отменено")
            live = [change]
        if not live:
            raise JournalRefused("отменять нечего")
        problems = [problem for index in live
                    if (problem := feedback_changes.undo_problem(action["signal_id"], changes[index]))]
        if problems:
            raise JournalRefused("; ".join(problems))
        _mark(target, live, conn=conn)
        conn.commit()
    return action, target, live


def _mark(target: dict[str, Any], indexes: list[int], *, conn, undone: bool = True) -> None:
    details = dict(target["details"] or {})
    stamp = datetime.now(timezone.utc).isoformat()
    changes = [dict(one) for one in details.get("changes") or []]
    for index in indexes:
        if undone:
            changes[index]["undone_at"] = stamp
        else:
            changes[index].pop("undone_at", None)
    details["changes"] = changes
    target["details"] = details
    conn.execute("UPDATE feedback_actions SET details = %s, updated_at = now() WHERE id = %s",
                 (Json(details), int(target["id"])))


def _settle(action: dict[str, Any], target: dict[str, Any], claimed: list[int], undone: list[int], *,
            author: str | None, user_id: int | None, failed: str | None) -> str:
    """Что отменить не вышло, снова действует; все изменения строки отменены: строка (и предложение) «отменено»; шаг
    отмены в путь строки."""
    with connection.get_connection() as conn:
        locked = feedback_store.get_action(target["id"], for_update=True, conn=conn)
        _mark(locked, [index for index in claimed if index not in undone], conn=conn, undone=False)
        changes = (locked["details"] or {}).get("changes") or []
        everything = bool(changes) and all(one.get("undone_at") for one in changes)
        status = UNDONE if everything else action["status"]
        if everything:
            _cancel_pending(locked, conn=conn)
            feedback_store.set_status(locked["id"], UNDONE, conn=conn)
            if locked["id"] != action["id"]:
                feedback_store.set_status(action["id"], UNDONE, conn=conn)
        if undone:
            feedback_store.create_action(UNDO, DONE, signal_id=action["signal_id"], parent_id=action["id"],
                                         details={"undone": [changes[index] for index in undone], "failed": failed},
                                         author=author, user_id=user_id, conn=conn)
        conn.commit()
    return status


def _cancel_pending(action: dict[str, Any], *, conn) -> None:
    """Строку отменили целиком, пока модель ещё работала по её отметке: ждущие части закрыты вместе со строкой, и
    поздний итог модели на карточку не ляжет (итог берёт только ждущие части)."""
    from oiltech_digest import feedback_marks
    from oiltech_digest.db import feedback_marks_store

    reason = "отменено вместе со строкой: поздний итог модели на карточку не ляжет"
    for part in [one.get("part") for one in (action["details"] or {}).get("pending") or []]:
        feedback_marks_store.settle(action["id"], part, conn=conn, refused=[feedback_marks.refused_entry(part, reason)])


def after_restore(signal_id: int, *, author: str | None, user_id: int | None) -> None:
    """«Вернуть» в «Убрано людьми» мимо журнала: уборка, которую вернули, в журнале отменена (остальные изменения той
    же строки действуют)."""
    action = feedback_store.latest_with_change(signal_id, "removed")
    if action is None:
        return
    # Уборка согласованным улучшением: отменено и само улучшение, путь ведёт его строка.
    owner = action["parent_id"] if action["kind"] == APPLIED else action["id"]
    with connection.get_connection() as conn:
        locked = feedback_store.get_action(action["id"], for_update=True, conn=conn)
        changes = (locked["details"] or {}).get("changes") or []
        removal = [index for index, one in enumerate(changes) if one.get("field") == "removed"
                   and not one.get("undone_at")]
        if not removal:
            conn.rollback()
            return
        _mark(locked, removal, conn=conn)
        if all(one.get("undone_at") for one in (locked["details"] or {}).get("changes") or []):
            feedback_store.set_status(locked["id"], UNDONE, conn=conn)
            if owner != locked["id"]:
                feedback_store.set_status(owner, UNDONE, conn=conn)
        feedback_store.create_action(UNDO, DONE, signal_id=signal_id, parent_id=owner, details={"via": "restore"},
                                     author=author, user_id=user_id, conn=conn)
        conn.commit()
