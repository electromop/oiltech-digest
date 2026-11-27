"""Таблица source_watch_checks и выборки сторожа вёрстки источников (source_watch.py).

Все функции принимают соединение: сторож читает базу до проверок сети и пишет итог одной транзакцией после них, чтобы
не держать транзакцию открытой на время запросов к сайтам.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

# История для порога молчания: год, по часам сбора (пачка статей одного прохода это один выход источника).
BASELINE_DAYS = 365


def watched_sources(conn, source_ids: list[int] | None = None) -> list[dict[str, Any]]:
    """Включённые источники не в архиве: их и проверяет сторож."""
    query = "SELECT * FROM sources WHERE enabled = TRUE AND archived_at IS NULL"
    params: list[Any] = []
    if source_ids:
        query += " AND id = ANY(%s)"
        params.append(list(source_ids))
    cur = conn.cursor(row_factory=dict_row)
    cur.execute(query + " ORDER BY id", params)
    return cur.fetchall()


def silence_baseline(conn) -> dict[int, dict[str, Any]]:
    """По источнику: когда собрана последняя статья, 90-й процентиль промежутка между часами сбора за год (в часах) и
    сколько таких промежутков. Порог молчания считает source_watch.threshold_days."""
    cur = conn.cursor(row_factory=dict_row)
    cur.execute(
        """
        WITH totals AS (
          SELECT source_id, max(collected_at) AS last_collected_at FROM articles GROUP BY source_id
        ), hours AS (
          SELECT source_id, date_trunc('hour', collected_at) AS hour
          FROM articles WHERE collected_at >= now() - make_interval(days => %s)
          GROUP BY 1, 2
        ), gaps AS (
          SELECT source_id,
                 extract(epoch FROM hour - lag(hour) OVER (PARTITION BY source_id ORDER BY hour)) / 3600.0 AS gap
          FROM hours
        ), spread AS (
          SELECT source_id, percentile_cont(0.9) WITHIN GROUP (ORDER BY gap) AS p90_gap_hours, count(*) AS gaps
          FROM gaps WHERE gap IS NOT NULL GROUP BY source_id
        )
        SELECT t.source_id, t.last_collected_at, s.p90_gap_hours, coalesce(s.gaps, 0) AS gaps
        FROM totals t LEFT JOIN spread s ON s.source_id = t.source_id
        """,
        (BASELINE_DAYS,),
    )
    return {int(row["source_id"]): row for row in cur.fetchall()}


def nl_job_stats(conn, since: datetime) -> dict[int, list[dict[str, Any]]]:
    """Итоги задач сбора на NL (scrape_source) с момента since по источнику: статистика задачи из result_json."""
    cur = conn.cursor(row_factory=dict_row)
    cur.execute(
        """
        SELECT (payload_json->>'source_id')::bigint AS source_id, result_json->'stats' AS stats,
               result_json->'applied' AS applied
        FROM background_jobs
        WHERE kind = 'scrape_source' AND status = 'ok' AND finished_at >= %s AND payload_json ? 'source_id'
        ORDER BY finished_at
        """,
        (since,),
    )
    result: dict[int, list[dict[str, Any]]] = {}
    for row in cur.fetchall():
        job = {"stats": row["stats"] or {}, "applied": row["applied"] or {}}
        result.setdefault(int(row["source_id"]), []).append(job)
    return result


def collected_url_keys(conn, keys: list[str]) -> set[str]:
    """Какие ключи адресов (normalize.url_key) уже есть среди статей, в том числе помеченных на удаление: сбор такую
    статью тоже считает знакомой и второй раз не берёт (repository.collected_url_keys_among их не считает)."""
    keys = sorted({key for key in keys if key})
    if not keys:
        return set()
    rows = conn.execute("SELECT DISTINCT url_key FROM articles WHERE url_key = ANY(%s)", (keys,)).fetchall()
    return {row[0] for row in rows}


def last_check_at(conn) -> datetime | None:
    """Время последнего полного прохода: ручная проверка отдельных источников суточный шаг не сдвигает."""
    row = conn.execute("SELECT max(checked_at) FROM source_watch_checks WHERE NOT (details ? 'partial')").fetchone()
    return row[0] if row else None


def record(conn, checks: list[dict[str, Any]], checked_at: datetime, *, partial: bool = False) -> list[int]:
    """Записать проверки одного прохода (одно время на проход). partial: проверены не все источники (ручной запуск
    по номерам). Возвращает id строк в порядке checks."""
    ids = []
    for check in checks:
        row = conn.execute(
            """
            INSERT INTO source_watch_checks (source_id, checked_at, verdict, reason, path, details)
            VALUES (%s, %s, %s, %s, %s, %s) RETURNING id
            """,
            (check["source_id"], checked_at, check["verdict"], check["reason"], check["path"],
             Jsonb({**(check.get("details") or {}), **({"partial": True} if partial else {})})),
        ).fetchone()
        ids.append(int(row[0]))
    return ids


def verdict_history(conn, source_ids: list[int]) -> dict[int, dict[str, Any]]:
    """По источнику: вердикты двух последних проверок (новая первой) и вердикт последней проверки, о которой ушло
    сообщение. Нет такой: None (сообщений о нём ещё не было)."""
    cur = conn.cursor(row_factory=dict_row)
    cur.execute(
        """
        SELECT s.source_id,
               (SELECT array_agg(verdict ORDER BY checked_at DESC) FROM (
                  SELECT verdict, checked_at FROM source_watch_checks c
                  WHERE c.source_id = s.source_id ORDER BY checked_at DESC LIMIT 2) last2) AS last_two,
               (SELECT verdict FROM source_watch_checks c
                WHERE c.source_id = s.source_id AND c.notified ORDER BY checked_at DESC LIMIT 1) AS notified_verdict
        FROM unnest(%s::bigint[]) AS s(source_id)
        """,
        (list(source_ids),),
    )
    return {int(row["source_id"]): row for row in cur.fetchall()}


def mark_notified(conn, check_ids: list[int]) -> None:
    if check_ids:
        conn.execute("UPDATE source_watch_checks SET notified = TRUE WHERE id = ANY(%s)", (list(check_ids),))
