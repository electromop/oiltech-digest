"""Пересчёт сути принятых сигналов последних двух недель под суть до 600 знаков (enqueue-summary-recalc).

Новые принятые публикации получают новую суть сами («Суть и перевод» с новым промптом). Написанная раньше короткая
суть сама не переписывается: этот прогон, по слову владельца, после сухого прогона с числом и ценой. Выборка:
принятые «Отбором» сигналы, принятые за последние RECENT_DAYS дней (платные пересчёты только по ним), в открытых
месяцах выпуска (signal_issue_month_sql), без отмеченных «в дайджест»: выпуск не меняется под руками. Суть, которую
поставил человек (описание автора материала), не трогается; правка людей (запись журнала ОС) лежит поверх текста
модели и остаётся.

Задачи по полосе пересчётов: у сигнала ленты суть его статьи (process_articles с only=["summary"]; сигнал её получает
мостом «лента → сигнал»), у находки и материала задача «Сути и перевода» в режиме REWRITE: ядро переписывает суть
модели. Обе пометки (TRIGGER у задачи статей) держат запись: карточка, которую за время задачи отметили «в дайджест»
или чей месяц закрылся, остаётся с прежней сутью (writable_sql). Сборка NL до нового промпта писала бы прежнюю
короткую суть, поэтому прогон: после её пересборки.
"""

from __future__ import annotations

from typing import Any

from oiltech_digest import config, feed_window
# Модулем, а не функцией: тестовая фикстура подменяет connection.get_connection.
from oiltech_digest.db import connection, repository
from oiltech_digest.db.repository import CARD_SET_BY_HUMAN, SIGNAL_ORIGIN_FEED
from oiltech_digest.processing import rescore

RECENT_DAYS = 14
# Пометка задачи статей пересчёта: ядро пишет суть только карточке, которую ещё можно менять (writable_sql).
TRIGGER = "summary_recalc"
# Режим задачи «Сути и перевода» у находок и материалов: переписать суть модели.
REWRITE = "rewrite"
STAGES = ["summary"]
# Выход новой сути длиннее прежней (до 600 знаков против 330): цена по прошлым вызовам занижена, верхняя оценка
# считает выход больше во столько раз.
OUTPUT_GROWTH = 600 / 330
_PENDING = ("queued", "running", "finalizing")


def writable_sql(alias: str = "s") -> str:
    """Суть сигнала ещё можно переписать: принят «Отбором», не дубль и не в архиве, месяц выпуска открыт, «в дайджест»
    не отмечен, суть не ставил человек. Одно условие у выборки и у записи итога."""
    window = feed_window.current()
    return (f"({alias}.otbor_decision = 'accept' AND {alias}.merged_into_signal_id IS NULL"
            f" AND {alias}.archived_at IS NULL"
            f" AND NOT {window.closed_sql(repository.signal_issue_month_sql(alias))}"
            f" AND NOT {repository.signal_digest_sql(alias)}"
            f" AND {alias}.card_set_by->>'summary' IS DISTINCT FROM '{CARD_SET_BY_HUMAN}')")


def writable_signals(signal_ids: list[int]) -> set[int]:
    """Из названных сигналов те, чью суть ещё можно переписать (writable_sql): запись итога задачи пересчёта."""
    if not signal_ids:
        return set()
    with connection.get_connection() as conn:
        rows = conn.execute(f"SELECT s.id FROM signals s WHERE s.id = ANY(%s) AND {writable_sql('s')}",
                            ([int(one) for one in signal_ids],)).fetchall()
    return {int(row[0]) for row in rows}


def writable_articles(article_ids: list[int]) -> set[int]:
    """Из названных статей те, у чьего сигнала ленты суть ещё можно переписать (writable_sql)."""
    if not article_ids:
        return set()
    with connection.get_connection() as conn:
        rows = conn.execute(
            f"SELECT s.origin_article_id FROM signals s WHERE s.origin = '{SIGNAL_ORIGIN_FEED}'"
            f" AND s.origin_article_id = ANY(%s) AND {writable_sql('s')}",
            ([int(one) for one in article_ids],)).fetchall()
    return {int(row[0]) for row in rows}


def selection() -> dict[str, Any]:
    """Сигналы пересчёта: принятые за RECENT_DAYS дней (writable_sql). Статьи сигналов ленты и номера находок и
    материалов; уже стоящие в задаче пересчёта не берутся: их суть ещё не записана."""
    window = feed_window.current()
    with connection.get_connection() as conn:
        rows = conn.execute(
            f"""
            SELECT s.id, s.origin, s.origin_article_id
            FROM signals s
            WHERE {writable_sql('s')}
              AND COALESCE(s.accepted_at, s.created_at) >= now() - make_interval(days => %s)
              AND (s.origin <> '{SIGNAL_ORIGIN_FEED}' OR s.origin_article_id IS NOT NULL)
            ORDER BY s.id
            """,
            (RECENT_DAYS,),
        ).fetchall()
        pending_articles, pending_signals = _pending(conn)
    article_ids = [int(article_id) for _, origin, article_id in rows
                   if origin == SIGNAL_ORIGIN_FEED and int(article_id) not in pending_articles]
    signal_ids = [int(signal_id) for signal_id, origin, _ in rows
                  if origin != SIGNAL_ORIGIN_FEED and int(signal_id) not in pending_signals]
    return {"months": window.open_months, "days": RECENT_DAYS, "article_ids": article_ids, "signal_ids": signal_ids}


def _pending(conn) -> tuple[set[int], set[int]]:
    """Статьи и сигналы в идущих задачах пересчёта."""
    rows = conn.execute(
        """
        SELECT j.kind, (jsonb_array_elements_text(
                 CASE j.kind WHEN 'process_articles' THEN j.payload_json->'article_ids'
                             ELSE j.payload_json->'signal_ids' END))::bigint
        FROM background_jobs j
        WHERE j.status = ANY(%s)
          AND ((j.kind = 'process_articles' AND j.payload_json->>'trigger' = %s
                AND jsonb_typeof(j.payload_json->'article_ids') = 'array')
               OR (j.kind = 'signal_summary' AND j.payload_json->>'mode' = %s
                   AND jsonb_typeof(j.payload_json->'signal_ids') = 'array'))
        """,
        (list(_PENDING), TRIGGER, REWRITE),
    ).fetchall()
    return ({int(one) for kind, one in rows if kind == "process_articles"},
            {int(one) for kind, one in rows if kind != "process_articles"})


def estimate(count: int) -> dict[str, Any]:
    """Цена count вызовов «Сути» по прошлым вызовам и верхняя оценка с выходом длиннее в OUTPUT_GROWTH раз."""
    found = rescore.stage_cost_estimate("summary", count)
    if found["model"] is not None:
        found["usd_upper"] = count * (found["avg_input_tokens"] * found["price_in"]
                                      + found["avg_output_tokens"] * OUTPUT_GROWTH * found["price_out"]) / 1_000_000
    return found


def enqueue(selected: dict[str, Any], *, batch_size: int = 20, allow_live_lane: bool = False) -> list[int]:
    """Задачи пересчёта по полосе пересчётов: статьи ленты и находки с материалами. Без внешнего контура и без полосы
    пересчётов (кроме allow_live_lane) отказ до первой задачи."""
    route = rescore.bulk_route("пересчёт сути", allow_live_lane=allow_live_lane)
    jobs = rescore.enqueue_stage(selected["article_ids"], STAGES, what="пересчёт сути", batch_size=batch_size,
                                 allow_live_lane=allow_live_lane, extra={"trigger": TRIGGER})
    batch = max(1, min(batch_size, config.OTBOR_BATCH))
    ids = selected["signal_ids"]
    for start in range(0, len(ids), batch):
        job = repository.create_background_job(
            "signal_summary", {"signal_ids": ids[start:start + batch], "trigger": TRIGGER, "mode": REWRITE},
            queue_name=route.queue_name, execution_region=route.execution_region, capability=route.capability,
        )
        jobs.append(int(job["id"]))
    return jobs
