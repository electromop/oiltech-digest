"""Таблицы сторожа вёрстки источников и его выборки: проверки (source_watch_checks), паспорта второго шага
(source_watch_passports), а также чтение статей и задач NL, по которым он судит (source_watch.py,
source_watch_passport.py).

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


# --- поломки: что сейчас не работает -------------------------------------------------------------------------------

# Не тревога: источник работает или саму проверку сделать не удалось.
_CALM = ["ok", "unknown"]


def alarms_now(conn) -> int:
    """Сколько источников сейчас с тревогой: включённые, по последней проверке, как фильтр «Тревога сторожа» на экране
    «Источники»."""
    return int(conn.execute(
        """
        SELECT count(*) FROM sources s
        JOIN LATERAL (SELECT c.verdict FROM source_watch_checks c WHERE c.source_id = s.id
                      ORDER BY c.checked_at DESC LIMIT 1) last ON TRUE
        WHERE s.enabled AND s.archived_at IS NULL AND last.verdict <> ALL(%s)
        """, (_CALM,)).fetchone()[0])


def open_breaks(conn) -> list[dict[str, Any]]:
    """Поломки включённых источников, которые ещё не кончились. Поломка идёт от первой тревоги до подтверждённого «снова
    работает»: другая тревога её не прерывает, одна удачная проверка тоже. check_id, confirmed_at: проверка, которая
    подтвердила тревогу, по ней поломку узнают; first_at: первая тревожная проверка перед ней; verdict: последняя
    тревога; published_at: последняя публикация источника."""
    return conn.cursor(row_factory=dict_row).execute(
        """
        WITH confirmed AS (
          SELECT DISTINCT ON (c.source_id) c.source_id, s.name, c.id AS check_id, c.checked_at AS confirmed_at
          FROM source_watch_checks c JOIN sources s ON s.id = c.source_id
          WHERE s.enabled AND s.archived_at IS NULL AND c.notified AND c.verdict <> ALL(%(calm)s)
            AND NOT EXISTS (SELECT 1 FROM source_watch_checks o WHERE o.source_id = c.source_id AND o.notified
                            AND o.verdict = 'ok' AND o.checked_at > c.checked_at)
          ORDER BY c.source_id, c.checked_at
        )
        SELECT b.*,
          (SELECT min(c.checked_at) FROM source_watch_checks c
           WHERE c.source_id = b.source_id AND c.verdict <> ALL(%(calm)s) AND c.checked_at <= b.confirmed_at
             AND c.checked_at > COALESCE((SELECT max(o.checked_at) FROM source_watch_checks o
                                          WHERE o.source_id = b.source_id AND o.verdict = 'ok'
                                            AND o.checked_at < b.confirmed_at), '-infinity')) AS first_at,
          (SELECT c.verdict FROM source_watch_checks c WHERE c.source_id = b.source_id AND c.verdict <> ALL(%(calm)s)
           ORDER BY c.checked_at DESC LIMIT 1) AS verdict,
          (SELECT max(COALESCE(a.published_at, a.collected_at)) FROM articles a
           WHERE a.source_id = b.source_id) AS published_at
        FROM confirmed b ORDER BY b.confirmed_at DESC, b.name
        """, {"calm": _CALM}).fetchall()


# --- второй шаг: паспорт источника, история адресов, кандидаты в контрольные, последние тексты, замеры NL ----------


def passports(conn, source_ids: list[int]) -> dict[int, dict[str, Any]]:
    """Паспорта источников (source_watch_passports): контрольные статьи с эталоном, каркасы, версия извлечения."""
    if not source_ids:
        return {}
    cur = conn.cursor(row_factory=dict_row)
    cur.execute("SELECT source_id, controls, layout, extraction_version, judged, nl_planned_at, updated_at "
                "FROM source_watch_passports WHERE source_id = ANY(%s)", (list(source_ids),))
    return {int(row["source_id"]): row for row in cur.fetchall()}


def save_passports(conn, rows: list[dict[str, Any]]) -> None:
    """Записать паспорта целиком (вставка или замена). Пометку плана NL (nl_planned_at) ставит mark_nl_planned."""
    for row in rows:
        conn.execute(
            """
            INSERT INTO source_watch_passports (source_id, controls, layout, extraction_version, judged, updated_at)
            VALUES (%s, %s, %s, %s, %s, now())
            ON CONFLICT (source_id) DO UPDATE SET controls = EXCLUDED.controls, layout = EXCLUDED.layout,
              extraction_version = EXCLUDED.extraction_version, judged = EXCLUDED.judged, updated_at = now()
            """,
            (int(row["source_id"]), Jsonb(row.get("controls") or []), Jsonb(row.get("layout") or {}),
             row.get("extraction_version") or "", Jsonb(row.get("judged") or {})),
        )


def mark_nl_planned(conn, source_id: int, at: datetime) -> None:
    """План проверки ушёл источнику NL в задаче сбора: следующий не раньше следующих суток."""
    conn.execute(
        """
        INSERT INTO source_watch_passports (source_id, nl_planned_at) VALUES (%s, %s)
        ON CONFLICT (source_id) DO UPDATE SET nl_planned_at = EXCLUDED.nl_planned_at
        """,
        (int(source_id), at),
    )


def article_history(conn, source_ids: list[int], per_source: int = 60) -> dict[int, list[str]]:
    """Адреса последних статей источника за год (свежие первыми): из них выводится шаблон адреса статей."""
    if not source_ids:
        return {}
    rows = conn.execute(
        """
        SELECT source_id, url FROM (
          SELECT source_id, url, row_number() OVER (PARTITION BY source_id ORDER BY collected_at DESC) AS position
          FROM articles WHERE source_id = ANY(%s) AND NOT pending_deletion
            AND collected_at >= now() - make_interval(days => %s)
        ) recent WHERE position <= %s ORDER BY source_id, position
        """,
        (list(source_ids), BASELINE_DAYS, per_source),
    ).fetchall()
    history: dict[int, list[str]] = {}
    for source_id, url in rows:
        history.setdefault(int(source_id), []).append(url)
    return history


def control_candidates(conn, source_ids: list[int], *, min_age_days: int, max_age_days: int, min_chars: int,
                       per_source: int = 20) -> dict[int, list[dict[str, Any]]]:
    """Кандидаты в контрольные статьи: собранные возрастом от min_age до max_age дней, видимые, с заголовком и
    текстом от min_chars (с отрезанным хвостом, как пришёл), свежие первыми. head: начало сохранённого текста."""
    if not source_ids:
        return {}
    cur = conn.cursor(row_factory=dict_row)
    cur.execute(
        """
        SELECT source_id, id, url, title, published_at, collected_at, full_text_status, left(raw_text, 600) AS head
        FROM (
          SELECT a.*, row_number() OVER (PARTITION BY source_id ORDER BY collected_at DESC) AS position
          FROM articles a
          WHERE source_id = ANY(%s) AND NOT pending_deletion AND coalesce(title, '') <> '' AND url <> ''
            AND collected_at <= now() - make_interval(days => %s) AND collected_at >= now() - make_interval(days => %s)
            AND length(coalesce(raw_text, '') || coalesce(text_tail, '')) >= %s
        ) recent WHERE position <= %s ORDER BY source_id, position
        """,
        (list(source_ids), min_age_days, max_age_days, min_chars, per_source),
    )
    result: dict[int, list[dict[str, Any]]] = {}
    for row in cur.fetchall():
        result.setdefault(int(row["source_id"]), []).append(row)
    return result


def latest_texts(conn, source_ids: list[int], *, per_source: int = 6, days: int = 60,
                 min_chars: int = 300) -> dict[int, list[str]]:
    """Начала текстов последних статей источника за days дней: по ним видно одно начало у разных статей."""
    if not source_ids:
        return {}
    rows = conn.execute(
        """
        SELECT source_id, head FROM (
          SELECT source_id, left(raw_text, 600) AS head,
                 row_number() OVER (PARTITION BY source_id ORDER BY collected_at DESC) AS position
          FROM articles WHERE source_id = ANY(%s) AND NOT pending_deletion
            AND collected_at >= now() - make_interval(days => %s) AND length(coalesce(raw_text, '')) >= %s
        ) recent WHERE position <= %s ORDER BY source_id, position
        """,
        (list(source_ids), days, min_chars, per_source),
    ).fetchall()
    texts: dict[int, list[str]] = {}
    for source_id, head in rows:
        texts.setdefault(int(source_id), []).append(head or "")
    return texts


def nl_measurements(conn, since: datetime) -> dict[int, dict[str, Any]]:
    """Последний замер сторожа, который воркер NL вернул в итоге задачи сбора (поле watch) с момента since, с номером
    задачи (job): один замер судится один раз."""
    rows = conn.execute(
        """
        SELECT DISTINCT ON ((payload_json->>'source_id')::bigint) (payload_json->>'source_id')::bigint,
               result_json->'watch', id
        FROM background_jobs
        WHERE kind = 'scrape_source' AND status = 'ok' AND finished_at >= %s AND payload_json ? 'source_id'
          AND result_json ? 'watch'
        ORDER BY (payload_json->>'source_id')::bigint, finished_at DESC
        """,
        (since,),
    ).fetchall()
    return {int(source_id): {**watch, "job": int(job_id)}
            for source_id, watch, job_id in rows if isinstance(watch, dict)}


def reset_passports(conn, source_ids: list[int]) -> int:
    """Снять паспорта источников (ручной сброс): следующая проверка выберет контрольные статьи и каркас заново."""
    if not source_ids:
        return 0
    return conn.execute("DELETE FROM source_watch_passports WHERE source_id = ANY(%s)", (list(source_ids),)).rowcount
