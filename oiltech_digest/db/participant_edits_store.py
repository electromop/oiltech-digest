"""Хранилище правок участников (ОС v2): строки журнала ОС вида participant_edit, решения по ним и выборка по
номерам.

Правка участника: строка feedback_actions (вид participant_edit, номер отметки участника в event_ids, автор и учётка
участника, агенты по полям), в details: items (что отметка поменяла бы: поле и что для него нужно), refused (значения,
которые правкой не стали, с причиной), applied_action_id (строка «сразу», которой правку применило «Принять»). Статус:
ждёт (pending), принято (approved), отклонено (dismissed), устарело (stale). Решение: строка вида decision под правкой;
строка «сразу» принятой правки тоже лежит под ней (parent_id).

ВНИМАНИЕ про тесты: соединение: `connection.get_connection()` атрибутом модуля: изоляция тестов держится на подмене
этого атрибута.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Json

from oiltech_digest.db import connection, feedback_store, profile_store
from oiltech_digest.db.feedback_journal_store import SHOWCASE_SQL, TITLE_SQL
from oiltech_digest.db.feedback_store import (APPLIED, DECISION, IMMEDIATE, PARTICIPANT_EDIT, PENDING, PROPOSAL,
                                              UNDO)

# Автор правки: администратору «Имя (почта)», остальным та же подпись, что под отметкой на карточке.
_AUTHOR_SQL = profile_store.admin_author_sql("u", "fa.author")
_SHOWN_AUTHOR_SQL = profile_store.author_sql("u", "fa.author")
_MARK_COLUMNS = ("sfe.verdict, sfe.reason, sfe.comment, sfe.corrected_title, sfe.corrected_thesis,"
                 " sfe.duplicate_of_signal_id, sfe.attributes_json, sfe.created_at AS mark_at")

_SELECT = f"""
    SELECT fa.*, {TITLE_SQL} AS signal_title, {SHOWCASE_SQL} AS showcase, u.role AS author_role,
           {_AUTHOR_SQL} AS author_name, {_SHOWN_AUTHOR_SQL} AS shown_author, sfe.id AS mark_id, {_MARK_COLUMNS}
    FROM feedback_actions fa
    LEFT JOIN signals s ON s.id = fa.signal_id
    LEFT JOIN signal_feedback_events sfe ON sfe.id = fa.event_ids[1]
    LEFT JOIN users u ON u.id = fa.user_id"""


def record_decision(edit_id: int, status: str, *, author: str | None,
                    user_id: int | None) -> dict[str, Any] | None:
    """Решение администратора: правка из «ждёт» в новый статус и строка решения под ней (decision_id), одной
    транзакцией. None: правки нет или она уже не ждёт (второе нажатие не решает дважды)."""
    with connection.get_connection() as conn:
        row = conn.cursor(row_factory=dict_row).execute(
            f"UPDATE feedback_actions SET status = %s, updated_at = now() WHERE id = %s AND kind = '{PARTICIPANT_EDIT}'"
            f" AND status = '{PENDING}' RETURNING *", (status, int(edit_id))).fetchone()
        if row is None:
            conn.rollback()
            return None
        decision_id = feedback_store.create_action(DECISION, status, signal_id=row["signal_id"], parent_id=row["id"],
                                                   author=author, user_id=user_id, conn=conn)
        conn.commit()
    return {**row, "decision_id": decision_id}


def reopen(edit_id: int, decision_id: int) -> None:
    """Применить принятую правку не вышло (сбой): правка снова ждёт, строка этого решения снята, прежние остаются."""
    with connection.get_connection() as conn:
        conn.execute(f"DELETE FROM feedback_actions WHERE id = %s AND parent_id = %s AND kind = '{DECISION}'",
                     (int(decision_id), int(edit_id)))
        conn.execute(f"UPDATE feedback_actions SET status = '{PENDING}', updated_at = now() WHERE id = %s",
                     (int(edit_id),))
        conn.commit()


def wait_again(edit_id: int, *, before: str, author: str | None, user_id: int | None) -> bool:
    """Решение взяли назад: правка из статуса before снова ждёт, шаг отмены ложится под неё. False: статус уже другой."""
    with connection.get_connection() as conn:
        row = conn.cursor(row_factory=dict_row).execute(
            f"UPDATE feedback_actions SET status = '{PENDING}', details = details - 'applied_action_id', updated_at = now()"
            f" WHERE id = %s AND kind = '{PARTICIPANT_EDIT}' AND status = %s RETURNING signal_id",
            (int(edit_id), before)).fetchone()
        if row is None:
            conn.rollback()
            return False
        feedback_store.create_action(UNDO, feedback_store.DONE, signal_id=row["signal_id"], parent_id=int(edit_id),
                                     author=author, user_id=user_id, conn=conn)
        conn.commit()
    return True


def attach_applied(edit_id: int, action_id: int) -> None:
    with connection.get_connection() as conn:
        conn.execute("UPDATE feedback_actions SET details = details || %s::jsonb, updated_at = now() WHERE id = %s",
                     (Json({"applied_action_id": int(action_id)}), int(edit_id)))
        conn.commit()


def by_ids(edit_ids: Sequence[int]) -> list[dict[str, Any]]:
    """Правки участников по номерам, с полями отметки и ролью автора."""
    ids = sorted({int(one) for one in edit_ids})
    if not ids:
        return []
    with connection.get_connection() as conn:
        return conn.cursor(row_factory=dict_row).execute(
            f"{_SELECT} WHERE fa.kind = '{PARTICIPANT_EDIT}' AND fa.id = ANY(%s) ORDER BY fa.id", (ids,)).fetchall()


def admin_actions_after(signal_ids: Sequence[int], since: datetime) -> list[dict[str, Any]]:
    """Что администратор делал с карточками после момента since: строки «сразу» (отметка, принятая правка,
    «Вернуть», правка с «Дайджеста»), применения согласованных улучшений и отмены из журнала. Для пометки «поле уже
    менял администратор»."""
    ids = sorted({int(one) for one in signal_ids})
    if not ids:
        return []
    with connection.get_connection() as conn:
        return conn.cursor(row_factory=dict_row).execute(
            f"SELECT id, signal_id, parent_id, kind, details, created_at FROM feedback_actions"
            f" WHERE signal_id = ANY(%s) AND kind IN ('{IMMEDIATE}', '{APPLIED}', '{UNDO}') AND created_at > %s"
            " ORDER BY id", (ids, since)).fetchall()


def marks_without_edit(since: datetime) -> list[dict[str, Any]]:
    """Отметки участников с карточкой с момента since, по которым правки ещё нет и которые не вошли ни в одно
    предложение разбора ОС (их правки уже предлагал недельный срез): кандидаты разовой правки прошлых отметок."""
    with connection.get_connection() as conn:
        return conn.cursor(row_factory=dict_row).execute(
            f"""
            SELECT sfe.id, sfe.signal_id, sfe.user_id, sfe.created_at, sfe.verdict, sfe.reason, sfe.comment,
                   sfe.corrected_title, sfe.corrected_thesis, sfe.duplicate_of_signal_id, sfe.attributes_json,
                   u.email AS author
            FROM signal_feedback_events sfe
            JOIN users u ON u.id = sfe.user_id AND u.role <> 'admin'
            WHERE sfe.event_type = 'comment_added' AND NOT sfe.applied AND sfe.signal_id IS NOT NULL
              AND sfe.created_at >= %s
              AND NOT EXISTS (SELECT 1 FROM feedback_actions fa WHERE fa.kind IN ('{PARTICIPANT_EDIT}', '{PROPOSAL}')
                              AND fa.event_ids @> ARRAY[sfe.id])
            ORDER BY sfe.created_at, sfe.id
            """, (since,)).fetchall()
