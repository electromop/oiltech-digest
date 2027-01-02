"""Таблицы колокольчика: строки людей (notifications) и память шага планировщика (notification_memory).

Память держит то, что переживает чистку строк: какие события уже заведены, последний виденный итог «Отбора» по материалу
и поломку источника, о которой сообщили. Запись памяти и строк идёт одной транзакцией вызывающего, поэтому повтор шага,
в том числе одновременный, ничего не двоит."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from oiltech_digest.db import connection
from oiltech_digest.notifications_base import Event

RETENTION_DAYS = 90
_EVENT = "event"


def clock(conn) -> datetime:
    """Который час у базы: моменты строк и отметок людей пишет она, её часы расходятся с часами приложения."""
    return conn.execute("SELECT now()").fetchone()[0]


def without_jit(conn) -> None:
    """Тяжёлым выборкам по сигналам JIT добавляет секунды компиляции."""
    conn.execute("SET LOCAL jit = off")


def admitted(conn, *, admins: bool = False) -> list[int]:
    """Допущенные учётки; admins: только администраторы."""
    rows = conn.execute("SELECT id FROM users WHERE admitted_at IS NOT NULL AND (role = 'admin' OR NOT %s) ORDER BY id",
                        (admins,)).fetchall()
    return [int(row[0]) for row in rows]


def remember(conn, kind: str, subject: str, state: str) -> bool:
    """Запомнить состояние предмета. True: такого шаг ещё не видел."""
    return conn.execute(
        """
        INSERT INTO notification_memory AS m (kind, subject, state) VALUES (%s, %s, %s)
        ON CONFLICT (kind, subject) DO UPDATE SET state = EXCLUDED.state, noted_at = now()
          WHERE m.state IS DISTINCT FROM EXCLUDED.state
        RETURNING 1
        """, (kind, subject, state)).fetchone() is not None


def announced(conn, key: str) -> bool:
    return conn.execute("SELECT 1 FROM notification_memory WHERE kind = %s AND subject = %s",
                        (_EVENT, key)).fetchone() is not None


def announce(conn, event: Event) -> int:
    """Завести строки события его получателям, один раз; сколько заведено."""
    if not remember(conn, _EVENT, event.key, event.kind):
        return 0
    return conn.execute(
        """
        INSERT INTO notifications (user_id, kind, subject, event_key, event_at, due_at, data)
        SELECT person, %s, %s, %s, %s, %s, %s FROM unnest(%s::bigint[]) AS person
        ON CONFLICT (user_id, event_key) DO NOTHING
        """, (event.kind, event.subject, event.key, event.at, event.due_at, Jsonb(event.data),
              sorted(set(event.users)))).rowcount


def latest(conn, user_id: int, limit: int) -> list[dict[str, Any]]:
    """Последняя строка каждого вида у человека, у материалов последняя по каждому, не больше limit. Убрал последнюю:
    прежняя не всплывает. Решения по материалам не вытесняют остальные виды: лишними считаются самые давние из них."""
    return conn.cursor(row_factory=dict_row).execute(
        """
        SELECT * FROM (
          SELECT DISTINCT ON (kind, subject) id, kind, subject, event_at, due_at, data, seen_at, removed_at
          FROM notifications WHERE user_id = %s
          ORDER BY kind, subject, event_at DESC, id DESC) last
        WHERE removed_at IS NULL
        ORDER BY subject = '' DESC, event_at DESC, id DESC LIMIT %s
        """, (int(user_id), int(limit))).fetchall()


def see(conn, user_id: int, ids: Sequence[int]) -> None:
    """Человек посмотрел эти строки. Чужие и несуществующие номера пропускаются, здесь и ниже."""
    conn.execute("UPDATE notifications SET seen_at = now() WHERE user_id = %s AND id = ANY(%s) AND seen_at IS NULL",
                 (int(user_id), list(ids)))


def remove(conn, user_id: int, ids: Sequence[int]) -> None:
    conn.execute("UPDATE notifications SET removed_at = now() WHERE user_id = %s AND id = ANY(%s) AND removed_at IS NULL",
                 (int(user_id), list(ids)))


def restore(conn, user_id: int, ids: Sequence[int]) -> None:
    conn.execute("UPDATE notifications SET removed_at = NULL WHERE user_id = %s AND id = ANY(%s)", (int(user_id), list(ids)))


def update_data(conn, kind: str, month: str, values: dict[str, Any]) -> None:
    """Обновить данные текста у строк вида об этом месяце."""
    conn.execute("UPDATE notifications SET data = data || %(new)s WHERE kind = %(kind)s AND data->>'month' = %(month)s"
                 " AND NOT data @> %(new)s", {"new": Jsonb(values), "kind": kind, "month": month})


def prune() -> int:
    """Чистка: строки о событиях старше RETENTION_DAYS, вместе с памятью о том, что эти события заведены: так поздно шаг
    их уже не догоняет."""
    with connection.get_connection() as conn:
        deleted = conn.execute("DELETE FROM notifications WHERE event_at < now() - make_interval(days => %s)",
                               (RETENTION_DAYS,)).rowcount
        conn.execute("DELETE FROM notification_memory WHERE kind = %s AND noted_at < now() - make_interval(days => %s)",
                     (_EVENT, RETENTION_DAYS))
        conn.commit()
    return int(deleted or 0)
