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


def last_pass(silent_minutes: int) -> dict[str, Any] | None:
    """Последний проход; `running`: он ещё идёт, а не оборван."""
    return _row("SELECT *, finished_at IS NULL AND touched_at > now() - make_interval(mins => %s) AS running "
                "FROM mac_collector_passes ORDER BY started_at DESC, id DESC LIMIT 1", (silent_minutes,))


def count_misses(pass_id: int, *, missed: bool) -> int:
    """Сколько раз подряд сайт отказал или промолчал; ответ сайта обнуляет счёт."""
    row = None
    with connection.get_connection() as conn:
        row = conn.execute("UPDATE mac_collector_passes SET misses = CASE WHEN %s THEN misses + 1 ELSE 0 END WHERE id = %s "
                           "RETURNING misses", (missed, pass_id)).fetchone()
        conn.commit()
    return int(row[0]) if row else 0


# --- ленты прохода ------------------------------------------------------------------------------


def record_feed(pass_id: int, source_id: int, *, listing: str, status: int | None = None, candidates: int = 0,
                known: int = 0, skipped: int = 0, pending: dict[str, Any] | None = None) -> None:
    """Чем кончилась лента. Повторный ответ по той же ленте ничего не меняет."""
    with connection.get_connection() as conn:
        conn.execute(
            "INSERT INTO mac_collector_feeds (pass_id, source_id, listing, status, candidates, known, skipped, pending) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (pass_id, source_id) DO NOTHING",
            (pass_id, source_id, listing, status, candidates, known, skipped, Jsonb(pending or {})))
        conn.commit()


def close_site(pass_id: int, source_id: int, rest: list[int], *, listing: str, status: int | None) -> None:
    """Сайт отказал: отказ у ленты, на которой он остановил проход, и у его лент, которые в проходе ещё не открывались."""
    sql = "INSERT INTO mac_collector_feeds (pass_id, source_id, listing, status) VALUES (%s, %s, %s, %s) "
    with connection.get_connection() as conn:
        conn.execute(sql + "ON CONFLICT (pass_id, source_id) DO UPDATE SET listing = EXCLUDED.listing, "
                     "status = EXCLUDED.status, checked_at = now()", (pass_id, source_id, listing, status))
        for other in rest:
            conn.execute(sql + "ON CONFLICT (pass_id, source_id) DO NOTHING", (pass_id, other, listing, status))
        conn.commit()


def feed(pass_id: int, source_id: int) -> dict[str, Any] | None:
    return _row("SELECT * FROM mac_collector_feeds WHERE pass_id = %s AND source_id = %s", (pass_id, source_id))


def last_pending(source_id: int) -> dict[str, Any]:
    """Статьи, которые не дошли в прошлый раз, с числом неудачных попыток."""
    row = _row("SELECT pending FROM mac_collector_feeds WHERE source_id = %s ORDER BY checked_at DESC LIMIT 1", (source_id,))
    return row["pending"] if row else {}


def take_pending(pass_id: int, source_id: int, url: str) -> dict[str, Any] | None:
    """Взять статью, которую ядро просило; None: не просило или она уже взята. Одним действием: два одинаковых запроса не
    разберут страницу дважды. Попытка засчитывается сразу: упал разбор, и в следующий раз статья встанет последней."""
    with connection.get_connection() as conn:
        row = conn.cursor(row_factory=dict_row).execute(
            """
            WITH wanted AS (
                SELECT pass_id, source_id, pending -> %(url)s::text AS item FROM mac_collector_feeds
                WHERE pass_id = %(pass)s AND source_id = %(source)s AND pending -> %(url)s::text @> '{"asked": true}'
                FOR UPDATE
            )
            UPDATE mac_collector_feeds f SET checked_at = now(), pending = f.pending || jsonb_build_object(%(url)s::text,
                w.item || jsonb_build_object('asked', false, 'tries', (w.item ->> 'tries')::int + 1))
            FROM wanted w WHERE f.pass_id = w.pass_id AND f.source_id = w.source_id RETURNING w.item
            """, {"url": url, "pass": pass_id, "source": source_id}).fetchone()
        conn.commit()
        return row["item"] if row else None


def settle_article(pass_id: int, source_id: int, url: str, column: str) -> None:
    """Посчитать исход статьи. Не открывшаяся остаётся в ожидании с числом попыток, остальные из него уходят."""
    if column not in ("added", "known", "skipped", "failed"):
        raise ValueError(f"нет счётчика {column!r}")
    with connection.get_connection() as conn:
        conn.execute(f"UPDATE mac_collector_feeds SET {column} = {column} + 1, "
                     "pending = CASE WHEN %s THEN pending ELSE pending - %s::text END WHERE pass_id = %s AND source_id = %s",
                     (column == "failed", url, pass_id, source_id))
        conn.commit()


def feeds_of_pass(pass_id: int) -> list[dict[str, Any]]:
    return _rows("SELECT * FROM mac_collector_feeds WHERE pass_id = %s ORDER BY source_id", (pass_id,))


def latest_feeds(conn=None) -> dict[int, dict[str, Any]]:
    """Последняя лента каждого источника: по ней судят расписание, сторож источников и экран. `unfinished`: лента
    открылась, но проход оборвался и часть её новых статей не принесена."""
    sql = ("SELECT DISTINCT ON (source_id) source_id, pass_id, checked_at, listing, status, candidates, known, added, "
           "skipped, failed, listing = 'ok' AND jsonb_path_exists(pending, '$.*.asked ? (@ == true)') AS unfinished "
           "FROM mac_collector_feeds ORDER BY source_id, checked_at DESC")
    rows = _rows(sql) if conn is None else conn.cursor(row_factory=dict_row).execute(sql).fetchall()
    return {int(row["source_id"]): row for row in rows}


def last_opened() -> datetime | None:
    """Когда программа в последний раз открыла хоть одну ленту."""
    return (_row("SELECT max(checked_at) AS at FROM mac_collector_feeds WHERE listing = 'ok'") or {}).get("at")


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
