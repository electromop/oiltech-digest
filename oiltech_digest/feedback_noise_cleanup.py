"""Разовая уборка прошлого «Шума» администратора (ОС v2).

До ОС v2 оценка администратора «Низкая ценность / шум» карточку не меняла; с ОС v2 такая отметка сразу убирает карточку
в «Убрано людьми». Прошлые отметки сами не применяются: их карточки убираются один раз по
поимённому списку, по отдельному «да» владельца, с дампом до и после.

Список: карточки, у которых последняя оценка администратора за окно «Шум», которые сейчас видны в витрине (не дубли, не
убраны людьми), не выбраны «в дайджест» и не в выпуске закрытого месяца. Сухой прогон по умолчанию: список и число,
ничего не меняется. Применение (apply, только с файлом списка): уборка тем же путём, что у отметки (removed_by_people,
вид причины «шум», её обоснование), и строка «сразу» в журнале ОС с отменой; снимки полей решения «Отбора» до и после в
файлы рядом со списком.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from psycopg.rows import dict_row

from oiltech_digest.db import connection
from oiltech_digest.signal_feedback import NOISE

AUTHOR = "Разовая уборка «Шума»"
# Поля решения «Отбора», которые уборка меняет: снимок до и после.
_SNAPSHOT = ("id", "otbor_decision", "reject_reason", "verdict_reason", "maturity", "card_set_by", "human_removal")


def candidates(*, since: datetime, until: datetime | None) -> list[dict[str, Any]]:
    """Карточки в витринах с последней оценкой администратора «Шум» за окно: номер, заголовок, витрина, отметка.
    until не задан: по сей момент по часам базы (время отметки пишет база; часы машины с ней расходятся, и свежая
    отметка «передумал» выпала бы из окна)."""
    from oiltech_digest import feedback_changes
    from oiltech_digest.db.repository import _BUSINESS_VISIBLE_SQL, _RADAR_VISIBLE_SQL, signal_digest_sql

    with connection.get_connection() as conn:
        conn.execute("SET LOCAL jit = off")
        rows = conn.cursor(row_factory=dict_row).execute(
            f"""
            WITH latest AS (
              SELECT DISTINCT ON (sfe.signal_id) sfe.signal_id, sfe.id AS event_id, sfe.verdict, sfe.reason,
                     sfe.created_at, sfe.user_id, u.email
              FROM signal_feedback_events sfe JOIN users u ON u.id = sfe.user_id AND u.role = 'admin'
              WHERE sfe.signal_id IS NOT NULL AND sfe.event_type = 'comment_added'
                AND COALESCE(sfe.verdict, '') <> '' AND sfe.created_at >= %(since)s
                AND sfe.created_at < COALESCE(%(until)s::timestamptz, now())
              ORDER BY sfe.signal_id, sfe.created_at DESC, sfe.id DESC
            )
            SELECT s.id, COALESCE(s.title_ru, s.title) AS title, s.signal_category, l.event_id, l.reason,
                   l.created_at AS marked_at, l.email, l.user_id
            FROM latest l JOIN signals s ON s.id = l.signal_id
            WHERE l.verdict = %(noise)s AND s.human_removal IS NULL AND s.merged_into_signal_id IS NULL
              AND NOT {signal_digest_sql('s')} AND ({_RADAR_VISIBLE_SQL} OR {_BUSINESS_VISIBLE_SQL})
            ORDER BY l.created_at, s.id
            """, {"since": since, "until": until, "noise": NOISE}).fetchall()
    return [row for row in rows if feedback_changes.closed_issue_problem(int(row["id"])) is None]


def run(*, since: datetime, until: datetime | None, apply: bool, json_path: Path | None = None) -> dict[str, Any]:
    """Сухой прогон (список) или уборка по списку; при json_path: список, а при уборке и снимки до и после. Уборка
    без json_path не идёт: без снимков до и после её нечем проверить и откатить."""
    if apply and json_path is None:
        raise ValueError("уборка только с файлом списка (--json): рядом лягут снимки до и после")
    found = candidates(since=since, until=until)
    listed = [{"signal_id": int(row["id"]), "title": row["title"], "showcase": row["signal_category"],
               "event_id": int(row["event_id"]), "marked_at": row["marked_at"].isoformat(), "author": row["email"],
               "reason": row["reason"]} for row in found]
    result: dict[str, Any] = {"apply": apply, "count": len(listed), "cards": listed, "removed": [], "refused": []}
    if json_path is not None:
        json_path.write_text(json.dumps(listed, ensure_ascii=False, indent=2), encoding="utf-8")
    if not apply or not listed:
        return result
    ids = [one["signal_id"] for one in listed]
    if json_path is not None:
        _snapshot(ids, json_path.with_suffix(".before.json"))
    for row in found:
        refusal = _remove(row)
        (result["refused"] if refusal else result["removed"]).append(
            {"signal_id": int(row["id"]), **({"reason": refusal} if refusal else {})})
    if json_path is not None:
        _snapshot(ids, json_path.with_suffix(".after.json"))
    return result


def _remove(row: dict[str, Any]) -> str | None:
    """Уборка карточки тем же путём, что у «Шума» администратора, и строка «сразу» к его отметке: отмена из журнала."""
    from oiltech_digest import feedback_changes
    from oiltech_digest.db import feedback_store, removed_by_people
    from oiltech_digest.db.feedback_store import DONE, IMMEDIATE

    refusal = removed_by_people.remove(int(row["id"]), author=row["email"], reason=row["reason"] or "", cause="noise")
    if refusal is None:
        feedback_store.create_action(
            IMMEDIATE, DONE, signal_id=int(row["id"]), event_ids=[int(row["event_id"])], agents=["otbor"],
            details={"changes": [{**feedback_changes.removal_change("noise"), "via": "noise_cleanup"}], "refused": []},
            author=AUTHOR, user_id=row["user_id"])
    return refusal


def _snapshot(ids: list[int], path: Path) -> None:
    with connection.get_connection() as conn:
        rows = conn.cursor(row_factory=dict_row).execute(
            f"SELECT {', '.join(_SNAPSHOT)} FROM signals WHERE id = ANY(%s) ORDER BY id", (ids,)).fetchall()
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
