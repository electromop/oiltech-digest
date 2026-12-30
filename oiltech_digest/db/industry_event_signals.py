"""Публикации и сигналы мероприятий раздела «Конференции».

Связь хранит публикации, а не карточки: видна ли карточка в лентах, склеена ли она с другой, решается при чтении, поэтому
правка или возврат карточки сразу видны и здесь. Рассказ коллеги без ссылки своей публикации не имеет, у него связь прямо с
карточкой. Текст публикаций читается без параллельных обработчиков базы и порциями: три одновременных прохода по нему
исчерпывали общую память контейнера."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from datetime import date, datetime
from typing import Any

from psycopg.rows import dict_row

from oiltech_digest.db import analytics_signals, collection_methods, connection, repository, showcase_cards

_PORTION = 100
_TECH, _BUSINESS = (repository.showcase_visible_sql(showcase) for showcase in ("technology", "business"))
_STEP, _BOUNDS = analytics_signals.step_sql()
_NOT_TRIAL = f"s.selector IS DISTINCT FROM '{repository.SIGNAL_SELECTOR_TRIAL}'"
_EVIDENCE_TEXT = ("concat_ws(E'\\n', e.extracted_fact, e.summary_ru, e.raw_payload_json->>'research_summary',"
                  " e.raw_payload_json->>'snippet')")
_MATERIAL = repository.SIGNAL_ORIGIN_MATERIAL
# page: текст страницы сайта. У поста и находки поиска столбика чужих заголовков внизу нет.
_CANDIDATES = f"""
SELECT 'article' AS kind, a.id, a.title, ac.title_ru, a.raw_text AS body,
       (COALESCE(a.published_at, a.collected_at) AT TIME ZONE 'Europe/Moscow')::date AS day,
       src.source_type NOT IN ('LinkedIn', 'Telegram') AS page
FROM articles a JOIN sources src ON src.id = a.source_id LEFT JOIN article_cards ac ON ac.article_id = a.id
WHERE COALESCE(a.published_at, a.collected_at) >= %(since)s AND COALESCE(a.published_at, a.collected_at) < %(until)s
  AND (a.title ~* %(names)s OR ac.title_ru ~* %(names)s OR a.raw_text ~* %(names)s)
UNION ALL
SELECT 'evidence', e.id, e.title, e.title_ru, {_EVIDENCE_TEXT},
       (COALESCE(e.published_at, e.created_at) AT TIME ZONE 'Europe/Moscow')::date, FALSE
FROM signal_evidence e JOIN signals s ON s.id = e.signal_id
WHERE e.article_id IS NULL AND {_NOT_TRIAL}
  AND COALESCE(e.published_at, e.created_at) >= %(since)s AND COALESCE(e.published_at, e.created_at) < %(until)s
  AND (e.title ~* %(names)s OR e.title_ru ~* %(names)s OR {_EVIDENCE_TEXT} ~* %(names)s)
UNION ALL
SELECT 'signal', s.id, s.title, s.title_ru, s.summary, (s.first_seen_at AT TIME ZONE 'Europe/Moscow')::date, FALSE
FROM signals s
WHERE s.origin = '{_MATERIAL}' AND NOT EXISTS (SELECT 1 FROM signal_evidence e WHERE e.signal_id = s.id)
  AND s.first_seen_at >= %(since)s AND s.first_seen_at < %(until)s
  AND (s.title ~* %(names)s OR s.title_ru ~* %(names)s OR s.summary ~* %(names)s)
"""
# Виды связи: колонка номера и таблица, где он должен быть.
_KINDS = (("article", "article_id", "articles"), ("evidence", "evidence_id", "signal_evidence"), ("signal", "signal_id", "signals"))
_MAIN = "COALESCE(s.merged_into_signal_id, s.id)"
_PUBLICATION = "l.event_id, concat_ws(':', l.article_id, '', l.evidence_id, '', l.signal_id) AS publication"
# Публикация связи и её карточки, у склеенной копии главная. Статья стоит в своей карточке или ссылкой в чужой: перепечатке
# своей не заводят, а ссылку статьи могла забрать карточка поиска. Карточек может не быть и может быть две.
_LINKED = f"""
SELECT {_PUBLICATION}, card.id AS signal_id, src.name AS source, COALESCE(a.published_at, a.collected_at) AS at
FROM industry_event_links l
JOIN articles a ON a.id = l.article_id
JOIN sources src ON src.id = a.source_id
LEFT JOIN LATERAL (
  SELECT {_MAIN} AS id FROM signals s WHERE s.origin = '{repository.SIGNAL_ORIGIN_FEED}' AND s.origin_article_id = a.id
  UNION
  SELECT {_MAIN} FROM signal_evidence e JOIN signals s ON s.id = e.signal_id WHERE e.article_id = a.id
) card ON TRUE
WHERE l.event_id = ANY(%(events)s)
UNION ALL
SELECT {_PUBLICATION}, {_MAIN}, NULLIF(btrim(e.publisher), ''), COALESCE(e.published_at, e.created_at)
FROM industry_event_links l
JOIN signal_evidence e ON e.id = l.evidence_id
JOIN signals s ON s.id = e.signal_id
WHERE l.event_id = ANY(%(events)s)
UNION ALL
SELECT {_PUBLICATION}, {_MAIN}, '{collection_methods.METHODS[_MATERIAL]}', s.first_seen_at
FROM industry_event_links l
JOIN signals s ON s.id = l.signal_id
WHERE l.event_id = ANY(%(events)s)
"""
_ORDER = {step: place for place, step in enumerate((*analytics_signals.STEPS,))}


def candidates(names: str, since: date, until: date) -> Iterator[dict[str, Any]]:
    """Публикации этих дней, где есть похожее на имя (names: industry_event_links.search_pattern). Решает правило."""
    with connection.get_connection() as conn:
        conn.execute("SET LOCAL max_parallel_workers_per_gather = 0")
        with conn.cursor(name="industry_event_candidates", row_factory=dict_row) as cur:
            cur.itersize = _PORTION
            cur.execute(_CANDIDATES, {"names": names, "since": since, "until": until})
            yield from cur


def replace_links(event_id: int, version: datetime, found: Iterable[tuple[str, int, bool]]) -> int | None:
    """Записать связь мероприятия: (вид публикации, номер, названо ли в заголовке). Запись за время поиска поправили или
    удалили (version: её updated_at при чтении): None, поиск по прежним полям не пишется."""
    links = list(found)
    with connection.get_connection() as conn:
        row = conn.execute("SELECT updated_at FROM industry_events WHERE id = %s FOR UPDATE", (event_id,)).fetchone()
        if row is None or row[0] != version:
            return None
        conn.execute("DELETE FROM industry_event_links WHERE event_id = %s", (event_id,))
        for kind, column, table in _KINDS:
            mine = [(number, in_title) for one, number, in_title in links if one == kind]
            conn.execute(
                f"INSERT INTO industry_event_links (event_id, {column}, in_title)"
                f" SELECT %s, t.id, f.in_title FROM unnest(%s::bigint[], %s::boolean[]) AS f(id, in_title)"
                f" JOIN {table} t ON t.id = f.id",
                (event_id, [number for number, _ in mine], [in_title for _, in_title in mine]),
            )
        conn.execute("UPDATE industry_events SET linked_at = now() WHERE id = %s", (event_id,))
        conn.commit()
    return len(links)


def counts(event_ids: Sequence[int]) -> dict[int, dict[str, int]]:
    """У каждого мероприятия: signals, сколько его карточек видно в лентах, и others, сколько публикаций не стоит ни в одной
    видимой карточке."""
    if not event_ids:
        return {}
    with connection.get_connection() as conn:
        conn.execute("SET LOCAL jit = off")
        rows = conn.execute(
            f"""
            WITH linked AS ({_LINKED}),
            shown AS (SELECT s.id FROM signals s WHERE s.id IN (SELECT signal_id FROM linked)
                      AND (({_TECH}) OR ({_BUSINESS})))
            SELECT l.event_id, count(DISTINCT sh.id),
                   count(DISTINCT l.publication) - count(DISTINCT l.publication) FILTER (WHERE sh.id IS NOT NULL)
            FROM linked l LEFT JOIN shown sh ON sh.id = l.signal_id
            GROUP BY l.event_id
            """,
            {"events": list(event_ids)},
        ).fetchall()
    return {int(event_id): {"signals": int(signals), "others": int(others)} for event_id, signals, others in rows}


def signals(event_id: int) -> list[dict[str, Any]]:
    """Видимые в лентах карточки мероприятия, от сильных к слабым: заголовок и суть с правками людей, как на карточке, а
    источник и день у самой ранней публикации, которая называет мероприятие."""
    with connection.get_connection() as conn:
        conn.execute("SET LOCAL jit = off")
        cur = conn.cursor(row_factory=dict_row)
        cur.execute(
            f"""
            WITH linked AS ({_LINKED}),
            first AS (SELECT DISTINCT ON (signal_id) signal_id, source, at FROM linked WHERE signal_id IS NOT NULL
                      ORDER BY signal_id, at)
            SELECT s.id, f.source, to_char(f.at AT TIME ZONE 'Europe/Moscow', 'YYYY-MM-DD') AS day, {_STEP} AS step,
                   CASE WHEN {_TECH} THEN 'technology' ELSE 'business' END AS showcase
            FROM first f JOIN signals s ON s.id = f.signal_id
            WHERE ({_TECH}) OR ({_BUSINESS})
            """,
            {"events": [event_id], **_BOUNDS},
        )
        found = {int(row["id"]): row for row in cur.fetchall()}
        cards = showcase_cards.read(conn, list(found))
    items = [_item(cards[number], row) for number, row in found.items() if number in cards]
    return sorted(items, key=lambda item: (_ORDER.get(item["step"], len(_ORDER)), -(item["score"] or 0), -item["id"]))


def _item(card: dict[str, Any], row: dict[str, Any]) -> dict[str, Any]:
    summary = " ".join(str(card.get("summary") or card.get("thesis") or "").split())
    return {"id": int(card["id"]), "title": showcase_cards.shown_title(card) or "", "summary": summary[:400],
            "step": row["step"], "score": None if row["step"] == "none" else float(card["score"]),
            "showcase": row["showcase"], "source": row["source"], "date": row["day"]}
