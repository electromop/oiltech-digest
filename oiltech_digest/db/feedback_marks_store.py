"""Хранилище ОС v2 по отметке администратора: что из отметки ждёт модели, какие задачи по отметкам
идут и сколько их было за сутки.

Отметка администратора пишет строку «сразу» журнала ОС (feedback_actions, вид immediate): что применено кодом
(details.changes), что не применено и почему (details.refused), что ждёт модели (details.pending: подгонка текста fit,
пересчёт баллов scores, агент ОС agent; у части число поставленных задач attempts). Задача модели берёт ждущие части
карточки при выдаче, её итог закрывает их у тех отметок, что в неё вошли (settle). Ключ pending снимается, когда ждать
больше нечего: по нему частичный индекс находит ждущие.

ВНИМАНИЕ про тесты: соединение: `connection.get_connection()` атрибутом модуля: изоляция тестов держится на подмене
этого атрибута.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Json

from oiltech_digest.db import connection
from oiltech_digest.db.feedback_store import IMMEDIATE

# Части отметки, которые ждут модели: подгонка текста «Сутью и переводом», пересчёт баллов по «Оценка завышена», агент
# ОС (атрибуты из рекомендаций).
FIT, SCORES, AGENT = "fit", "scores", "agent"
PARTS = (FIT, SCORES, AGENT)
PART_LABELS = {FIT: "подгонка текста «Сутью и переводом»", SCORES: "пересчёт баллов «Карточкой»",
               AGENT: "перенос атрибутов агентом ОС"}
# Метка задачи по отметке в её payload: по ней видно, что задача идёт, и считается предохранитель.
TRIGGER = "feedback"
_UNFINISHED = ("queued", "running", "finalizing")


def pending_actions(signal_id: int, part: str, *, conn=None) -> list[dict[str, Any]]:
    """Строки «сразу» отметок карточки, где часть ждёт модели, по порядку отметок."""
    sql = (f"SELECT * FROM feedback_actions WHERE signal_id = %s AND kind = '{IMMEDIATE}' AND details ? 'pending'"
           " AND details->'pending' @> %s::jsonb ORDER BY id")
    params = (int(signal_id), Json([{"part": part}]))
    if conn is not None:
        return conn.cursor(row_factory=dict_row).execute(sql, params).fetchall()
    with connection.get_connection() as own:
        return own.cursor(row_factory=dict_row).execute(sql, params).fetchall()


def signals_with_pending() -> list[int]:
    """Карточки, у отметок которых что-то ждёт модели."""
    with connection.get_connection() as conn:
        rows = conn.execute(f"SELECT DISTINCT signal_id FROM feedback_actions WHERE kind = '{IMMEDIATE}'"
                            " AND details ? 'pending' AND signal_id IS NOT NULL ORDER BY 1").fetchall()
    return [int(row[0]) for row in rows]


def part_of(action: dict[str, Any], part: str) -> dict[str, Any] | None:
    """Ждущая часть строки «сразу»: что ей нужно знать (поля текста, прежние баллы, попытки)."""
    return next((one for one in (action.get("details") or {}).get("pending") or [] if one.get("part") == part), None)


def settle(action_id: int, part: str, *, changes: Sequence[dict[str, Any]] = (),
           refused: Sequence[dict[str, Any]] = (), conn) -> bool:
    """Закрыть ждущую часть отметки: что применено, что нет и почему. Под замком строки: две задачи одной отметки
    (подгонка и агент ОС) закрывают свои части одновременно. False: часть уже закрыта (повтор итога задачи)."""
    row = conn.cursor(row_factory=dict_row).execute(
        "SELECT details FROM feedback_actions WHERE id = %s FOR UPDATE", (int(action_id),)).fetchone()
    if row is None:
        return False
    details = dict(row["details"] or {})
    pending = [one for one in details.get("pending") or [] if one.get("part") != part]
    if len(pending) == len(details.get("pending") or []):
        return False
    details["changes"] = [*(details.get("changes") or []), *changes]
    details["refused"] = [*(details.get("refused") or []), *refused]
    if pending:
        details["pending"] = pending
    else:
        details.pop("pending", None)
    conn.execute("UPDATE feedback_actions SET details = %s, updated_at = now() WHERE id = %s",
                 (Json(details), int(action_id)))
    return True


def count_attempt(action_ids: Sequence[int], part: str, *, conn, reset: bool = False) -> None:
    """Поставлена задача модели за этой частью: попытка +1 (после двух отказ «задача не выполнена»); reset: попытки с
    нуля (задачи падали из-за старой сборки NL, модель их не видела)."""
    for action_id in sorted({int(one) for one in action_ids}):
        row = conn.cursor(row_factory=dict_row).execute(
            "SELECT details FROM feedback_actions WHERE id = %s FOR UPDATE", (action_id,)).fetchone()
        if row is None:
            continue
        details = dict(row["details"] or {})
        details["pending"] = [{**one, "attempts": 0 if reset else int(one.get("attempts") or 0) + 1}
                              if one.get("part") == part else one for one in details.get("pending") or []]
        conn.execute("UPDATE feedback_actions SET details = %s, updated_at = now() WHERE id = %s",
                     (Json(details), action_id))


def unfinished_job(kind: str, signal_id: int, *, mode: str | None = None) -> bool:
    """По карточке уже идёт задача по отметке этого вида (в очереди, у воркера или пишется)."""
    with connection.get_connection() as conn:
        row = conn.execute(
            "SELECT 1 FROM background_jobs WHERE kind = %s AND status = ANY(%s) AND payload_json->>'trigger' = %s"
            " AND payload_json->'signal_ids' @> %s::jsonb AND COALESCE(payload_json->>'mode', '') = %s LIMIT 1",
            (kind, list(_UNFINISHED), TRIGGER, Json([int(signal_id)]), mode or "")).fetchone()
    return row is not None


def last_job_error(kind: str, signal_id: int, *, mode: str | None = None) -> str | None:
    """Причина последней упавшей задачи по отметке этого вида у карточки (сбой модели, старая сборка NL)."""
    with connection.get_connection() as conn:
        row = conn.execute(
            "SELECT error_message FROM background_jobs WHERE kind = %s AND status = 'failed'"
            " AND payload_json->>'trigger' = %s AND payload_json->'signal_ids' @> %s::jsonb"
            " AND COALESCE(payload_json->>'mode', '') = %s ORDER BY id DESC LIMIT 1",
            (kind, TRIGGER, Json([int(signal_id)]), mode or "")).fetchone()
    return str(row[0])[:300] if row and row[0] else None


def calls_last_day() -> int:
    """Задач по отметкам за последние сутки (у каждой один вызов агента на карточку): счёт предохранителя."""
    with connection.get_connection() as conn:
        row = conn.execute("SELECT count(*) FROM background_jobs WHERE payload_json->>'trigger' = %s"
                           " AND created_at > now() - interval '24 hours'", (TRIGGER,)).fetchone()
    return int(row[0] or 0)


def mark_rows(event_ids: Sequence[int]) -> dict[int, dict[str, Any]]:
    """Отметки по номерам с ролью автора: тексты для подгонки и агента ОС (без имени автора в модель)."""
    ids = sorted({int(one) for one in event_ids})
    if not ids:
        return {}
    with connection.get_connection() as conn:
        rows = conn.cursor(row_factory=dict_row).execute(
            "SELECT sfe.*, u.role, COALESCE(u.email, sfe.author) AS author_name FROM signal_feedback_events sfe"
            " LEFT JOIN users u ON u.id = sfe.user_id WHERE sfe.id = ANY(%s)", (ids,)).fetchall()
    return {int(row["id"]): row for row in rows}
