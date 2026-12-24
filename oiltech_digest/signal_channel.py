"""Канал сигналов: какие карточки идут в закрытый канал платформы в Telegram и что с их постами делать боту.

В канал уходят карточки витрин (бизнес-лента и технологический радар) с баллом от SIGNAL_CHANNEL_MIN_SCORE, принятые с
даты запуска канала (SIGNAL_CHANNEL_SINCE) и готовые к показу, с «Карточкой», баллами второго вызова, сутью и заголовком
(те же условия, что у готовности материала выпуска). Порог только для новых постов: вышедший живёт, пока балл карточки
не ниже KEEP_SCORE. Карточка ленты и находка радара ещё ждут сверку перепечаток, начатую после их готовности: копию той
же новости сверка склеит до поста, а не после. Каждая карточка уходит один раз (channel_posts): бот берёт публикацию на
время и отвечает, что опубликовал. Пост несёт только открытые поля: заголовок, тему, балл со ступенью, начало сути (и
кто её написал: модель или человек), публикацию и картинку; почты, текстов обратной связи и чужих оценок в нём нет.
Правка карточки меняет отпечаток полей (version), и бот правит пост; пока карточка ждёт положенные ей «Карточку» и баллы
или баллы пересчитываются, пост ждёт. Карточка ушла с витрин или её балл упал ниже KEEP_SCORE: бот убирает пост, убранная
снова не уходит. Один пост на событие: копию с вышедшим постом склеили с главной копией группы (сверка перепечаток,
«Дубль», «Дедуп» радара), а у главной своей строки в канале нет: пост переходит к главной и дальше живёт по её полям
(правка, ожидание, снятие), у копии остаётся след снятого поста, и после снятия склейки она новым постом не выходит. У
главной своя строка: пост копии снимается как дубль. Правку и снятие, которые Telegram раз за разом не принимает, ядро
после EDIT_ATTEMPTS попыток больше не предлагает.
"""

from __future__ import annotations

from datetime import datetime
import hashlib
import json
import logging
from typing import Any

from psycopg.rows import dict_row

from oiltech_digest import cabinet_config, signal_scoring, summary_text
from oiltech_digest.db import connection, showcase_cards
from oiltech_digest.db.material_readiness_store import present_sql
from oiltech_digest.db.issue_edits_store import PICTURE_PLACEHOLDER
from oiltech_digest.db.signal_scores_store import SCORES_DUE_SQL
from oiltech_digest.db.repository import (
    _BUSINESS_VISIBLE_SQL, _RADAR_VISIBLE_SQL, REPRINT_CHECKED_UNTIL_SQL, SIGNAL_ORIGIN_MATERIAL,
    SYSTEM_TAG_UNCLASSIFIED,
)
from oiltech_digest.feed_window import MSK
from oiltech_digest.processing import digest_materials

logger = logging.getLogger(__name__)

# Вышедший пост снимается, когда балл карточки падает ниже этого. Балл, а не ступень: границы ступеней задаёт настройка
# (SIGNAL_SCORE_BANDS), и её сдвиг снял бы посты, с карточками которых ничего не случилось. Балл без ступени поставлен
# до «Отбора» по другой шкале, поста у такой карточки нет.
KEEP_SCORE = 61
# Публикация берётся на столько секунд; не ответившему боту она предлагается снова, но не больше POST_ATTEMPTS раз.
CLAIM_SECONDS = 300
POST_ATTEMPTS = 3
# Правка или снятие поста, которые Telegram не принял столько раз подряд, больше не предлагаются.
EDIT_ATTEMPTS = 5
# Тема хештегом по теме из 13 (код заглушки темы выпуска): касание хештега показывает все посты темы в канале.
HASHTAGS = {"market": "рынок", "geology": "геологоразведка", "drilling": "бурение", "completion": "заканчивание",
            "production": "добыча", "chemistry": "химия", "hse": "безопасность", "fracturing": "ГРП",
            "workover": "КРС", "logistics": "логистика", "energy": "энергетика", "integrity": "диагностика",
            "automation": "автоматизация"}

# Карточка в одной из витрин (условия видимости те же, что у витрин).
VISIBLE_SQL = f"(({_BUSINESS_VISIBLE_SQL}) OR ({_RADAR_VISIBLE_SQL}))"
# Пост остаётся: карточка в витрине, балл не ниже KEEP_SCORE, заголовок и суть написаны (правка людей тоже).
_SHOWABLE = (f"{VISIBLE_SQL} AND s.score_band IS NOT NULL AND s.score >= {KEEP_SCORE}"
             f" AND ({present_sql('corr.corrected_title')} OR {present_sql('s.title_ru')})"
             f" AND ({present_sql('corr.corrected_thesis')} OR {present_sql('s.summary')})")
# Когда принята: время, по которому идут дата запуска канала и порядок постов.
_ACCEPTED_AT = "COALESCE(s.accepted_at, s.first_seen_at)"
# Когда карточка стала готова к посту: баллы второго вызова, последний шаг конвейера. К этому времени у статьи есть и
# русский заголовок, по которому сверка узнаёт переписанную копию. У баллов без отметки времени: принятие.
_READY_AT = ("COALESCE(CASE WHEN s.scores_recipe->>'filled_at' ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}T'"
             f" THEN (s.scores_recipe->>'filled_at')::timestamptz END, {_ACCEPTED_AT})")
# Карточка ждёт сверку перепечаток (find-reprints), начатую после её готовности: копию статьи из другого издания или
# того же под новым адресом и находку радара о событии ленты сверка склеит, и пост дубля пришлось бы снимать. Материалы
# коллег сверка не смотрит, им ждать нечего; законченной сверки ещё не было: карточки ждут.
_REPRINTS_CHECKED = f"(s.origin = '{SIGNAL_ORIGIN_MATERIAL}' OR {_READY_AT} < {REPRINT_CHECKED_UNTIL_SQL})"
# Карточка готова: «Карточка» и баллы второго вызова есть и не пересчитываются.
_READY = "s.card_recipe IS NOT NULL AND s.scores_recipe IS NOT NULL AND s.scores_stale_since IS NULL"
# Новая карточка готова к посту: ещё и сверка перепечаток.
_QUALIFIES = f"{_SHOWABLE} AND {_READY} AND {_REPRINTS_CHECKED}"
# Пост ждёт, ни правки, ни снятия: карточка в витрине, но не готова, а готовность ожидается (баллы ей положены или
# пересчитываются). Так ждёт и пост, перешедший к главной копии группы, которую конвейер ещё не досчитал. Карточке,
# решённой до «Отбора», баллов не будет: её пост решается сразу.
_WAITING = f"{VISIBLE_SQL} AND NOT ({_READY}) AND (s.scores_stale_since IS NOT NULL OR {SCORES_DUE_SQL})"
# Пост склеенной копии идёт за главной копией группы (корнем: дубли смотрят прямо на него, сам он не склеен), если у
# корня своей строки в канале нет: правка подписи и кнопок под корень вместо снятия и второго поста того же события. К
# одному корню переходит пост, опубликованный раньше других; остальные остаются у копий и снимаются как дубли. Пост, с
# которым Telegram не справился EDIT_ATTEMPTS раз подряд, ядро больше не ведёт: он не переходит, и корень выйдет своим
# постом. У перешедшего поста попытки правки считаются заново.
_FOLLOW_MAIN = """
UPDATE channel_posts p SET signal_id = moved.root_id, attempts = 0
FROM (
  SELECT DISTINCT ON (s.merged_into_signal_id) c.signal_id AS copy_id, s.merged_into_signal_id AS root_id
  FROM channel_posts c
  JOIN signals s ON s.id = c.signal_id
  JOIN signals r ON r.id = s.merged_into_signal_id AND r.merged_into_signal_id IS NULL
  WHERE c.status = 'posted' AND c.attempts < %s
    AND NOT EXISTS (SELECT 1 FROM channel_posts own WHERE own.signal_id = s.merged_into_signal_id)
  ORDER BY s.merged_into_signal_id, c.posted_at, c.signal_id
) moved
WHERE p.signal_id = moved.copy_id
RETURNING moved.copy_id, moved.root_id
"""
# У копии остаётся след: строка снятого поста без сообщения. Бот помнит перешедший пост под номером копии, и копия после
# снятия склейки ушла бы «новым» постом с номером чужого сообщения.
_COPY_TRACE = ("INSERT INTO channel_posts (signal_id, status, removed_at) VALUES (%s, 'removed', now())"
               " ON CONFLICT (signal_id) DO NOTHING")
_TITLE_SHOWN, _PUBLISHER_SHOWN = 300, 100


def since() -> datetime | None:
    """С какого момента принятые карточки идут в канал (дата без часового пояса: по Москве); канал выключен (настройки нет
    или она не дата): None."""
    raw = (cabinet_config.SIGNAL_CHANNEL_SINCE or "").strip()
    if not raw:
        return None
    try:
        moment = datetime.fromisoformat(raw)
    except ValueError:
        logger.warning("signal_channel: SIGNAL_CHANNEL_SINCE не дата: %s", raw)
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=MSK)


def open_fields(conn, signal_ids: list[int]) -> dict[int, dict[str, Any]]:
    """Открытые поля поста: заголовок и начало сути с правками людей, тема, балл со ступенью, публикация, картинка
    статьи (если в выпуске не выбрана заглушка темы)."""
    ids = sorted({int(signal_id) for signal_id in signal_ids})
    if not ids:
        return {}
    cards = showcase_cards.read(conn, ids)
    publications = showcase_cards.publications(conn, ids, limit=1)
    images = dict(conn.execute(
        "SELECT s.id, a.image_url FROM signals s JOIN articles a ON a.id = s.origin_article_id"
        " WHERE s.id = ANY(%s) AND COALESCE(a.image_url, '') <> ''", (ids,)).fetchall())
    fields = {}
    for signal_id in ids:
        card = cards.get(signal_id)
        if card is None:
            continue
        theme = card.get("theme") if card.get("theme") and card.get("theme") != SYSTEM_TAG_UNCLASSIFIED else None
        found = digest_materials.theme_of(theme)
        code = found.placeholder if found else None
        score = None if signal_scoring.unscored(card) else round(float(card.get("score") or 0))
        publication = (publications.get(signal_id) or [{}])[0]
        own_picture = card.get("issue_picture") != PICTURE_PLACEHOLDER
        human = bool((card.get("corrected_thesis") or "").strip()) or (card.get("card_set_by") or {}).get("summary") == "human"
        fields[signal_id] = {
            "id": signal_id,
            "title": _clip(showcase_cards.shown_title(card) or "", _TITLE_SHOWN),
            "theme_code": code,
            "hashtag": HASHTAGS.get(code or ""),
            "score": score,
            "band": card.get("score_band"),
            "lead": summary_text.lead(card.get("summary") or ""),
            # Суть правил или написал человек (правка выпуска, описание автора материала): пост не пишет «модель».
            "lead_by": "human" if human else "model",
            "url": publication.get("source_url"),
            "publisher": _clip(publication.get("publisher") or "", _PUBLISHER_SHOWN) or None,
            "image_url": images.get(signal_id) if own_picture else None,
        }
    return fields


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def version(fields: dict[str, Any]) -> str:
    """Отпечаток открытых полей поста: изменился, значит бот правит пост."""
    body = json.dumps(fields, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]


def tasks(limit: int = 5) -> list[dict[str, Any]]:
    """Что боту сделать с каналом сейчас: пост склеенной копии перевести к главной копии группы; убрать посты карточек,
    ушедших с витрин; поправить посты изменившихся (пока карточка не готова, пост ждёт); опубликовать до limit новых
    (самые ранние первыми, публикация берётся на CLAIM_SECONDS). Правка и снятие новых не теснят. Канал выключен:
    ничего."""
    start = since()
    if start is None:
        return []
    corrections = showcase_cards.corrections_lateral("s")
    with connection.get_connection() as conn:
        # Без JIT: выборка новых постов перебирает сигналы с условиями витрин, и компиляция JIT занимала почти всё время
        # вызова (8 с из 8,3; без неё запрос идёт 34 мс), а бот зовёт ядро каждую минуту.
        conn.execute("SET LOCAL jit = off")
        for copy_id, root_id in conn.execute(_FOLLOW_MAIN, (EDIT_ATTEMPTS,)).fetchall():
            conn.execute(_COPY_TRACE, (copy_id,))
            logger.info("signal_channel: пост сигнала %s перешёл к главной копии %s", copy_id, root_id)
        cur = conn.cursor(row_factory=dict_row)
        cur.execute(
            f"""
            SELECT p.signal_id, p.chat_id, p.message_id, p.version,
                   EXISTS (SELECT 1 FROM signals s {corrections} WHERE s.id = p.signal_id AND {_SHOWABLE}) AS showable,
                   EXISTS (SELECT 1 FROM signals s WHERE s.id = p.signal_id AND {_WAITING}) AS waiting
            FROM channel_posts p
            WHERE p.status = 'posted' AND p.attempts < %s
            ORDER BY p.posted_at, p.signal_id
            """,
            (EDIT_ATTEMPTS,),
        )
        posted = cur.fetchall()
        removals = [{"op": "remove", "signal_id": int(row["signal_id"]), "chat_id": row["chat_id"],
                     "message_id": row["message_id"]} for row in posted if not row["showable"] and not row["waiting"]]
        alive = [row for row in posted if row["showable"] and not row["waiting"]]
        current = open_fields(conn, [int(row["signal_id"]) for row in alive])
        edits = []
        for row in alive:
            fields = current.get(int(row["signal_id"]))
            if fields is not None and version(fields) != row["version"]:
                edits.append({"op": "edit", "signal_id": int(row["signal_id"]), "chat_id": row["chat_id"],
                              "message_id": row["message_id"], "version": version(fields), "post": fields})
        posts = _claim_new(conn, cur, start, int(limit), corrections)
        conn.commit()
    return (removals + edits)[:int(limit)] + posts


def _claim_new(conn, cur, start: datetime, room: int, corrections: str) -> list[dict[str, Any]]:
    """Новые карточки для публикации: ещё без поста или с невзятой (упавшей) публикацией, самые ранние первыми."""
    cur.execute(
        f"""
        SELECT s.id
        FROM signals s
        {corrections}
        LEFT JOIN channel_posts p ON p.signal_id = s.id
        WHERE {_QUALIFIES} AND s.score >= %(min_score)s AND {_ACCEPTED_AT} >= %(since)s
          AND (p.signal_id IS NULL
               OR (p.status = 'pending' AND p.attempts < %(attempts)s
                   AND (p.claimed_until IS NULL OR p.claimed_until < now())))
        ORDER BY {_ACCEPTED_AT}, s.id
        LIMIT %(room)s
        """,
        {"since": start, "min_score": cabinet_config.SIGNAL_CHANNEL_MIN_SCORE, "attempts": POST_ATTEMPTS, "room": room},
    )
    ids = [int(row["id"]) for row in cur.fetchall()]
    fields = open_fields(conn, ids)
    claimed = []
    for signal_id in ids:
        if signal_id not in fields:
            continue
        conn.execute(
            """
            INSERT INTO channel_posts (signal_id, status, attempts, claimed_until)
            VALUES (%s, 'pending', 1, now() + make_interval(secs => %s))
            ON CONFLICT (signal_id) DO UPDATE
              SET attempts = channel_posts.attempts + 1, claimed_until = EXCLUDED.claimed_until
            """,
            (signal_id, CLAIM_SECONDS),
        )
        claimed.append({"op": "post", "signal_id": signal_id, "version": version(fields[signal_id]),
                        "post": fields[signal_id]})
    return claimed


def done(signal_id: int, op: str, *, ok: bool, chat_id: int | None = None, message_id: int | None = None,
         version_key: str | None = None) -> bool:
    """Бот ответил, что сделал с постом. Публикация: пост записан (или, при сбое, публикация освобождается для повтора);
    правка: новый отпечаток; снятие: пост убран и больше не уйдёт. False: такого поста нет."""
    with connection.get_connection() as conn:
        if op == "post":
            if ok:
                cur = conn.execute(
                    "UPDATE channel_posts SET status = 'posted', chat_id = %s, message_id = %s, version = %s,"
                    " posted_at = now(), claimed_until = NULL, attempts = 0"
                    " WHERE signal_id = %s AND status = 'pending'",
                    (chat_id, message_id, version_key, signal_id))
            else:
                cur = conn.execute("UPDATE channel_posts SET claimed_until = NULL WHERE signal_id = %s"
                                   " AND status = 'pending'", (signal_id,))
        elif not ok and op in ("edit", "remove"):
            # Telegram не принял: попытка засчитана; после EDIT_ATTEMPTS подряд пост больше не предлагается.
            cur = conn.execute("UPDATE channel_posts SET attempts = attempts + 1 WHERE signal_id = %s"
                               " AND status = 'posted'", (signal_id,))
        elif op == "edit":
            cur = conn.execute("UPDATE channel_posts SET version = %s, edited_at = now(), attempts = 0"
                               " WHERE signal_id = %s AND status = 'posted'", (version_key, signal_id))
        elif op == "remove":
            cur = conn.execute("UPDATE channel_posts SET status = 'removed', removed_at = now(), attempts = 0"
                               " WHERE signal_id = %s AND status = 'posted'", (signal_id,))
        else:
            raise ValueError(f"Неизвестное действие с постом: {op!r}")
        conn.commit()
    return cur.rowcount > 0
