"""Хранилище автопроверки правил эксперта: прогоны (rule_checks) и выборки для них.

Прогон: набор агента со всеми предложениями недельного списка против действующего (mode list, при сборке списка; его
строка журнала list_check называет предложения), весь действующий набор агента против голой инструкции (mode set,
первый понедельник месяца) или, до недельного списка, правило одного предложения (mode rule, только история).
Статусы: queued (задача поставлена), done, postponed (потолок расходов контура: ждёт следующего месяца), failed.
Итог: строк эталона, к эталону, от эталона, без изменений и подробности (образцы, выборка потока, разметка
расхождений администратором).

ВНИМАНИЕ про тесты: соединение: `connection.get_connection()` атрибутом модуля: изоляция тестов держится на подмене
этого атрибута.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Json

from oiltech_digest.db import connection

QUEUED, DONE, POSTPONED, FAILED = "queued", "done", "postponed", "failed"
RULE, SET, LIST = "rule", "set", "list"
# Строки задачи, которая упала или пропала из очереди: прогон не выполнен (как срез, feedback_store).
_FAILED_SQL = ("(c.status = 'queued' AND (j.status = 'failed' OR (c.job_id IS NULL"
               " AND c.created_at < now() - interval '10 minutes')))")


def create(*, action_id: int | None, mode: str, agent: str, status: str, note: str | None = None,
           details: dict[str, Any] | None = None) -> int:
    with connection.get_connection() as conn:
        check_id = int(conn.execute(
            "INSERT INTO rule_checks (action_id, mode, agent, status, note, details, finished_at)"
            " VALUES (%s, %s, %s, %s, %s, %s, CASE WHEN %s = 'queued' THEN NULL ELSE now() END) RETURNING id",
            (action_id, mode, agent, status, note, Json(details or {}), status)).fetchone()[0])
        conn.commit()
    return check_id


def attach_job(check_id: int, job_id: int) -> None:
    with connection.get_connection() as conn:
        conn.execute("UPDATE rule_checks SET job_id = %s WHERE id = %s", (int(job_id), int(check_id)))
        conn.commit()


def get(check_id: int) -> dict[str, Any] | None:
    with connection.get_connection() as conn:
        return conn.cursor(row_factory=dict_row).execute("SELECT * FROM rule_checks WHERE id = %s",
                                                         (int(check_id),)).fetchone()


def finish(check_id: int, *, status: str, row_count: int = 0, toward: int = 0, away: int = 0, unchanged: int = 0,
           advice: str | None = None, note: str | None = None, details: dict[str, Any] | None = None) -> None:
    with connection.get_connection() as conn:
        conn.execute(
            "UPDATE rule_checks SET status = %s, row_count = %s, toward = %s, away = %s, unchanged = %s, advice = %s,"
            " note = %s, details = details || %s::jsonb, finished_at = now() WHERE id = %s",
            (status, int(row_count), int(toward), int(away), int(unchanged), advice, note, Json(details or {}),
             int(check_id)))
        conn.commit()


def label(check_id: int, labels: dict[str, bool], *, author: str | None) -> None:
    """Разметка расхождений выборки потока администратором: ключ расхождения → верно ли новое решение; поверх
    прежней разметки (ответ можно поправить)."""
    from datetime import datetime, timezone

    at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    marked = {key: {"correct": bool(correct), "author": author, "at": at} for key, correct in labels.items()}
    with connection.get_connection() as conn:
        conn.execute("UPDATE rule_checks SET details = jsonb_set(details, '{labels}',"
                     " COALESCE(details->'labels', '{}'::jsonb) || %s::jsonb) WHERE id = %s",
                     (Json(marked), int(check_id)))
        conn.commit()


def latest(action_ids: Sequence[int]) -> dict[int, dict[str, Any]]:
    """Последний прогон по предложению (и набору): у задачи, которая упала, статус «не выполнен» (только чтение)."""
    ids = sorted({int(one) for one in action_ids})
    if not ids:
        return {}
    with connection.get_connection() as conn:
        rows = conn.cursor(row_factory=dict_row).execute(
            f"""
            SELECT DISTINCT ON (c.action_id) c.*, CASE WHEN {_FAILED_SQL} THEN 'failed' ELSE c.status END AS shown,
                   CASE WHEN {_FAILED_SQL} THEN COALESCE(j.error_message, %s) ELSE c.note END AS shown_note
            FROM rule_checks c LEFT JOIN background_jobs j ON j.id = c.job_id
            WHERE c.action_id = ANY(%s)
            ORDER BY c.action_id, c.id DESC
            """, (_LOST, ids)).fetchall()
    return {int(row["action_id"]): {**row, "status": row["shown"], "note": row["shown_note"]} for row in rows}


def for_proposals(proposal_ids: Sequence[int]) -> dict[int, dict[str, Any]]:
    """Последняя проверка набора, которая мерила предложение: её строка журнала называет его в details.proposals
    (только чтение; у задачи, которая упала, статус «не выполнен»)."""
    ids = sorted({int(one) for one in proposal_ids})
    if not ids:
        return {}
    with connection.get_connection() as conn:
        rows = conn.cursor(row_factory=dict_row).execute(
            f"""
            SELECT DISTINCT ON (p.id) p.id AS proposal_id, c.*,
                   CASE WHEN {_FAILED_SQL} THEN 'failed' ELSE c.status END AS shown,
                   CASE WHEN {_FAILED_SQL} THEN COALESCE(j.error_message, %s) ELSE c.note END AS shown_note
            FROM unnest(%s::bigint[]) AS p(id)
            JOIN feedback_actions fa ON fa.kind = 'list_check' AND fa.details->'proposals' @> jsonb_build_array(p.id)
            JOIN rule_checks c ON c.action_id = fa.id
            LEFT JOIN background_jobs j ON j.id = c.job_id
            ORDER BY p.id, c.id DESC
            """, (_LOST, ids)).fetchall()
    return {int(row["proposal_id"]): {**row, "status": row["shown"], "note": row["shown_note"]} for row in rows}


def settle_failed() -> None:
    """Прогоны, чья задача упала или пропала: «не выполнен», иначе предложение ждало бы проверки вечно."""
    with connection.get_connection() as conn:
        # Целевая строка c и её копия x с задачей j: в условии и причине поля c (той же строки).
        conn.execute(
            f"UPDATE rule_checks c SET status = 'failed', finished_at = now(), note = COALESCE(j.error_message, %s)"
            f" FROM rule_checks x LEFT JOIN background_jobs j ON j.id = x.job_id WHERE x.id = c.id AND {_FAILED_SQL}",
            (_LOST,))
        conn.commit()


_LOST = "задача автопроверки не поставлена или пропала из очереди"


def lists_postponed() -> list[int]:
    """Строки проверок списков, чья последняя проверка отложена потолком расходов, а хоть одно предложение ещё ждёт
    решения: со следующего месяца их ставят снова. Упавшая проверка сама не повторяется (сбой оплачивался бы каждый
    цикл): набор проверится в следующем недельном списке."""
    with connection.get_connection() as conn:
        rows = conn.execute(
            """
            SELECT fa.id FROM feedback_actions fa
            JOIN LATERAL (SELECT c.status FROM rule_checks c WHERE c.action_id = fa.id ORDER BY c.id DESC LIMIT 1
                         ) last ON TRUE
            WHERE fa.kind = 'list_check' AND last.status = 'postponed'
              AND EXISTS (SELECT 1 FROM feedback_actions p WHERE p.kind = 'rule_proposal' AND p.status = 'pending'
                          AND fa.details->'proposals' @> jsonb_build_array(p.id))
            ORDER BY fa.id
            """).fetchall()
    return [int(row[0]) for row in rows]


def record_usage(job_id: int | None, rows: Sequence[dict[str, Any]], *, stage: str,
                 recipe: dict[str, Any]) -> None:
    """Расход автопроверки своей стадией: строка на (задача, сигнал); у повторного поиска сигнала нет: одна строка
    на задачу. Повторное применение итога той же задачи счёт не удваивает."""
    if not rows:
        return
    with connection.get_connection() as conn:
        if job_id is not None:
            conn.execute("DELETE FROM ai_processing_runs WHERE job_id = %s AND stage = %s AND signal_id IS NULL",
                         (job_id, stage))
        for row in rows:
            conn.execute(
                "INSERT INTO ai_processing_runs (job_id, signal_id, stage, provider, model, input_tokens, output_tokens,"
                " total_tokens, cost_usd, status, recipe) VALUES (%s, %s, %s, 'openai', %s, %s, %s, %s, %s, 'ok', %s)"
                " ON CONFLICT (job_id, signal_id, stage) WHERE signal_id IS NOT NULL DO NOTHING",
                (job_id, row.get("signal_id"), stage, row.get("model"), row["input_tokens"], row["output_tokens"],
                 row["input_tokens"] + row["output_tokens"], row["cost_usd"], Json(recipe)))
        conn.commit()


def pair_nodes(signal_ids: Sequence[int]) -> dict[int, dict[str, Any]]:
    """Карточки пар «Дедупа», как их видит судья (signal_dedup.pair_prompt): заголовки, тема, суть, компании-участники
    и ссылки (у сигнала ленты: его статья)."""
    ids = sorted({int(one) for one in signal_ids})
    if not ids:
        return {}
    with connection.get_connection() as conn:
        rows = conn.cursor(row_factory=dict_row).execute(
            "SELECT s.id, s.title, s.title_ru, s.theme, s.summary, s.participants_json,"
            " ARRAY(SELECT e.source_url FROM signal_evidence e WHERE e.signal_id = s.id AND e.source_url IS NOT NULL"
            "       UNION SELECT a.url FROM articles a WHERE a.id = s.origin_article_id) AS urls"
            " FROM signals s WHERE s.id = ANY(%s)", (ids,)).fetchall()
    found = {}
    for row in rows:
        companies = [str(one.get("name")) for one in row["participants_json"] or [] if isinstance(one, dict)
                     and one.get("name")]
        found[int(row["id"])] = {"signal": {"title": row["title"], "title_ru": row["title_ru"], "theme": row["theme"],
                                            "summary": row["summary"], "companies": companies},
                                 "urls": [url for url in row["urls"] or [] if url]}
    return found
