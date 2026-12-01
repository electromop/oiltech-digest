"""«История» журнала ОС по неделе (ОС v2, недельный список правил агентов): итог недели и отклонённые смыслы.

Итог недели: срезы недели (сколько разметок взято, предложений, отклонённых кандидатов), сколько предложений правил
согласовано, отклонено и перенесено в следующий список. Отклонённые смыслы: все, с «Вернуть в предложения» у тех, что
ещё действуют. Версии наборов правил по агентам с откатом даёт feedback_rules.overview (экран берёт их рядом).
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from psycopg.rows import dict_row

from oiltech_digest import feedback_journal, feedback_rules
from oiltech_digest.db import connection
from oiltech_digest.db.feedback_store import APPROVED, DECISION, DISMISSED, RULE_PROPOSAL, STALE


def summary(week: str | None, *, is_admin: bool) -> dict[str, Any]:
    """Итог недели и отклонённые смыслы. ValueError: неделя не дата."""
    since, until, monday = feedback_journal.week_bounds(week)
    return {"week": {"start": monday.isoformat(), "end": (monday + timedelta(days=6)).isoformat()} if monday else None,
            "slices": _slices(since, until), "decisions": _decisions(since, until),
            "meanings": feedback_rules.meanings_view(is_admin)}


def _slices(since, until) -> list[dict[str, Any]]:
    with connection.get_connection() as conn:
        rows = conn.cursor(row_factory=dict_row).execute(
            "SELECT id, status, signals, proposals, note, details, created_at FROM feedback_slices"
            " WHERE trigger <> 'seed' AND (%(since)s::timestamptz IS NULL OR created_at >= %(since)s)"
            " AND (%(until)s::timestamptz IS NULL OR created_at < %(until)s) ORDER BY id DESC",
            {"since": since, "until": until}).fetchall()
    return [{"id": int(row["id"]), "status": row["status"], "markups": int(row["signals"] or 0),
             "proposals": int(row["proposals"] or 0), "note": row["note"],
             "rejected": len((row["details"] or {}).get("rejected") or []), "at": row["created_at"].isoformat()}
            for row in rows]


def _decisions(since, until) -> dict[str, int]:
    """Решения по предложениям правил за неделю: согласовано, отклонено (по времени решения), перенесено."""
    with connection.get_connection() as conn:
        row = conn.execute(
            f"""
            SELECT count(*) FILTER (WHERE d.status = '{APPROVED}'), count(*) FILTER (WHERE d.status = '{DISMISSED}')
            FROM feedback_actions d JOIN feedback_actions p ON p.id = d.parent_id AND p.kind = '{RULE_PROPOSAL}'
            WHERE d.kind = '{DECISION}' AND (%(since)s::timestamptz IS NULL OR d.created_at >= %(since)s)
              AND (%(until)s::timestamptz IS NULL OR d.created_at < %(until)s)
            """, {"since": since, "until": until}).fetchone()
        carried = conn.execute(
            f"SELECT count(*) FROM feedback_actions WHERE kind = '{RULE_PROPOSAL}' AND status = '{STALE}'"
            " AND details ? 'carried_to_slice' AND (%(since)s::timestamptz IS NULL OR updated_at >= %(since)s)"
            " AND (%(until)s::timestamptz IS NULL OR updated_at < %(until)s)",
            {"since": since, "until": until}).fetchone()
    return {"approved": int(row[0] or 0), "dismissed": int(row[1] or 0), "carried": int(carried[0] or 0)}
