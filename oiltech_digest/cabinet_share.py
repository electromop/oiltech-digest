"""Карточка для сообщения в Telegram («Отправить коллеге» и ступень 2): только открытые поля и числа.

В Telegram уходят заголовок, тема, балл со ступенью и витрина. Не уходят: суть целиком, тексты обратной связи, чужие
оценки, почта, файлы. Карточка должна быть видна в витрине (не отклонена, не убрана, не в архиве и не дубль)."""

from __future__ import annotations

from typing import Any

from oiltech_digest import signal_scoring
from oiltech_digest.db import connection, showcase_cards
from oiltech_digest.db.repository import _BUSINESS_VISIBLE_SQL, _RADAR_VISIBLE_SQL, SYSTEM_TAG_UNCLASSIFIED

SHOWCASE_LABELS = {"business": "Бизнес-лента", "technology": "Технологический радар"}


def open_fields(signal_id: int) -> dict[str, Any] | None:
    """Открытые поля карточки, видимой в одной из витрин; иначе None."""
    with connection.get_connection() as conn:
        row = conn.execute(
            f"SELECT CASE WHEN {_BUSINESS_VISIBLE_SQL} THEN 'business' WHEN {_RADAR_VISIBLE_SQL} THEN 'technology'"
            " END FROM signals s WHERE s.id = %s",
            (int(signal_id),),
        ).fetchone()
        if row is None or row[0] is None:
            return None
        card = showcase_cards.read(conn, [int(signal_id)]).get(int(signal_id))
    if card is None:
        return None
    unscored = signal_scoring.unscored(card)
    score = None if unscored else round(float(card.get("score") or 0))
    theme = card.get("theme") if card.get("theme") and card.get("theme") != SYSTEM_TAG_UNCLASSIFIED else None
    return {
        "id": int(signal_id),
        "title": card.get("title_ru") or card.get("title") or "",
        "theme": theme,
        "score": score,
        "score_step": None if unscored else signal_scoring.step_word(score, card.get("score_band")),
        "showcase": row[0],
        "showcase_label": SHOWCASE_LABELS[row[0]],
    }
