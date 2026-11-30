"""Хранилище разметок сигнала (ОС v2, недельный список правил агентов): строка на карточку.

Каждая отметка карточки ставит разметку в очередь (want: wanted_event_id, последняя отметка, по которой разметка нужна).
Задача агента ОС берёт карточку, пока разметка ждёт (wanted_event_id новее done_event_id) и попыток за эту отметку
меньше двух; итог задачи пишет разметку целиком (ошибки агентов, что код отбросил, отметки и отклики во входе) и
done_event_id: по какую отметку она сделана. Итог, который пришёл позже более нового, не затирает его. Недельное
сведение берёт разметки по времени записи (marked_at).

ВНИМАНИЕ про тесты: соединение: `connection.get_connection()` атрибутом модуля: изоляция тестов держится на подмене
этого атрибута.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Json

from oiltech_digest.db import connection

# Задач разметки за одну отметку: вторая на случай сбоя, дальше разметка ждёт следующей отметки карточки.
MAX_ATTEMPTS = 2
_DUE_SQL = f"(m.done_event_id IS NULL OR m.wanted_event_id > m.done_event_id) AND m.attempts < {MAX_ATTEMPTS}"


def want(signal_id: int, event_id: int, *, conn=None) -> None:
    """Отметка карточки: разметка нужна по неё; новая отметка обнуляет попытки."""
    sql = ("INSERT INTO signal_markups (signal_id, wanted_event_id) VALUES (%s, %s)"
           " ON CONFLICT (signal_id) DO UPDATE SET"
           " attempts = CASE WHEN EXCLUDED.wanted_event_id > signal_markups.wanted_event_id THEN 0"
           " ELSE signal_markups.attempts END,"
           " wanted_event_id = GREATEST(signal_markups.wanted_event_id, EXCLUDED.wanted_event_id), updated_at = now()")
    params = (int(signal_id), int(event_id))
    if conn is not None:
        conn.execute(sql, params)
        return
    with connection.get_connection() as own:
        own.execute(sql, params)
        own.commit()


def due(signal_id: int) -> bool:
    """Разметка карточки ждёт задачи: есть отметка новее разметки, и попытки за неё не кончились."""
    with connection.get_connection() as conn:
        return conn.execute(f"SELECT 1 FROM signal_markups m WHERE m.signal_id = %s AND {_DUE_SQL}",
                            (int(signal_id),)).fetchone() is not None


def due_signals() -> list[int]:
    with connection.get_connection() as conn:
        rows = conn.execute(f"SELECT m.signal_id FROM signal_markups m WHERE {_DUE_SQL} ORDER BY 1").fetchall()
    return [int(row[0]) for row in rows]


def waiting(signal_id: int) -> int | None:
    """Отметка, по которую разметка ждёт (попытки не в счёт: задача уже идёт); None: разметка свежая."""
    with connection.get_connection() as conn:
        row = conn.execute("SELECT wanted_event_id FROM signal_markups m WHERE m.signal_id = %s"
                           " AND (m.done_event_id IS NULL OR m.wanted_event_id > m.done_event_id)",
                           (int(signal_id),)).fetchone()
    return int(row[0]) if row else None


def count_attempt(signal_id: int, *, conn, reset: bool = False) -> None:
    """Поставлена задача разметки: попытка +1; reset: с нуля (задачу отклонила старая сборка NL)."""
    conn.execute("UPDATE signal_markups SET attempts = CASE WHEN %s THEN 0 ELSE attempts + 1 END, updated_at = now()"
                 " WHERE signal_id = %s", (bool(reset), int(signal_id)))


def write(signal_id: int, *, upto: int, errors: Sequence[dict[str, Any]], refused: Sequence[str],
          event_ids: Sequence[int], reaction_ids: Sequence[int], model: str | None, prompt_version: str | None,
          job_id: int | None) -> bool:
    """Записать разметку, сделанную по отметку upto; False: уже есть разметка по более новую (поздний итог)."""
    with connection.get_connection() as conn:
        row = conn.execute(
            "UPDATE signal_markups SET errors = %s, refused = %s, event_ids = %s, reaction_ids = %s, model = %s,"
            " prompt_version = %s, job_id = %s, done_event_id = %s, marked_at = now(), updated_at = now()"
            " WHERE signal_id = %s AND COALESCE(done_event_id, 0) <= %s RETURNING signal_id",
            (Json(list(errors)), Json(list(refused)), sorted({int(one) for one in event_ids}),
             sorted({int(one) for one in reaction_ids}), model, prompt_version, job_id, int(upto), int(signal_id),
             int(upto))).fetchone()
        conn.commit()
    return row is not None


def get(signal_id: int) -> dict[str, Any] | None:
    with connection.get_connection() as conn:
        return conn.cursor(row_factory=dict_row).execute("SELECT * FROM signal_markups WHERE signal_id = %s",
                                                         (int(signal_id),)).fetchone()


def marked_between(since: datetime, until: datetime) -> list[dict[str, Any]]:
    """Разметки, записанные в окне (since, until], с полями карточки: вход недельного сведения."""
    with connection.get_connection() as conn:
        return conn.cursor(row_factory=dict_row).execute(
            "SELECT m.*, COALESCE(s.title_ru, s.title) AS card_title, s.signal_category, s.theme"
            " FROM signal_markups m JOIN signals s ON s.id = m.signal_id"
            " WHERE m.marked_at > %s AND m.marked_at <= %s ORDER BY m.marked_at, m.signal_id",
            (since, until)).fetchall()


def count_marked_after(moment: datetime | None) -> int:
    """Разметок с ошибками агентов (не только этой карточки), записанных после moment: к следующему срезу."""
    with connection.get_connection() as conn:
        row = conn.execute(
            "SELECT count(*) FROM signal_markups WHERE marked_at IS NOT NULL AND (%s::timestamptz IS NULL"
            " OR marked_at > %s) AND EXISTS (SELECT 1 FROM jsonb_array_elements(errors) e"
            " WHERE NOT COALESCE((e->>'only_this_card')::boolean, FALSE))", (moment, moment)).fetchone()
    return int(row[0] or 0)
