"""Хранилище сторожа решений агента: решения агента в окне до версии набора правил и на версии, дни, когда сторож
смотрел, и его тревоги (строки журнала ОС watch_alarm).

Окно до версии: решения, записанные с since до until (время задачи или отметка «заполнено» в рецепте). Окно версии:
решения до until, в рецепте которых эта версия набора (ни одно решение до выпуска версии её номера не несёт). Решение,
которое поставил или заменил человек, и пробный прогон поиска решением агента не считаются: условие одно с выборкой
потока проверки набора (db/agent_decisions).

ВНИМАНИЕ про тесты: соединение: `connection.get_connection()` атрибутом модуля.
"""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime
from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Json

from oiltech_digest.db import agent_decisions, connection
from oiltech_digest.db.feedback_store import PENDING, WATCH_ALARM
from oiltech_digest.feed_window import OTBOR_ACCEPT


def _window(recipe_sql: str, time_sql: str, *, version: int | None, since: datetime | None,
            until: datetime | None) -> tuple[str, dict[str, Any]]:
    """Условие окна: время решения до until, а его начало: версия набора в рецепте решения или since."""
    begins, params = f"{time_sql} >= %(since)s", {"since": since}
    if version is not None:
        begins = f"NULLIF({recipe_sql}->>'expert_rules_version', '')::int = %(version)s"
        params = {"version": int(version)}
    return f"{begins} AND {time_sql} < %(until)s", {**params, "until": until}


def otbor(*, version: int | None = None, since: datetime | None = None, until: datetime | None = None) -> Counter:
    """Решения «Отбора»: принятые по категориям (business, technology, other) и «не брать» (reject)."""
    where, params = _window("s.otbor_recipe", "j.finished_at", version=version, since=since, until=until)
    found = connection.select_rows(
        f"""
        SELECT CASE WHEN s.otbor_decision = %(accept)s THEN COALESCE(NULLIF(s.signal_category, ''), 'other')
                    ELSE 'reject' END AS key, count(*) AS n
        FROM signals s
        LEFT JOIN background_jobs j ON j.id = NULLIF(s.otbor_recipe->>'job_id', '')::bigint
        WHERE s.otbor_decision IS NOT NULL AND s.otbor_recipe IS NOT NULL AND {agent_decisions.OTBOR_SQL}
          AND {where}
        GROUP BY 1
        """, {**params, "accept": OTBOR_ACCEPT})
    return Counter({row["key"]: int(row["n"]) for row in found})


def scores(*, version: int | None = None, since: datetime | None = None, until: datetime | None = None) -> Counter:
    """Ступени второго вызова «Карточки»."""
    where, params = _window("s.scores_recipe", "(s.scores_recipe->>'filled_at')::timestamptz", version=version,
                            since=since, until=until)
    found = connection.select_rows(
        f"""
        SELECT s.score_band AS key, count(*) AS n FROM signals s
        WHERE s.score_band IS NOT NULL AND s.scores_recipe->>'filled_at' IS NOT NULL AND {where}
        GROUP BY 1
        """, params)
    return Counter({row["key"]: int(row["n"]) for row in found})


def card(*, version: int | None = None, since: datetime | None = None,
         until: datetime | None = None) -> tuple[int, Counter]:
    """Карточки «Карточки»: сколько их и сколько у каждой темы и типа события (ключ: поле и значение, пусто: не
    определено); карточка, где тему или тип события поставил человек, решением агента не считается."""
    where, params = _window("s.card_recipe", "(s.card_recipe->>'filled_at')::timestamptz", version=version,
                            since=since, until=until)
    found = connection.select_rows(
        f"""
        SELECT s.theme, s.event_type FROM signals s
        WHERE s.card_recipe->>'filled_at' IS NOT NULL AND {agent_decisions.card_sql(("theme", "event_type"))}
          AND {where}
        """, params)
    values: Counter = Counter()
    for row in found:
        values[("theme", row["theme"] or "")] += 1
        values[("event_type", row["event_type"] or "")] += 1
    return len(found), values


def _jobs(kinds: tuple[str, ...], stages: tuple[str, ...], *, version: int | None, since: datetime | None,
          until: datetime | None) -> list[dict[str, Any]]:
    """Итоги прогонов судей «Дедупа» и поиска радара: версия набора у их записи расхода (у задачи своего рецепта
    нет). Итог прогона радара ядро хранит внутри applied, ответ судьи перепечаток как есть."""
    if version is not None:
        begins = ("EXISTS (SELECT 1 FROM ai_processing_runs r WHERE r.job_id = j.id AND r.stage = ANY(%(stages)s)"
                  " AND NULLIF(r.recipe->>'expert_rules_version', '')::int = %(version)s)")
        params: dict[str, Any] = {"version": int(version), "stages": list(stages)}
    else:
        begins, params = "j.finished_at >= %(since)s", {"since": since}
    return connection.select_rows(
        f"""
        SELECT j.kind, run.result FROM background_jobs j
        CROSS JOIN LATERAL (SELECT CASE WHEN j.kind = 'signal_discovery' THEN j.result_json->'applied'
                                        ELSE j.result_json END AS result) run
        WHERE j.kind = ANY(%(kinds)s) AND j.status = 'ok' AND jsonb_typeof(run.result) = 'object'
          AND COALESCE(j.payload_json->>'search_trial', '') = ''
          AND COALESCE(run.result->>'dry_run', 'false') <> 'true' AND {begins} AND j.finished_at < %(until)s
        ORDER BY j.finished_at, j.id
        """, {**params, "until": until, "kinds": list(kinds)})


def dedup(*, version: int | None = None, since: datetime | None = None, until: datetime | None = None) -> Counter:
    """Решённые пары обоих судей «Дедупа»: «одно событие» (same) и «разные» (different). Пару судьи перепечаток,
    рассуженную в окне не раз, считаем один раз, по последнему ответу: иначе доля зависела бы от частоты сверки."""
    values: Counter = Counter()
    reprint_pairs: dict[tuple[int, int], bool] = {}
    for job in _jobs(("signal_discovery", "reprint_review"), ("radar_dedup", "reprint_review"), version=version,
                     since=since, until=until):
        result = job["result"]
        if job["kind"] != "reprint_review":
            stats = result.get("dedup") if isinstance(result.get("dedup"), dict) else {}
            judged, same = _int(stats.get("judged")), _int(stats.get("same"))
            values["same"] += same
            values["different"] += max(0, judged - same)
            continue
        for one in result.get("verdicts") or []:
            if not isinstance(one, dict) or one.get("error"):
                continue
            try:
                pair = tuple(sorted((int(one["a_id"]), int(one["b_id"]))))
            except (KeyError, TypeError, ValueError):
                continue
            reprint_pairs[pair] = one.get("same_event") is True
    same = sum(1 for one in reprint_pairs.values() if one)
    values["same"] += same
    values["different"] += len(reprint_pairs) - same
    return values


def search(*, version: int | None = None, since: datetime | None = None,
           until: datetime | None = None) -> tuple[int, int]:
    """Новые находки поиска радара: (находок, прогонов темы)."""
    findings = runs = 0
    for job in _jobs(("signal_discovery",), ("radar_research",), version=version, since=since, until=until):
        for topic in job["result"].get("topics") or []:
            if isinstance(topic, dict):
                runs += 1
                findings += len(topic.get("signal_ids") or [])
    return findings, runs


def _int(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


# --- Дни и тревоги -------------------------------------------------------------------------------


def ran_on(day: date) -> bool:
    with connection.get_connection() as conn:
        return conn.execute("SELECT 1 FROM agent_watch_runs WHERE day = %s", (day,)).fetchone() is not None


def before_version(agent: str, version: int) -> tuple[int, int, dict[str, Any]] | None:
    """Окно до версии набора, каким сторож посчитал его в первый день на ней: за сколько дней, решений и доли по
    ключам; ещё не считал: None."""
    with connection.get_connection() as conn:
        row = conn.execute(
            "SELECT seen->'days', seen->'before', seen->'before_shares' FROM agent_watch_runs,"
            " LATERAL (SELECT details->'agents'->%s AS seen) agent"
            " WHERE seen ? 'before_shares' AND (seen->>'version')::int = %s ORDER BY day LIMIT 1",
            (agent, int(version))).fetchone()
    return (int(row[0]), int(row[1]), row[2]) if row else None


def compared_on(agent: str, version: int) -> date | None:
    """День, когда сторож сравнил решения на этой версии набора с прежними; ещё не сравнивал: None."""
    with connection.get_connection() as conn:
        row = conn.execute(
            "SELECT day FROM agent_watch_runs, LATERAL (SELECT details->'agents'->%s AS seen) agent"
            " WHERE seen->>'compared' = 'true' AND (seen->>'version')::int = %s ORDER BY day LIMIT 1",
            (agent, int(version))).fetchone()
    return row[0] if row else None


def record(day: date, details: dict[str, Any]) -> None:
    """День, когда сторож смотрел, и что увидел; второй проход того же дня не пишется."""
    with connection.get_connection() as conn:
        conn.execute("INSERT INTO agent_watch_runs (day, details) VALUES (%s, %s) ON CONFLICT (day) DO NOTHING",
                     (day, Json(details)))
        conn.commit()


def alarm_exists(set_id: int) -> bool:
    """Тревога по этой версии набора уже есть (любого статуса): по той же версии строка не повторяется."""
    with connection.get_connection() as conn:
        return conn.execute("SELECT 1 FROM feedback_actions WHERE kind = %s AND (details->>'set_id')::bigint = %s"
                            " LIMIT 1", (WATCH_ALARM, int(set_id))).fetchone() is not None


def pending_alarms() -> list[dict[str, Any]]:
    with connection.get_connection() as conn:
        return conn.cursor(row_factory=dict_row).execute(
            "SELECT * FROM feedback_actions WHERE kind = %s AND status = %s ORDER BY id",
            (WATCH_ALARM, PENDING)).fetchall()
