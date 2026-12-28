"""Отрицательные отклики потребителя выпуска для экрана «Обратная связь»: карточка и отклики, которые на ней стоят.

Отклики «Не про нефтесервис», «Ошибка в карточке», «Не новое», «Мало фактов», принятые точкой обмена, видит только
администратор, к сведению: карточку они не меняют, по ним решает его отметка. Положительные сюда не идут; снятый гасит
поставленный раньше того же вида (feedback_review_reactions.standing). Карточка: корень склейки их сигнала.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any

from psycopg.rows import dict_row

from oiltech_digest import feedback_review_reactions
from oiltech_digest.db import connection
from oiltech_digest.db.feedback_journal_store import SHOWCASE_SQL
from oiltech_digest.exchange_reactions import LABELS, NEGATIVE

_EPOCH = datetime(2000, 1, 1, tzinfo=timezone.utc)


def cards() -> list[dict[str, Any]]:
    """Карточки с отрицательными откликами, которые стоят, новые сверху: сами отклики с номером, видом и днём."""
    by_root: dict[int, list[dict[str, Any]]] = {}
    for row in feedback_review_reactions.standing(_EPOCH, datetime.now(timezone.utc) + timedelta(days=1)):
        by_root.setdefault(int(row["root"]), []).append(row)
    found = _cards(sorted(by_root))
    built = [{"signal_id": root, "at": max(row["accepted_at"] for row in rows).isoformat(),
              "signal_title": found[root]["title"], "showcase": found[root]["showcase"],
              "reactions": [{"id": int(row["id"]), "reaction": LABELS[row["reaction"]], "day": str(row["day"])}
                            for row in sorted(rows, key=lambda one: int(one["id"]))]}
             for root, rows in by_root.items() if root in found]
    return sorted(built, key=lambda one: (one["at"], one["signal_id"]), reverse=True)


def summary(rows: list[dict[str, Any]]) -> str:
    """Виды откликов строкой и сколько каждого: «Мало фактов: 2 · Не новое: 1»."""
    counts = Counter(str(row["reaction"]) for row in rows)
    return " · ".join(f"{LABELS[kind]}: {counts[LABELS[kind]]}" for kind in NEGATIVE if counts.get(LABELS[kind]))


def _cards(ids: list[int]) -> dict[int, dict[str, Any]]:
    if not ids:
        return {}
    with connection.get_connection() as conn:
        rows = conn.cursor(row_factory=dict_row).execute(
            f"SELECT s.id, COALESCE(s.title_ru, s.title) AS title, {SHOWCASE_SQL} AS showcase FROM signals s"
            " WHERE s.id = ANY(%s)", (ids,)).fetchall()
    return {int(row["id"]): row for row in rows}
