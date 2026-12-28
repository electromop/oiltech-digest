"""Выборки раздела «Ждут решения» экрана «Обратная связь»: что ждёт администратора и что он решил с последнего списка
правил, и какие отклики потребителя он уже прочитал.

ВНИМАНИЕ про тесты: соединение: `connection.get_connection()` атрибутом модуля: изоляция тестов держится на подмене
этого атрибута.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from psycopg.rows import dict_row

from oiltech_digest.db import connection, feedback_store
from oiltech_digest.db.feedback_store import (DECISION, DONE, PARTICIPANT_EDIT, PENDING, REACTIONS_SEEN, RULE_PROPOSAL,
                                              SAMPLE_TASK, STALE, WATCH_ALARM)

KINDS = (RULE_PROPOSAL, WATCH_ALARM, PARTICIPANT_EDIT, SAMPLE_TASK)


def rows(since: datetime) -> list[dict[str, Any]]:
    """Ждущее решения и решённое с момента since, старое первым: строка журнала с последним решением (decided_at,
    decided_by, decision_details). Предупреждение сторожа о версии набора, которая больше не действует, ни о чём: его нет.
    Устаревшее и перенесённое в следующий список не решение: его тоже нет."""
    with connection.get_connection() as conn:
        return conn.cursor(row_factory=dict_row).execute(
            f"""
            SELECT fa.*, d.created_at AS decided_at, d.author AS decided_by, d.details AS decision_details
            FROM feedback_actions fa
            LEFT JOIN LATERAL (
                SELECT created_at, author, details FROM feedback_actions
                WHERE parent_id = fa.id AND kind = '{DECISION}' ORDER BY id DESC LIMIT 1) d ON TRUE
            WHERE fa.kind = ANY(%(kinds)s) AND fa.status <> '{STALE}'
              AND (d.created_at >= %(since)s OR (fa.status = '{PENDING}' AND (fa.kind <> '{WATCH_ALARM}' OR EXISTS (
                   SELECT 1 FROM expert_rule_sets e WHERE e.id = (fa.details->>'set_id')::bigint AND e.current))))
            ORDER BY fa.id
            """, {"kinds": list(KINDS), "since": since}).fetchall()


def decided_at(action_id: int) -> datetime | None:
    """Когда приняли последнее решение по строке журнала."""
    with connection.get_connection() as conn:
        row = conn.execute(f"SELECT max(created_at) FROM feedback_actions WHERE parent_id = %s AND kind = '{DECISION}'",
                           (int(action_id),)).fetchone()
    return row[0] if row else None


def seen_reactions() -> dict[int, dict[str, Any]]:
    """Прочитанные отклики потребителя по карточкам: номера откликов, когда и кем прочитаны последние."""
    with connection.get_connection() as conn:
        found = conn.cursor(row_factory=dict_row).execute(
            f"SELECT signal_id, details, author, created_at FROM feedback_actions WHERE kind = '{REACTIONS_SEEN}'"
            " ORDER BY id").fetchall()
    seen: dict[int, dict[str, Any]] = {}
    for row in found:
        one = seen.setdefault(int(row["signal_id"]), {"ids": set()})
        one["ids"] |= {int(number) for number in (row["details"] or {}).get("reaction_ids") or []}
        one.update(at=row["created_at"], by=row["author"])
    return seen


def record_seen(signal_id: int, reaction_ids: Sequence[int], *, author: str | None, user_id: int | None) -> int:
    return feedback_store.create_action(REACTIONS_SEEN, DONE, signal_id=signal_id, author=author, user_id=user_id,
                                        details={"reaction_ids": sorted({int(one) for one in reaction_ids})})
