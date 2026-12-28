"""Вкладка «Предложено потребителями (RAG)» журнала ОС (ОС v2): отрицательные отклики потребителя выпуска.

Отклики «Не про нефтесервис», «Ошибка в карточке», «Не новое», «Мало фактов», принятые точкой обмена, видны
администратору строкой на карточку (корень склейки их сигнала): виды и сколько стоит каждого, дни, без кнопок, статус «к
сведению». Карточку отклики не меняют: по ним решает отметка администратора. Положительные отклики в строку не идут;
снятый гасит поставленный раньше того же вида (feedback_review_reactions.standing). Фильтры: неделя (по времени приёма
отклика), витрина, карточка номером или словами заголовка, вид отклика; у отклика агента нет, поэтому с фильтром агента
вкладка пуста.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any

from psycopg.rows import dict_row

from oiltech_digest import feedback_review_reactions
from oiltech_digest.db import connection
from oiltech_digest.db.feedback_journal_store import SHOWCASE_SQL, _card_clauses
from oiltech_digest.exchange_reactions import LABELS, NEGATIVE

KIND = "consumer_reactions"
STATUS, STATUS_LABEL = "info", "к сведению"
_EPOCH = datetime(2000, 1, 1, tzinfo=timezone.utc)


def entries(*, since: datetime | None, until: datetime | None, showcase: str | None, agent: str | None,
            signal_id: int | None, q: str | None, reaction: str | None, limit: int,
            offset: int) -> list[dict[str, Any]]:
    if agent:
        return []
    kinds = [reaction] if reaction else list(NEGATIVE)
    rows = feedback_review_reactions.standing(since or _EPOCH, until or datetime.now(timezone.utc) + timedelta(days=1),
                                              kinds)
    by_root: dict[int, list[dict[str, Any]]] = {}
    for row in rows:
        by_root.setdefault(int(row["root"]), []).append(row)
    cards = _cards(sorted(by_root), showcase=showcase, signal_id=signal_id, q=q)
    built = [entry(root, by_root[root], cards[root]) for root in by_root if root in cards]
    built.sort(key=lambda one: (one["at"], one["id"]), reverse=True)
    return built[int(offset):int(offset) + int(limit)]


def cards() -> list[dict[str, Any]]:
    """Все карточки с отрицательными откликами, которые стоят, новые сверху: сами отклики с номером, видом и днём."""
    return entries(since=None, until=None, showcase=None, agent=None, signal_id=None, q=None, reaction=None, limit=500,
                   offset=0)


def summary(rows: list[dict[str, Any]]) -> str:
    """Виды откликов строкой и сколько каждого: «Мало фактов: 2 · Не новое: 1»."""
    counts = Counter(str(row["reaction"]) for row in rows)
    return " · ".join(f"{LABELS[kind]}: {counts[LABELS[kind]]}" for kind in NEGATIVE if counts.get(LABELS[kind]))


def entry(root: int, rows: list[dict[str, Any]], card: dict[str, Any]) -> dict[str, Any]:
    """Строка карточки: виды откликов и сколько стоит каждого, сами отклики (номер, вид, день) под ней."""
    counts = Counter(str(row["reaction"]) for row in rows)
    latest = max(row["accepted_at"] for row in rows)
    return {
        "key": f"reactions:{root}", "kind": KIND, "tab": "consumer", "id": root, "at": latest.isoformat(),
        "author": None, "role": None, "role_label": feedback_review_reactions.ROLE, "signal_id": root,
        "signal_title": card["title"], "showcase": card["showcase"], "agents": [], "status": STATUS,
        "status_label": STATUS_LABEL,
        "result": " · ".join(f"{LABELS[kind]}: {counts[kind]}" for kind in NEGATIVE if counts.get(kind)),
        "reactions": [{"id": int(row["id"]), "role": feedback_review_reactions.ROLE,
                       "reaction": LABELS[row["reaction"]], "day": str(row["day"]), "signal_id": int(row["signal_id"])}
                      for row in sorted(rows, key=lambda one: int(one["id"]))],
        "path": [], "can_decide": False,
    }


def _cards(ids: list[int], *, showcase: str | None, signal_id: int | None, q: str | None) -> dict[int, dict[str, Any]]:
    """Карточки откликов по фильтрам вкладки: заголовок и витрина, как в остальных вкладках журнала."""
    if not ids:
        return {}
    params: dict[str, Any] = {"ids": ids}
    clauses = ["s.id = ANY(%(ids)s)", *_card_clauses("s.created_at", since=None, until=None, showcase=showcase,
                                                     signal_id=signal_id, q=q, params=params, signal_column="s.id")]
    with connection.get_connection() as conn:
        rows = conn.cursor(row_factory=dict_row).execute(
            f"SELECT s.id, COALESCE(s.title_ru, s.title) AS title, {SHOWCASE_SQL} AS showcase FROM signals s"
            f" WHERE {' AND '.join(clauses)}", params).fetchall()
    return {int(row["id"]): row for row in rows}
