"""Сверка повторов: карточки витрин для подбора пар по сути (processing/reprints.gist_pairs), рассуженные пары и
карточка радара в паре судьи.

Своей статьи у находки радара нет. В паре она стоит под номером карточки со знаком минус: задача, ответ судьи и
рассуженные пары остаются парами чисел, а для воркера это ещё одна публикация с заголовком и текстом. Находка радара о
событии ленты уступает карточке ленты, и обратно не бывает: так же решает прогон радара
(signal_dedup.assign_duplicates).

ВНИМАНИЕ про тесты: соединение: `connection.get_connection()` атрибутом модуля.
"""

from __future__ import annotations

from typing import Any

from oiltech_digest.db import connection, repository
from oiltech_digest.db.repository import SIGNAL_ORIGIN_FEED, SIGNAL_ORIGIN_RADAR


def cards(days: int) -> list[dict[str, Any]]:
    """Карточки витрин за days дней, у которых уже есть суть: статьи ленты и находки радара. ref: номер в паре (статья
    или карточка радара со знаком минус), gist: русский заголовок и суть, companies: участники, day: дата публикации
    (у находки и статьи без даты: когда появилась)."""
    return connection.select_rows(
        f"""
        SELECT CASE WHEN s.origin = '{SIGNAL_ORIGIN_FEED}' THEN s.origin_article_id ELSE -s.id END AS ref,
               a.source_id, COALESCE(a.published_at, s.first_seen_at) AS day, COALESCE(a.title, s.title) AS title,
               COALESCE(NULLIF(s.title_ru, ''), s.title) || ' ' || s.summary AS gist,
               {repository._dedup_companies_sql()} AS companies
        FROM signals s
        LEFT JOIN articles a ON a.id = s.origin_article_id
        WHERE s.origin IN ('{SIGNAL_ORIGIN_FEED}', '{SIGNAL_ORIGIN_RADAR}')
          AND s.first_seen_at > now() - make_interval(days => %(days)s)
          AND COALESCE(s.summary, '') <> ''
          AND ({repository._RADAR_VISIBLE_SQL} OR {repository._BUSINESS_VISIBLE_SQL})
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


def hide_radar_copy(ref: int, article_id: int, reason: str | None) -> bool:
    """Спрятать находку радара (ref) дублем карточки ленты: главной карточки группы, если статья сама копия. False: не
    спрятана: главной нет в ленте, и новость пропала бы целиком, или находку уже разобрал человек."""
    with connection.get_connection() as conn:
        root = repository.resolve_reprint_root(conn, int(article_id))
        if not repository.article_visible_in_feed(conn, root):
            return False
        row = conn.execute(f"SELECT id FROM signals WHERE origin = '{SIGNAL_ORIGIN_FEED}' AND origin_article_id = %s",
                           (root,)).fetchone()
    return row is not None and repository.mark_signal_merged(-int(ref), int(row[0]), reason or "")
