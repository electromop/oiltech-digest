"""Сверка повторов: карточки витрин для подбора пар по сути (processing/reprints.gist_pairs), рассуженные пары и
карточка радара в паре судьи.

Своей статьи у находки радара нет. В паре она стоит под номером карточки со знаком минус (ref): задача, ответ судьи и
рассуженные пары остаются парами чисел, а для воркера это ещё одна публикация с заголовком и текстом.

ВНИМАНИЕ про тесты: соединение: `connection.get_connection()` атрибутом модуля.
"""

from __future__ import annotations

from typing import Any

from oiltech_digest.db import connection, repository
from oiltech_digest.db.repository import SIGNAL_ORIGIN_FEED, SIGNAL_ORIGIN_RADAR
from oiltech_digest.signal_scoring import BAND_ORDER

_REF_SQL = f"CASE WHEN s.origin = '{SIGNAL_ORIGIN_FEED}' THEN s.origin_article_id ELSE -s.id END"
_SHOWN_SQL = f"({repository._RADAR_VISIBLE_SQL} OR {repository._BUSINESS_VISIBLE_SQL})"


def cards(days: int) -> list[dict[str, Any]]:
    """Карточки витрин за days дней, у которых уже есть суть: статьи ленты и находки радара. ref: номер в паре (статья
    или карточка радара со знаком минус), gist: русский заголовок и суть, companies: участники, day: дата публикации
    (у находки и статьи без даты: когда появилась)."""
    return connection.select_rows(
        f"""
        SELECT {_REF_SQL} AS ref, a.source_id, COALESCE(a.published_at, s.first_seen_at) AS day,
               COALESCE(a.title, s.title) AS title,
               COALESCE(NULLIF(s.title_ru, ''), s.title) || ' ' || s.summary AS gist,
               {repository._dedup_companies_sql()} AS companies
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


def reprint_root(article_id: int) -> int:
    """Главная статья группы перепечаток, в которой стоит эта."""
    with connection.get_connection() as conn:
        return repository.resolve_reprint_root(conn, int(article_id))


def outranks(ref: int, other: int) -> bool:
    """У карточки ref ступень балла выше, чем у other. Только если ref видна в витрине, обе оценены и появились в одном
    месяце: спрячься событие за карточкой другого месяца, оно пропало бы из витрины своего."""
    found = {int(row["ref"]): row for row in connection.select_rows(
        f"""
        SELECT {_REF_SQL} AS ref, s.score_band, {_SHOWN_SQL} AS shown,
               date_trunc('month', s.first_seen_at AT TIME ZONE 'Europe/Moscow') AS month
        FROM signals s
        WHERE s.origin IN ('{SIGNAL_ORIGIN_FEED}', '{SIGNAL_ORIGIN_RADAR}') AND s.score_band IS NOT NULL
          AND {_REF_SQL} = ANY(%(refs)s)
        """, {"refs": [int(ref), int(other)]})}
    one, two = found.get(int(ref)), found.get(int(other))
    return bool(one and two and one["shown"] and one["month"] == two["month"]
                and BAND_ORDER.index(one["score_band"]) < BAND_ORDER.index(two["score_band"]))


def merge_radar_pair(ref: int, article_id: int, reason: str | None) -> bool:
    """Находка радара (ref) и статья ленты об одном событии: остаётся карточка ленты (главная группы, если статья сама
    копия), а находка со ступенью выше остаётся сама. Разобранную человеком карточку не прячет. False: не склеены:
    статьи в ленте уже нет, и новость пропала бы целиком, или карточку, которой пора уступить, разобрал человек."""
    with connection.get_connection() as conn:
        root = repository.resolve_reprint_root(conn, int(article_id))
        if not repository.article_visible_in_feed(conn, root):
            return False
        row = conn.execute(f"SELECT id FROM signals WHERE origin = '{SIGNAL_ORIGIN_FEED}' AND origin_article_id = %s",
                           (root,)).fetchone()
    if row is None:
        return False
    feed, radar = int(row[0]), -int(ref)
    return (outranks(ref, root) and repository.mark_signal_merged(feed, radar, reason or "")) \
        or repository.mark_signal_merged(radar, feed, reason or "")
