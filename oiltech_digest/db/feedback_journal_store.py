"""Выборки журнала ОС для вкладки «Обратная связь» (#189; ОС v2): отметки и действия по фильтрам.

Общие фильтры всех вкладок (ОС v2): неделя (с понедельника по воскресенье по Москве, since и until), витрина, агент,
карточка по номеру или словам заголовка (signal_id, q). Вкладка «Применено автоматически»: строки «сразу» (действие по
отметке администратора и «Вернуть» без отметки) с тем, что применено, что нет и что ждёт модели (applied_actions).
Прочие вкладки берут прежние выборки отметок и действий (journal_marks, journal_actions).

ВНИМАНИЕ про тесты: соединение: `connection.get_connection()` атрибутом модуля: изоляция тестов держится на подмене
этого атрибута.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from typing import Any

from psycopg.rows import dict_row

from oiltech_digest.db import connection
from oiltech_digest.db.feedback_store import (_AUTHOR_SQL, _MARK_FIELDS, APPLIED, DONE, IMMEDIATE, JOURNAL_MARK_SQL,
                                              LIST_CHECK, LIST_CHECK_WAITING_SQL, MARK_AGENTS_SQL, PARTICIPANT_EDIT,
                                              PENDING, PROPOSAL, RULE_PROPOSAL, UNDONE, WATCH_ALARM)
from oiltech_digest.db.repository import _FEEDBACK_IS_BLOCK_SQL, _like_contains

# Витрина карточки так, как её видят экраны: находка поиска без категории живёт на радаре (_radar_quality_sql).
SHOWCASE_SQL = "COALESCE(s.signal_category, CASE WHEN s.origin = 'radar' THEN 'technology' END)"
_TITLE_SQL = "COALESCE(s.title_ru, s.title)"
# Статус отметки в журнале: у отметки с явным действием администратора: его статус; у отметки участника после выката
# одной формы ОС (history_end): статус предложения, в которое она вошла, а до среза (slice_end) «ждёт решения»; у
# остальных: «сделано».
_MARK_STATUS_SQL = (
    "CASE WHEN im.id IS NOT NULL THEN im.status"
    " WHEN NOT sfe.applied AND sfe.created_at > COALESCE(%(history_end)s::timestamptz, '-infinity')"
    f" THEN COALESCE(pr.status, CASE WHEN sfe.created_at > COALESCE(%(slice_end)s::timestamptz, '-infinity')"
    f" THEN '{PENDING}' ELSE '{DONE}' END)"
    f" ELSE '{DONE}' END"
)


def _has_action_sql(alias: str) -> str:
    """Строка «сразу» что-то несёт: применённое, отказ или ждущее модели (у строк до ОС v2 только применённое). Пустая
    (агент ОС ничего не нашёл) в «Применено автоматически» не идёт, а её отметка остаётся в «Истории»."""
    return (f"(jsonb_array_length(COALESCE({alias}.details->'changes', '[]'::jsonb)) > 0"
            f" OR jsonb_array_length(COALESCE({alias}.details->'refused', '[]'::jsonb)) > 0"
            f" OR {alias}.details ? 'pending')")


_ACTION_HAS_SQL = _has_action_sql("fa")
# Применённое, отказы и ждущее модели одним списком.
_ALL_PARTS_SQL = ("COALESCE(fa.details->'changes', '[]'::jsonb) || COALESCE(fa.details->'refused', '[]'::jsonb)"
                  " || COALESCE(fa.details->'pending', '[]'::jsonb)")
_ACTION_PARTS_SQL = f"jsonb_array_elements({_ALL_PARTS_SQL})"


def slice_bounds() -> tuple[datetime | None, datetime | None]:
    """(конец истории: окно seed, выкат одной формы ОС; конец окна последнего выполненного среза)."""
    with connection.get_connection() as conn:
        row = conn.execute(
            "SELECT max(window_to) FILTER (WHERE trigger = 'seed'), max(window_to) FILTER (WHERE status = 'done')"
            " FROM feedback_slices").fetchone()
    return (row[0], row[1]) if row else (None, None)


def _card_clauses(alias_time: str, *, since: datetime | None, until: datetime | None, showcase: str | None,
                  signal_id: int | None, q: str | None, params: dict[str, Any], signal_column: str) -> list[str]:
    """Общие фильтры вкладок: неделя, витрина, карточка по номеру или словам заголовка."""
    clauses = []
    if since is not None:
        clauses.append(f"{alias_time} >= %(since)s")
        params["since"] = since
    if until is not None:
        clauses.append(f"{alias_time} < %(until)s")
        params["until"] = until
    if showcase:
        clauses.append(f"{SHOWCASE_SQL} = %(showcase)s")
        params["showcase"] = showcase
    if signal_id is not None:
        clauses.append(f"{signal_column} = %(signal_id)s")
        params["signal_id"] = int(signal_id)
    if q:
        clauses.append(f"{_TITLE_SQL} ILIKE %(q)s")
        params["q"] = _like_contains(q)
    return clauses


def journal_marks(*, status: str | None, showcase: str | None, agent: str | None, author: str | None,
                  signal_id: int | None, limit: int, history_end: datetime | None,
                  slice_end: datetime | None, since: datetime | None = None, until: datetime | None = None,
                  q: str | None = None, without_action: bool = False) -> list[dict[str, Any]]:
    """Отметки журнала ОС, новые сверху: с явным действием администратора по отметке (im_*), если оно было, и
    статусом последнего предложения, в которое отметка вошла (proposal_status). without_action: только отметки, у
    которых строки «сразу» нет или она пустая и нет правки участника (вкладка «История»: остальные живут в «Применено
    автоматически» и «Предложено пользователями»)."""
    params: dict[str, Any] = {"history_end": history_end, "slice_end": slice_end, "limit": int(limit)}
    clauses = [JOURNAL_MARK_SQL, *_card_clauses("sfe.created_at", since=since, until=until, showcase=showcase,
                                                signal_id=signal_id, q=q, params=params,
                                                signal_column="sfe.signal_id")]
    if without_action:
        # Отметка участника с правкой живёт во вкладке «Предложено пользователями».
        clauses.append(f"(im.id IS NULL OR NOT {_has_action_sql('im')}) AND NOT EXISTS (SELECT 1 FROM feedback_actions"
                       f" pe WHERE pe.kind = '{PARTICIPANT_EDIT}' AND pe.event_ids @> ARRAY[sfe.id])")
    if status:
        clauses.append(f"({_MARK_STATUS_SQL}) = %(status)s")
        params["status"] = status
    if agent:
        clauses.append(f"%(agent)s = ANY({MARK_AGENTS_SQL})")
        params["agent"] = agent
    if author:
        clauses.append(f"{_AUTHOR_SQL} = %(author)s")
        params["author"] = author
    with connection.get_connection() as conn:
        return conn.cursor(row_factory=dict_row).execute(
            f"""
            SELECT {_MARK_FIELDS}, {_AUTHOR_SQL} AS author, {MARK_AGENTS_SQL} AS agents,
                   {_TITLE_SQL} AS signal_title, {SHOWCASE_SQL} AS showcase,
                   {_FEEDBACK_IS_BLOCK_SQL} AS is_block, {_MARK_STATUS_SQL} AS status, pr.status AS proposal_status,
                   im.id AS im_id, im.status AS im_status, im.details AS im_details
            FROM signal_feedback_events sfe
            LEFT JOIN users u ON u.id = sfe.user_id
            LEFT JOIN signals s ON s.id = sfe.signal_id
            LEFT JOIN LATERAL (
              SELECT fa.id, fa.status, fa.details FROM feedback_actions fa
              WHERE fa.kind = '{IMMEDIATE}' AND fa.event_ids @> ARRAY[sfe.id]
              ORDER BY fa.id DESC LIMIT 1
            ) im ON TRUE
            LEFT JOIN LATERAL (
              SELECT fa.status FROM feedback_actions fa
              WHERE fa.kind = '{PROPOSAL}' AND fa.event_ids @> ARRAY[sfe.id]
              ORDER BY fa.id DESC LIMIT 1
            ) pr ON TRUE
            WHERE {' AND '.join(clauses)}
            ORDER BY sfe.created_at DESC, sfe.id DESC
            LIMIT %(limit)s
            """, params).fetchall()


# Время строки журнала: у предложения правила в «Истории»: когда его решили (или перенесли), у прочих: когда завели.
_RULE_DECIDED_AT_SQL = f"(CASE WHEN fa.kind = '{RULE_PROPOSAL}' THEN fa.updated_at ELSE fa.created_at END)"


def journal_actions(*, status: str | None, showcase: str | None, agent: str | None, author: str | None,
                    signal_id: int | None, kinds: Sequence[str], limit: int, since: datetime | None = None,
                    until: datetime | None = None, q: str | None = None, rules: str | None = None,
                    rule_kind: str | None = None) -> list[dict[str, Any]]:
    """Предложения, задачи выборки и явные действия без отметки журнала ОС, новые сверху. Автор у предложения: автор
    любой отметки основания, у явного действия: администратор. rules (недельный список правил): «list»: ждущие
    предложения правил при любой неделе и решённые за неделю; «history»: предложения правил только решённые, неделя
    по времени решения. rule_kind: вид предложения правила (добавить, уточнить, свести, снять)."""
    params: dict[str, Any] = {"kinds": list(kinds), "limit": int(limit)}
    time_column = _RULE_DECIDED_AT_SQL if rules == "history" else "fa.created_at"
    clauses = [f"fa.kind = ANY(%(kinds)s) AND (fa.kind <> '{IMMEDIATE}' OR cardinality(fa.event_ids) = 0)",
               *_card_clauses(time_column, since=None if rules == "list" else since, until=None if rules == "list"
                              else until, showcase=showcase, signal_id=signal_id, q=q, params=params,
                              signal_column="fa.signal_id")]
    if rules == "list" and since is not None:
        # Проверка набора видна, пока ждёт решения хоть одно её предложение (список мог собраться на прошлой неделе).
        clauses.append(f"(fa.status = '{PENDING}' OR (fa.created_at >= %(since)s AND fa.created_at < %(until)s)"
                       f" OR (fa.kind = '{LIST_CHECK}' AND {LIST_CHECK_WAITING_SQL}))")
        params.update(since=since, until=until)
    if rules == "history":
        clauses.append(f"(fa.kind <> '{RULE_PROPOSAL}' OR fa.status <> '{PENDING}')")
    if rule_kind:
        clauses.append(f"(fa.kind <> '{RULE_PROPOSAL}' OR COALESCE(fa.details->>'rule_kind', 'new') = %(rule_kind)s)")
        params["rule_kind"] = rule_kind
    if status:
        clauses.append("fa.status = %(status)s")
        params["status"] = status
    if agent:
        clauses.append("%(agent)s = ANY(fa.agents)")
        params["agent"] = agent
    if author:
        clauses.append("(fa.author = %(author)s OR EXISTS (SELECT 1 FROM signal_feedback_events sfe LEFT JOIN users u"
                       f" ON u.id = sfe.user_id WHERE sfe.id = ANY(fa.event_ids) AND {_AUTHOR_SQL} = %(author)s))")
        params["author"] = author
    with connection.get_connection() as conn:
        return conn.cursor(row_factory=dict_row).execute(
            f"""
            SELECT fa.*, {_TITLE_SQL} AS signal_title, {SHOWCASE_SQL} AS showcase
            FROM feedback_actions fa
            LEFT JOIN signals s ON s.id = fa.signal_id
            WHERE {' AND '.join(clauses)}
            ORDER BY fa.created_at DESC, fa.id DESC
            LIMIT %(limit)s
            """, params).fetchall()


def applied_actions(*, since: datetime | None, until: datetime | None, showcase: str | None, agent: str | None,
                    signal_id: int | None, q: str | None, fields: Sequence[str] | None, undone: bool,
                    limit: int, offset: int = 0) -> list[dict[str, Any]]:
    """Строки вкладки «Применено автоматически», новые сверху: действие «сразу» по отметке администратора (с полями
    отметки: оценка, тексты, атрибуты) и «Вернуть» без отметки. fields: только строки, где есть изменение, отказ или
    ждущая часть этих полей (вид правки); undone: показывать и целиком отменённые."""
    params: dict[str, Any] = {"limit": int(limit), "offset": int(offset)}
    clauses = [f"fa.kind = '{IMMEDIATE}'", _ACTION_HAS_SQL,
               *_card_clauses("fa.created_at", since=since, until=until, showcase=showcase, signal_id=signal_id, q=q,
                              params=params, signal_column="fa.signal_id")]
    if agent:
        clauses.append("%(agent)s = ANY(fa.agents)")
        params["agent"] = agent
    if not undone:
        clauses.append(f"fa.status <> '{UNDONE}'")
    if fields:
        clauses.append(f"EXISTS (SELECT 1 FROM {_ACTION_PARTS_SQL} part"
                       " WHERE part->>'field' = ANY(%(fields)s) OR part->>'part' = ANY(%(fields)s))")
        params["fields"] = list(fields)
    with connection.get_connection() as conn:
        return conn.cursor(row_factory=dict_row).execute(
            f"""
            SELECT fa.*, {_TITLE_SQL} AS signal_title, {SHOWCASE_SQL} AS showcase, u.role AS author_role,
                   sfe.id AS mark_id, sfe.verdict, sfe.reason, sfe.comment, sfe.corrected_title, sfe.corrected_thesis,
                   sfe.duplicate_of_signal_id, sfe.attributes_json
            FROM feedback_actions fa
            LEFT JOIN signals s ON s.id = fa.signal_id
            LEFT JOIN signal_feedback_events sfe ON sfe.id = fa.event_ids[1]
            LEFT JOIN users u ON u.id = fa.user_id
            WHERE {' AND '.join(clauses)}
            ORDER BY fa.created_at DESC, fa.id DESC
            LIMIT %(limit)s OFFSET %(offset)s
            """, params).fetchall()


# Строка журнала с изменениями карточки: «сразу» по отметке и применение согласованного предложения прежнего разбора
# (его номер, отметки и цитата у самого предложения, p: отменяют по нему).
_CHANGES_FROM = f"""
    feedback_actions fa
    LEFT JOIN feedback_actions p ON p.id = fa.parent_id AND p.kind = '{PROPOSAL}' AND fa.kind = '{APPLIED}'
    LEFT JOIN signals s ON s.id = fa.signal_id
    LEFT JOIN signal_feedback_events sfe ON sfe.id = (COALESCE(p.event_ids, fa.event_ids))[1]"""
_CHANGES_SQL = (f"((fa.kind = '{IMMEDIATE}' AND {_ACTION_HAS_SQL}) OR (p.id IS NOT NULL"
                " AND jsonb_array_length(COALESCE(fa.details->'changes', '[]'::jsonb)) > 0))")


def changes(*, since: datetime | None, until: datetime | None, signal_id: int | None, q: str | None,
            limit: int) -> list[dict[str, Any]]:
    """Что поменяли в карточках, новые сверху: по неделе или по всем; q: слова заголовка, самого изменения и отметки."""
    params: dict[str, Any] = {"limit": int(limit)}
    clauses = [_CHANGES_SQL, *_card_clauses("fa.created_at", since=since, until=until, showcase=None, signal_id=signal_id,
                                            q=None, params=params, signal_column="fa.signal_id")]
    if q:
        clauses.append(f"({_TITLE_SQL} ILIKE %(q)s OR (fa.details->'changes')::text ILIKE %(q)s"
                       " OR sfe.reason ILIKE %(q)s OR sfe.comment ILIKE %(q)s)")
        params["q"] = _like_contains(q)
    with connection.get_connection() as conn:
        return conn.cursor(row_factory=dict_row).execute(
            f"""
            SELECT COALESCE(p.id, fa.id) AS id, fa.kind, fa.status, fa.details, fa.created_at, fa.author, fa.signal_id,
                   COALESCE(p.quote, fa.quote) AS quote, {_TITLE_SQL} AS signal_title, {SHOWCASE_SQL} AS showcase,
                   sfe.id AS mark_id, sfe.reason, sfe.comment, sfe.corrected_title, sfe.corrected_thesis
            FROM {_CHANGES_FROM}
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
            f" sum((SELECT count(*) FROM {_ACTION_PARTS_SQL} part WHERE part->>'reason' IS DISTINCT FROM %s))"
            f" FROM {_CHANGES_FROM} WHERE {_CHANGES_SQL} GROUP BY 1 ORDER BY 1 DESC", (not_needed,)).fetchall()
    return [(row[0], int(row[1])) for row in rows if row[1]]


def mark_authors() -> list[str]:
    """Авторы отметок журнала: варианты фильтра «по автору»."""
    with connection.get_connection() as conn:
        rows = conn.execute(
            f"SELECT DISTINCT {_AUTHOR_SQL} FROM signal_feedback_events sfe LEFT JOIN users u ON u.id = sfe.user_id"
            f" WHERE {JOURNAL_MARK_SQL} AND {_AUTHOR_SQL} IS NOT NULL ORDER BY 1").fetchall()
    return [str(row[0]) for row in rows]


def rules_waiting() -> int:
    """Ждут решения администратора: предложения правил и тревоги сторожа по действующей версии набора (по прежней
    версии тревога уже не о чём). Число на вкладке «Изменение правил агентов»."""
    with connection.get_connection() as conn:
        row = conn.execute(
            f"SELECT count(*) FROM feedback_actions fa WHERE fa.status = '{PENDING}' AND (fa.kind = '{RULE_PROPOSAL}'"
            f" OR (fa.kind = '{WATCH_ALARM}' AND EXISTS (SELECT 1 FROM expert_rule_sets e"
            " WHERE e.id = (fa.details->>'set_id')::bigint AND e.current)))").fetchone()
    return int(row[0] or 0)
