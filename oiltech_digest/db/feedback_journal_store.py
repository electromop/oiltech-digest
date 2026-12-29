"""Выборки раздела «Уже применено» экрана «Обратная связь»: что отметки поменяли в карточках, по неделям и поиском.

ВНИМАНИЕ про тесты: соединение: `connection.get_connection()` атрибутом модуля: изоляция тестов держится на подмене
этого атрибута.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from psycopg.rows import dict_row

from oiltech_digest.db import connection
from oiltech_digest.db.feedback_store import APPLIED, IMMEDIATE, PARTICIPANT_EDIT, PROPOSAL
from oiltech_digest.db.repository import _like_contains

# Витрина карточки так, как её видят экраны: находка поиска без категории живёт на радаре (_radar_quality_sql).
SHOWCASE_SQL = "COALESCE(s.signal_category, CASE WHEN s.origin = 'radar' THEN 'technology' END)"
TITLE_SQL = "COALESCE(s.title_ru, s.title)"
# Применённое, отказы и ждущее модели у строки журнала одним списком.
_PARTS_SQL = ("(COALESCE(fa.details->'changes', '[]'::jsonb) || COALESCE(fa.details->'refused', '[]'::jsonb)"
              " || COALESCE(fa.details->'pending', '[]'::jsonb))")
# Строка журнала с изменениями карточки: «сразу» по отметке и применение согласованного предложения прежнего разбора
# (его номер, отметки и цитата у самого предложения, p: отменяют по нему). У принятой правки участника pe: сама правка,
# решение по ней могли взять назад. Пустая (агент ничего не нашёл) не идёт.
_FROM = f"""
    feedback_actions fa
    LEFT JOIN feedback_actions p ON p.id = fa.parent_id AND p.kind = '{PROPOSAL}' AND fa.kind = '{APPLIED}'
    LEFT JOIN feedback_actions pe ON pe.id = fa.parent_id AND pe.kind = '{PARTICIPANT_EDIT}'
    LEFT JOIN signals s ON s.id = fa.signal_id
    LEFT JOIN signal_feedback_events sfe ON sfe.id = (COALESCE(p.event_ids, fa.event_ids))[1]"""
_CHANGED_SQL = (f"((fa.kind = '{IMMEDIATE}' AND jsonb_array_length({_PARTS_SQL}) > 0) OR (p.id IS NOT NULL"
                " AND jsonb_array_length(COALESCE(fa.details->'changes', '[]'::jsonb)) > 0))")


def changes(*, since: datetime | None, until: datetime | None, signal_id: int | None, q: str | None,
            limit: int) -> list[dict[str, Any]]:
    """Что поменяли в карточках, новые сверху: за неделю (since, until) или по карточке; q: слова заголовка, самого
    изменения и отметки."""
    clauses, params = [_CHANGED_SQL], {"limit": int(limit), "since": since, "until": until, "signal_id": signal_id}
    if since is not None:
        clauses.append("fa.created_at >= %(since)s AND fa.created_at < %(until)s")
    if signal_id is not None:
        clauses.append("fa.signal_id = %(signal_id)s")
    if q:
        clauses.append(f"({TITLE_SQL} ILIKE %(q)s OR (fa.details->'changes')::text ILIKE %(q)s"
                       " OR sfe.reason ILIKE %(q)s OR sfe.comment ILIKE %(q)s)")
        params["q"] = _like_contains(q)
    with connection.get_connection() as conn:
        return conn.cursor(row_factory=dict_row).execute(
            f"""
            SELECT COALESCE(p.id, fa.id) AS id, fa.status, fa.details, fa.created_at, fa.author, fa.signal_id,
                   COALESCE(p.quote, fa.quote) AS quote, {TITLE_SQL} AS signal_title, {SHOWCASE_SQL} AS showcase,
                   sfe.id AS mark_id, sfe.reason, sfe.comment, pe.status AS edit_status
            FROM {_FROM}
            WHERE {' AND '.join(clauses)}
            ORDER BY fa.created_at DESC, fa.id DESC
            LIMIT %(limit)s
            """, params).fetchall()


def change_weeks(not_needed: str) -> list[tuple[date, int]]:
    """Недели с изменениями карточек (понедельник по Москве) и сколько в каждой изменений, вместе с неприменёнными и
    ждущими модели, новые первыми. not_needed: причина у части, которая не понадобилась, она не в счёт."""
    with connection.get_connection() as conn:
        rows = conn.execute(
            f"SELECT date_trunc('week', fa.created_at AT TIME ZONE 'Europe/Moscow')::date AS monday,"
            f" sum((SELECT count(*) FROM jsonb_array_elements({_PARTS_SQL}) part"
            f" WHERE part->>'reason' IS DISTINCT FROM %s))"
            f" FROM {_FROM} WHERE {_CHANGED_SQL} GROUP BY 1 ORDER BY 1 DESC", (not_needed,)).fetchall()
    return [(row[0], int(row[1])) for row in rows if row[1]]
