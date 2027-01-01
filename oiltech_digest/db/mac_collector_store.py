"""Сбор с Mac в базе: ключ программы, её проходы и ленты каждого прохода (mac_collector.py)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from oiltech_digest import feed_window, network_policy
from oiltech_digest.db import connection

# Проходы старше: в них только история, её хранить незачем.
KEEP_PASSES_DAYS = 90
_MAC_SOURCE_SQL = (f"enabled = TRUE AND archived_at IS NULL AND parse_strategy = 'request' "
                   f"AND lower(coalesce(network_region, 'auto')) = '{network_policy.MAC_REGION}'")


def _rows(sql: str, params: tuple = ()) -> list[dict[str, Any]]:
    with connection.get_connection() as conn:
        return conn.cursor(row_factory=dict_row).execute(sql, params).fetchall()


def _row(sql: str, params: tuple = ()) -> dict[str, Any] | None:
    found = _rows(sql, params)
    return found[0] if found else None


# --- ключ ---------------------------------------------------------------------------------------


def live_key() -> dict[str, Any] | None:
    return _row("SELECT * FROM mac_collector_keys WHERE revoked_at IS NULL")


def key_by_hash(key_hash: str) -> dict[str, Any] | None:
    return _row("SELECT * FROM mac_collector_keys WHERE key_hash = %s AND revoked_at IS NULL", (key_hash,))


def _revoke(conn) -> bool:
    """Отозвать действующий ключ. Его проход закончить больше некому, поэтому он закрывается здесь же: программа с новым
    ключом не ждёт, пока прежний проход признают оборванным."""
    revoked = conn.execute("UPDATE mac_collector_keys SET revoked_at = now() WHERE revoked_at IS NULL").rowcount > 0
    _close_passes(conn)
    return revoked


def _close_passes(conn) -> None:
    conn.execute("UPDATE mac_collector_passes SET finished_at = touched_at WHERE finished_at IS NULL")


def issue_key(key_hash: str, user_id: int | None) -> dict[str, Any]:
    """Новый ключ вместо прежнего одной транзакцией: действует всегда один."""
    with connection.get_connection() as conn:
        _revoke(conn)
        row = conn.cursor(row_factory=dict_row).execute(
            "INSERT INTO mac_collector_keys (key_hash, issued_by) VALUES (%s, %s) RETURNING *",
            (key_hash, user_id)).fetchone()
        conn.commit()
        return row


def revoke_key() -> bool:
    with connection.get_connection() as conn:
        revoked = _revoke(conn)
        conn.commit()
        return revoked


def set_paused(paused: bool) -> bool:
    with connection.get_connection() as conn:
        cur = conn.execute("UPDATE mac_collector_keys SET paused_at = CASE WHEN %s THEN COALESCE(paused_at, now()) END "
                           "WHERE revoked_at IS NULL", (paused,))
        conn.commit()
        return cur.rowcount > 0


def touch_key(key_id: int, app_version: str | None) -> None:
    with connection.get_connection() as conn:
        conn.execute("UPDATE mac_collector_keys SET last_seen_at = now(), app_version = COALESCE(%s, app_version) "
                     "WHERE id = %s", (app_version, key_id))
        conn.commit()


# --- источники ----------------------------------------------------------------------------------


def sources() -> list[dict[str, Any]]:
    """Источники, чьи страницы приносит Mac: включены, не в архиве, собираются разбором страницы."""
    return _rows(f"SELECT * FROM sources WHERE {_MAC_SOURCE_SQL} ORDER BY id")


def source(source_id: int) -> dict[str, Any] | None:
    return _row(f"SELECT * FROM sources WHERE id = %s AND {_MAC_SOURCE_SQL}", (source_id,))


# --- проходы ------------------------------------------------------------------------------------


def start_pass(key_id: int, *, manual: bool, silent_minutes: int) -> int | None:
    """Завести проход; None: другой ещё идёт. Строка ключа под замком: кнопка и автозапуск в одну секунду не заведут два
    прохода. Проход, который замолчал (ноутбук закрыли), закрывается здесь же."""
    with connection.get_connection() as conn:
        conn.execute("SELECT 1 FROM mac_collector_keys WHERE id = %s FOR UPDATE", (key_id,))
        busy = conn.execute("SELECT 1 FROM mac_collector_passes WHERE finished_at IS NULL "
                            "AND touched_at > now() - make_interval(mins => %s) LIMIT 1", (silent_minutes,)).fetchone()
        if busy is not None:
            return None
        _close_passes(conn)
        conn.execute("DELETE FROM mac_collector_passes WHERE started_at < now() - make_interval(days => %s)",
                     (KEEP_PASSES_DAYS,))
        row = conn.execute("INSERT INTO mac_collector_passes (key_id, manual) VALUES (%s, %s) RETURNING id",
                           (key_id, manual)).fetchone()
        conn.commit()
        return int(row[0])


def touch_pass(pass_id: int, key_id: int) -> bool:
    """Отметить, что проход жив; False: такого прохода у ключа нет или он уже закрыт."""
    with connection.get_connection() as conn:
        cur = conn.execute("UPDATE mac_collector_passes SET touched_at = now() "
                           "WHERE id = %s AND key_id = %s AND finished_at IS NULL", (pass_id, key_id))
        conn.commit()
        return cur.rowcount > 0


def finish_pass(pass_id: int, key_id: int) -> bool:
    with connection.get_connection() as conn:
        cur = conn.execute("UPDATE mac_collector_passes SET finished_at = now(), touched_at = now() "
                           "WHERE id = %s AND key_id = %s AND finished_at IS NULL", (pass_id, key_id))
        conn.commit()
        return cur.rowcount > 0


def last_pass() -> dict[str, Any] | None:
    return _row("SELECT * FROM mac_collector_passes ORDER BY started_at DESC, id DESC LIMIT 1")


# --- ленты прохода ------------------------------------------------------------------------------


def record_feed(pass_id: int, source_ids: list[int], *, listing: str, status: int | None = None, candidates: int = 0,
                known: int = 0, skipped: int = 0, pending: dict[str, Any] | None = None) -> None:
    """Чем кончилась лента. Несколько источников сразу: сайт отказал, и остальные его ленты в этот проход не
    открывались. Повторный ответ по той же ленте ничего не меняет."""
    with connection.get_connection() as conn:
        for source_id in source_ids:
            conn.execute(
                "INSERT INTO mac_collector_feeds (pass_id, source_id, listing, status, candidates, known, skipped, pending) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (pass_id, source_id) DO NOTHING",
                (pass_id, source_id, listing, status, candidates, known, skipped, Jsonb(pending or {})))
        conn.commit()


def feed(pass_id: int, source_id: int) -> dict[str, Any] | None:
    return _row("SELECT * FROM mac_collector_feeds WHERE pass_id = %s AND source_id = %s", (pass_id, source_id))


def take_pending(pass_id: int, source_id: int, url: str) -> dict[str, Any] | None:
    """Забрать статью из ожидаемых; None: ядро её не просило или она уже принята. Одним действием: два одинаковых
    запроса не разберут страницу дважды."""
    with connection.get_connection() as conn:
        row = conn.cursor(row_factory=dict_row).execute(
            """
            WITH wanted AS (
                SELECT pass_id, source_id, pending -> %s::text AS item FROM mac_collector_feeds
                WHERE pass_id = %s AND source_id = %s AND pending ? %s::text FOR UPDATE
            )
            UPDATE mac_collector_feeds f SET pending = f.pending - %s::text, checked_at = now()
            FROM wanted w WHERE f.pass_id = w.pass_id AND f.source_id = w.source_id RETURNING w.item
            """, (url, pass_id, source_id, url, url)).fetchone()
        conn.commit()
        return row["item"] if row else None


def count_article(pass_id: int, source_id: int, column: str) -> None:
    if column not in ("added", "known", "skipped", "failed"):
        raise ValueError(f"нет счётчика {column!r}")
    with connection.get_connection() as conn:
        conn.execute(f"UPDATE mac_collector_feeds SET {column} = {column} + 1 WHERE pass_id = %s AND source_id = %s",
                     (pass_id, source_id))
        conn.commit()


def feeds_of_pass(pass_id: int) -> list[dict[str, Any]]:
    return _rows("SELECT * FROM mac_collector_feeds WHERE pass_id = %s ORDER BY source_id", (pass_id,))


def latest_feeds(conn=None) -> dict[int, dict[str, Any]]:
    """Последняя лента каждого источника: по ней судят расписание, сторож источников и экран."""
    sql = ("SELECT DISTINCT ON (source_id) source_id, pass_id, checked_at, listing, status, candidates, known, added, "
           "skipped, failed FROM mac_collector_feeds ORDER BY source_id, checked_at DESC")
    rows = _rows(sql) if conn is None else conn.cursor(row_factory=dict_row).execute(sql).fetchall()
    return {int(row["source_id"]): row for row in rows}


def added_since(moment: datetime) -> int:
    row = _row("SELECT coalesce(sum(added), 0) AS n FROM mac_collector_feeds WHERE checked_at >= %s", (moment,))
    return int((row or {}).get("n") or 0)


def brought(limit: int) -> list[dict[str, Any]]:
    """Что программа принесла, новое сверху: статьи её источников, начиная с первого прохода. `state`: feed (статья в
    ленте), waiting (решения «Отбора» ещё нет), out (в ленту не попала)."""
    return _rows(f"""
        SELECT COALESCE(NULLIF(c.title_ru, ''), a.title) AS title, a.url, s.name AS source, a.published_at,
               a.collected_at,
               CASE WHEN {feed_window.visible_sql('a', 'c', 's')} THEN 'feed'
                    WHEN {feed_window.relevance_sql('a', 'c')} IS NULL THEN 'waiting' ELSE 'out' END AS state
        FROM articles a JOIN sources s ON s.id = a.source_id LEFT JOIN article_cards c ON c.article_id = a.id
        WHERE lower(coalesce(s.network_region, 'auto')) = '{network_policy.MAC_REGION}'
          AND a.collected_at >= (SELECT min(started_at) FROM mac_collector_passes)
        ORDER BY a.collected_at DESC, a.id DESC LIMIT %s""", (limit,))
