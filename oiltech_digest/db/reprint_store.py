"""Сверка повторов: карточки витрин для подбора пар по сути (processing/reprints.gist_pairs), рассуженные пары и
карточка радара в паре судьи.

Своей статьи у находки радара нет. В паре она стоит под номером карточки со знаком минус (ref): задача, ответ судьи и
рассуженные пары остаются парами чисел, а для воркера это ещё одна публикация с заголовком и текстом.

ВНИМАНИЕ про тесты: соединение: `connection.get_connection()` атрибутом модуля.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, NamedTuple

from oiltech_digest.db import connection, repository
from oiltech_digest.db.repository import SIGNAL_ORIGIN_FEED, SIGNAL_ORIGIN_RADAR
from oiltech_digest.signal_scoring import BAND_ORDER

_REF_SQL = f"CASE WHEN s.origin = '{SIGNAL_ORIGIN_FEED}' THEN s.origin_article_id ELSE -s.id END"
_SHOWN_SQL = f"({repository._RADAR_VISIBLE_SQL} OR {repository._BUSINESS_VISIBLE_SQL})"
# С этих слов начинается причина склейки, которую сделала сверка: по ним её отличить от «Дедупа» радара и человека.
RADAR_MERGE_REASON = "сверка с лентой"


def cards(days: int) -> list[dict[str, Any]]:
    """Карточки витрин за days дней, у которых уже есть суть: статьи ленты и находки радара. ref: номер в паре (статья
    или карточка радара со знаком минус), gist: русский заголовок и суть, companies: участники, day: дата публикации
    (у находки и статьи без даты: когда появилась), scored: баллы уже есть."""
    return connection.select_rows(
        f"""
        SELECT {_REF_SQL} AS ref, a.source_id, COALESCE(a.published_at, s.first_seen_at) AS day,
               COALESCE(a.title, s.title) AS title,
               COALESCE(NULLIF(s.title_ru, ''), s.title) || ' ' || s.summary AS gist,
               {repository._dedup_companies_sql()} AS companies, s.score_band IS NOT NULL AS scored
        FROM signals s
        LEFT JOIN articles a ON a.id = s.origin_article_id
        WHERE s.origin IN ('{SIGNAL_ORIGIN_FEED}', '{SIGNAL_ORIGIN_RADAR}')
          AND s.first_seen_at > now() - make_interval(days => %(days)s)
          AND COALESCE(s.summary, '') <> ''
          AND {_SHOWN_SQL}
        ORDER BY s.id
        """, {"days": int(days)})


def judged_pairs(days: int) -> set[tuple[int, int]]:
    """Пары, которые судья рассудил в законченных сверках за days дней: снова он их не судит."""
    return {(int(row["a_id"]), int(row["b_id"]))
            for row in connection.select_rows(repository.REPRINT_JUDGED_SQL, {"days": int(days)})}


def publication(ref: int) -> dict[str, Any] | None:
    """Сторона пары для судьи: статья ленты или карточка радара (заголовок, издатель и дата её главной ссылки, суть)."""
    if int(ref) >= 0:
        return repository.get_article(int(ref))
    found = connection.select_rows(
        """
        SELECT -s.id AS id, COALESCE(NULLIF(s.title_ru, ''), s.title) AS title, e.publisher AS source_name,
               COALESCE(e.published_at, s.first_seen_at) AS published_at, s.summary AS raw_text
        FROM signals s
        LEFT JOIN LATERAL (SELECT publisher, published_at FROM signal_evidence WHERE signal_id = s.id
                           ORDER BY strength DESC, id LIMIT 1) e ON TRUE
        WHERE s.id = %s
        """, (-int(ref),))
    return found[0] if found else None


class Card(NamedTuple):
    """Карточка, под которой сторона пары стоит в витрине: сама или главная её группы."""
    signal_id: int
    origin: str
    article_id: int | None  # статья есть только у карточки ленты
    rank: tuple[int, int]  # меньше: сильнее. Сначала та, что в витрине, потом по ступени балла, без баллов последняя
    month: str | None  # месяц витрины и выпуска


def standing(refs: Sequence[int]) -> dict[int, Card]:
    """Карточки сторон пар по номерам: статья ленты или находка радара со знаком минус."""
    rows = connection.select_rows(
        f"""
        SELECT asked.ref, s.id, s.origin, s.origin_article_id, s.score_band, {_SHOWN_SQL} AS shown,
               {repository.signal_issue_month_sql('s')} AS month
        FROM (SELECT {_REF_SQL} AS ref, COALESCE(s.merged_into_signal_id, s.id) AS root_id FROM signals s
              WHERE s.origin IN ('{SIGNAL_ORIGIN_FEED}', '{SIGNAL_ORIGIN_RADAR}') AND {_REF_SQL} = ANY(%(refs)s)) asked
        JOIN signals s ON s.id = asked.root_id
        """, {"refs": [int(one) for one in refs]})
    return {int(row["ref"]): Card(
        int(row["id"]), row["origin"],
        int(row["origin_article_id"]) if row["origin"] == SIGNAL_ORIGIN_FEED else None,
        (0 if row["shown"] else 1,
         BAND_ORDER.index(row["score_band"]) if row["score_band"] in BAND_ORDER else len(BAND_ORDER)),
        row["month"]) for row in rows}


def stronger(ref: int, other: int) -> bool:
    """Карточка ref сильнее other: видна, когда та нет, или ступень балла выше."""
    found = standing([ref, other])
    return len(found) == 2 and found[int(ref)].rank < found[int(other)].rank


def hide_radar(finding: Card, card: Card, reason: str | None) -> bool:
    """Спрятать находку радара дублем карточки ленты. False: её разобрал человек."""
    return repository.mark_signal_merged(finding.signal_id, card.signal_id, f"{RADAR_MERGE_REASON}: {reason or ''}")
