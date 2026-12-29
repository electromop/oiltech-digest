"""Карточки и отметки за правилом: боковая панель экрана «Обратная связь» и источник под каждой цитатой.

Отметка отдаётся целиком, карточка с тем, где она сейчас: видна в ленте, убрана из лент, отклонена или склеена с
повтором. Большинство отметок за правилами стоит на карточках, которых в лентах уже нет, поэтому одной ссылки на витрину
мало.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from oiltech_digest.db import connection, feedback_store, showcase_cards
from oiltech_digest.db.repository import _BUSINESS_VISIBLE_SQL, _RADAR_VISIBLE_SQL
from oiltech_digest.feedback_describe import VERDICT_RU, plain
from oiltech_digest.feedback_journal_base import iso as _iso
from oiltech_digest.signal_scoring import BAND_LABELS

SHOWN, REMOVED, REJECTED, MERGED = "shown", "removed", "rejected", "merged"
_OPENING = 130
# Что эксперт написал в отметке словами.
_TEXTS = ("reason", "comment", "corrected_title", "corrected_thesis")


def panel(event_ids: Sequence[int], signal_ids: Sequence[int], *, is_admin: bool) -> dict[str, Any]:
    """Отметки по номерам и карточки: этих отметок и названные отдельно. Участнику только то, что он видит в лентах:
    ни убранных и отклонённых карточек, ни отметок на них."""
    marks = feedback_store.marks_by_id(event_ids)
    found = cards([*(one["signal_id"] for one in marks.values() if one["signal_id"]), *signal_ids])
    if not is_admin:
        found = {number: card for number, card in found.items() if card["place"] == SHOWN}
    return {"marks": [_mark(marks[int(one)], is_admin) for one in dict.fromkeys(event_ids)
                      if int(one) in marks and (is_admin or marks[int(one)]["signal_id"] in found)],
            "cards": list(found.values())}


def _mark(row: dict[str, Any], is_admin: bool) -> dict[str, Any]:
    return {"id": int(row["id"]), "signal_id": row["signal_id"], "at": _iso(row["created_at"]),
            "verdict": row["verdict"], "verdict_label": VERDICT_RU.get(row["verdict"] or ""),
            "author": row["author"] if is_admin else None,
            **{key: row[key] for key in _TEXTS}}


def cards(signal_ids: Sequence[int]) -> dict[int, dict[str, Any]]:
    """Карточка, как её видят люди: заголовок и суть с правками, тема, ступень и где она сейчас."""
    ids = sorted({int(one) for one in signal_ids})
    if not ids:
        return {}
    with connection.get_connection() as conn:
        rows = showcase_cards.read(conn, ids)
        shown = {int(row[0]): (row[1], row[2]) for row in conn.execute(
            f"SELECT s.id, ({_BUSINESS_VISIBLE_SQL}), ({_RADAR_VISIBLE_SQL}) FROM signals s WHERE s.id = ANY(%s)",
            (ids,)).fetchall()}
    return {number: _card(rows[number], *shown[number]) for number in ids if number in rows}


def _card(row: dict[str, Any], in_business: bool | None, in_radar: bool | None) -> dict[str, Any]:
    business = bool(in_business) or (not in_radar and row["signal_category"] == "business")
    place = (MERGED if row["merged_into_signal_id"] else SHOWN if in_business or in_radar else
             REMOVED if row["human_removal"] else REJECTED)
    return {"id": int(row["id"]), "title": showcase_cards.shown_title(row) or row["title"], "summary": row["summary"],
            "theme": row["theme"], "showcase": "business" if business else "technology", "place": place,
            "merged_into": row["merged_into_signal_id"], "band_label": BAND_LABELS.get(row["score_band"] or "")}


def basis(rules: Sequence[tuple[Sequence[int], Sequence[str]]], *, is_admin: bool) -> list[list[dict[str, Any]]]:
    """Источники правил, списком на каждое: rules это номера отметок правила и слова эксперта, на которых оно стоит.
    Отметки и заголовки карточек читаются один раз на все правила. Участнику только карточки, видные в лентах."""
    marks = feedback_store.marks_by_id([one for event_ids, _quotes in rules for one in event_ids])
    with connection.get_connection() as conn:
        ids = sorted({int(row["signal_id"]) for row in marks.values() if row["signal_id"]})
        if not is_admin:
            shown = f"({_BUSINESS_VISIBLE_SQL}) OR ({_RADAR_VISIBLE_SQL})"
            ids = [int(row[0]) for row in conn.execute(
                f"SELECT s.id FROM signals s WHERE s.id = ANY(%s) AND ({shown})", (ids,)).fetchall()]
        titles = showcase_cards.titles(conn, ids)
    return [_sources([marks[int(one)] for one in event_ids if int(one) in marks], quotes, titles)
            for event_ids, quotes in rules]


def _sources(marks: list[dict[str, Any]], quotes: Sequence[str], titles: dict[int, dict]) -> list[dict[str, Any]]:
    """Отметка, её карточка и процитированные слова; отметки с цитатой первыми. У отметки без цитаты начало её
    текста."""
    waiting = [one for one in quotes if one]
    rows = []
    for mark in sorted(marks, key=lambda one: int(one["id"])):
        card = titles.get(int(mark["signal_id"] or 0))
        if card is None:
            continue
        text = plain(" ".join(str(mark[key] or "") for key in _TEXTS))
        quote = next((one for one in waiting if plain(one) in text), None)
        if quote is not None:
            waiting.remove(quote)
        rows.append({"mark": int(mark["id"]), "signal_id": int(mark["signal_id"]), "title": card["title"],
                     "at": _iso(mark["created_at"]), "verdict_label": VERDICT_RU.get(mark["verdict"] or ""),
                     "quote": quote, "opening": _begin(mark)})
    return sorted(rows, key=lambda one: one["quote"] is None)


def _begin(mark: dict[str, Any]) -> str:
    said = mark["comment"] or mark["reason"] or mark["corrected_title"] or mark["corrected_thesis"] or ""
    text = " ".join(str(said).split())
    return text if len(text) <= _OPENING else text[:_OPENING].rsplit(" ", 1)[0] + "…"
