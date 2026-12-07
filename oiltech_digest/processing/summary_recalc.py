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
или чей месяц закрылся, остаётся с прежней сутью (rewritable_sql). Сборка NL до нового промпта писала бы прежнюю
короткую суть, поэтому прогон: после её пересборки.
"""

from __future__ import annotations

from typing import Any

from oiltech_digest import config, feed_window
# Модулем, а не функцией: тестовая фикстура подменяет connection.get_connection.
from oiltech_digest.db import connection, repository
from oiltech_digest.db.repository import SIGNAL_ORIGIN_FEED
from oiltech_digest.db.signal_summary_store import rewritable_sql
from oiltech_digest.processing import rescore

RECENT_DAYS = 14
# Пометка задачи статей пересчёта: ядро пишет суть только карточке, которую ещё можно менять (rewritable_sql).
TRIGGER = "summary_recalc"
# Режим задачи «Сути и перевода» у находок и материалов: переписать суть модели.
REWRITE = "rewrite"
STAGES = ["summary"]
# Выход новой сути длиннее прежней (до 600 знаков против 330): цена по прошлым вызовам занижена, верхняя оценка
# считает выход больше во столько раз.
OUTPUT_GROWTH = 600 / 330
_PENDING = ("queued", "running", "finalizing")


def writable_signals(signal_ids: list[int]) -> set[int]:
    """Из названных сигналов те, чью суть ещё можно переписать (rewritable_sql): запись итога задачи пересчёта."""
    if not signal_ids:
        return set()
    with connection.get_connection() as conn:
        rows = conn.execute(f"SELECT s.id FROM signals s WHERE s.id = ANY(%s) AND {rewritable_sql('s')}",
                            ([int(one) for one in signal_ids],)).fetchall()
    return {int(row[0]) for row in rows}


def writable_articles(article_ids: list[int]) -> set[int]:
    """Из названных статей те, у чьего сигнала ленты суть ещё можно переписать (rewritable_sql)."""
    if not article_ids:
        return set()
    with connection.get_connection() as conn:
        rows = conn.execute(
            f"SELECT s.origin_article_id FROM signals s WHERE s.origin = '{SIGNAL_ORIGIN_FEED}'"
            f" AND s.origin_article_id = ANY(%s) AND {rewritable_sql('s')}",
            ([int(one) for one in article_ids],)).fetchall()
    return {int(row[0]) for row in rows}


def selection() -> dict[str, Any]:
    """Сигналы пересчёта: принятые за RECENT_DAYS дней (rewritable_sql). Статьи сигналов ленты и номера находок и
    материалов; уже стоящие в задаче пересчёта не берутся: их суть ещё не записана."""
    window = feed_window.current()
    with connection.get_connection() as conn:
        rows = conn.execute(
            f"""
            SELECT s.id, s.origin, s.origin_article_id
            FROM signals s
            WHERE {rewritable_sql('s')}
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


def run(*, limit: int = 0, batch_size: int = 20, dry_run: bool = True, allow_live_lane: bool = False) -> list[int]:
    """Команда enqueue-summary-recalc: выборка, цена и полоса в вывод; задачи только без dry_run. limit: потолок числа
    сигналов (0: все). Номера задач."""
    selected = selection()
    articles, signals = selected["article_ids"], selected["signal_ids"]
    if limit:
        articles = articles[:limit]
        signals = signals[: max(0, limit - len(articles))]
    count = len(articles) + len(signals)
    found = estimate(count)
    lane = rescore.rescore_lane()
    months = ", ".join(selected["months"])
    print(f"enqueue-summary-recalc: приняты за {selected['days']} дней, открытые месяцы {months}, без отмеченных "
          f"«в дайджест»: N={count} (сигналы ленты: {len(articles)}, находки и материалы: {len(signals)})")
    if found["model"] is None:
        print(f"  цену не оценить: вызовов summary за {found['days']} дней нет")
    else:
        print(f"  цена ≈ ${found['usd_total']:.2f} по прошлым вызовам, до ${found['usd_upper']:.2f} с выходом длиннее "
              f"в {OUTPUT_GROWTH:.1f} раза: модель {found['model']}, вызовов summary за {found['days']} дней: "
              f"{found['runs']}, в среднем in={found['avg_input_tokens']} / out={found['avg_output_tokens']} токенов, "
              f"ставки ${found['price_in']}/${found['price_out']} за 1М → ${found['usd_per_call']:.5f} за вызов; "
              "сверять со счётом провайдера")
    workers = ", ".join(f"{name} (задачу просил {minutes} мин назад)" for name, minutes in lane["workers"]) or "нет"
    print(f"  полоса: {lane['queue']} ({lane['region']}); воркеры полосы: {workers}")
    for warning in lane["warnings"]:
        print(f"  ВНИМАНИЕ: {warning}")
    print("  запускать после пересборки NL: прежняя сборка напишет прежнюю короткую суть, и пересчёт пройдёт впустую")
    if dry_run:
        print("  [dry-run] задачи не поставлены (поставить: --no-dry-run)")
        return []
    jobs = enqueue({"article_ids": articles, "signal_ids": signals}, batch_size=batch_size,
                   allow_live_lane=allow_live_lane)
    print(f"  задач: {len(jobs)} ({jobs[:20]}{' …' if len(jobs) > 20 else ''})")
    return jobs
