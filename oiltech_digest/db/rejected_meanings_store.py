"""Отклонённые смыслы правил (ОС v2, недельный список правил агентов).

«Отклонить» у предложения правила запоминает его смысл навсегда: агент, шаг, категория, тема поиска, текст, вид
предложения и основание (отметки, карточки, цитата). Недельное сведение получает действующие отклонённые смыслы как «не
предлагать» и отбрасывает кодом предложение с тем же текстом у того же агента. «Вернуть в предложения» (из «Истории»)
снимает смысл: он больше не мешает, а предложение по нему заводится снова.

ВНИМАНИЕ про тесты: соединение: `connection.get_connection()` атрибутом модуля: изоляция тестов держится на подмене
этого атрибута.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from psycopg.rows import dict_row

from oiltech_digest.db import connection


def add(rule: dict[str, Any], *, rule_kind: str, replaces: Sequence[int], event_ids: Sequence[int],
        signal_ids: Sequence[int], quote: str | None, proposal_id: int, author: str | None, user_id: int | None,
        conn) -> int:
    """Запомнить отклонённый смысл внутри транзакции решения (её коммитит вызывающий)."""
    return int(conn.execute(
        "INSERT INTO rejected_rule_meanings (agent, step, category, topic, text, rule_kind, replaces, event_ids,"
        " signal_ids, quote, proposal_id, author, user_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
        " RETURNING id",
        (rule["agent"], rule["step"], rule.get("category"), rule.get("topic"), rule["text"], rule_kind,
         sorted({int(one) for one in replaces}), sorted({int(one) for one in event_ids}),
         sorted({int(one) for one in signal_ids}), quote, int(proposal_id), author, user_id)).fetchone()[0])


def active() -> list[dict[str, Any]]:
    """Отклонённые смыслы, которые действуют («не предлагать»), по порядку."""
    with connection.get_connection() as conn:
        return conn.cursor(row_factory=dict_row).execute(
            "SELECT * FROM rejected_rule_meanings WHERE returned_at IS NULL ORDER BY id").fetchall()


def listing(limit: int = 200) -> list[dict[str, Any]]:
    """Все отклонённые смыслы для «Истории», новые сверху, и возвращённые тоже."""
    with connection.get_connection() as conn:
        return conn.cursor(row_factory=dict_row).execute(
            "SELECT * FROM rejected_rule_meanings ORDER BY id DESC LIMIT %s", (int(limit),)).fetchall()


def get(meaning_id: int, *, for_update: bool = False, conn) -> dict[str, Any] | None:
    return conn.cursor(row_factory=dict_row).execute(
        "SELECT * FROM rejected_rule_meanings WHERE id = %s" + (" FOR UPDATE" if for_update else ""),
        (int(meaning_id),)).fetchone()


def mark_returned(meaning_id: int, *, proposal_id: int, author: str | None, conn) -> None:
    conn.execute("UPDATE rejected_rule_meanings SET returned_at = now(), returned_by = %s, returned_proposal_id = %s"
                 " WHERE id = %s", (author, int(proposal_id), int(meaning_id)))


def of_proposals(proposal_ids: Sequence[int]) -> dict[int, dict[str, Any]]:
    """Отклонённый смысл по номеру предложения, которое его записало (отклоняли дважды: последний)."""
    ids = sorted({int(one) for one in proposal_ids})
    if not ids:
        return {}
    with connection.get_connection() as conn:
        rows = conn.cursor(row_factory=dict_row).execute(
            "SELECT * FROM rejected_rule_meanings WHERE proposal_id = ANY(%s) ORDER BY id", (ids,)).fetchall()
    return {int(row["proposal_id"]): row for row in rows}
