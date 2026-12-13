"""Очередь сообщений бота кабинета (bot_outbox): что боту на внешнем узле отправить в Telegram.

Итог «Отбора» по материалу и выход выпуска закрытого месяца: лично человеку (бот пишет ему в группе личным сообщением и
копией в личный чат), только связанной допущенной учётке и не в тихие часы её часового пояса (с 22:00 до 08:00: такое
сообщение ждёт утра; час проверяется и при выдаче, и при повторе). Сводка недели: общая, во все рабочие группы бота, раз
в неделю после часа недельного среза ОС, за прошлую неделю: пять главных карточек и числа недели. Исключение из канала
сигналов: номер, чью связку сняли (ставит telegram_links_store.drop). Сообщения несут только открытые поля карточек и
числа; почты, текстов обратной связи и чужих оценок в них нет.

Очередь наполняется при каждом обращении бота (claim): так итог «Отбора» уходит через минуту, а сводка сразу после
среза. Бот берёт сообщение на время (CLAIM_SECONDS) и отвечает итогом: отправлено, сбой (повтор до ATTEMPTS раз) или
доставить некуда. Повтор одного и того же не ставится (dedupe_key).
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
import logging
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from oiltech_digest import cabinet_config, config, feedback_settings, material_signals, signal_channel
from oiltech_digest.db import connection, profile_store
from oiltech_digest.db.telegram_links_store import CHANNEL_KICK
from oiltech_digest.feed_window import MONTHS_GENITIVE, MSK, month_key, month_label, parse_month

logger = logging.getLogger(__name__)

MATERIAL_OUTCOME, ISSUE_RELEASED, WEEKLY_SUMMARY = "material_outcome", "issue_released", "weekly_summary"
QUIET_FROM, QUIET_TO = cabinet_config.QUIET_FROM, cabinet_config.QUIET_TO
CLAIM_SECONDS = 300
ATTEMPTS = 5
# Выход выпуска объявляется только в первые столько часов после закрытия месяца: бот, поднятый позже, старый выпуск не
# объявляет. Личное сообщение живёт неделю, сводка недели два дня.
ISSUE_NOTICE_HOURS = 48
PERSONAL_DAYS, SUMMARY_DAYS = 7, 2
WEEKLY_CARDS = 5
# Итог по материалу ещё не в очереди: ключ повтора тот же, что ставит _material_outcomes.
_OUTCOME_NOT_QUEUED = ("NOT EXISTS (SELECT 1 FROM bot_outbox b"
                       " WHERE b.dedupe_key = 'material_outcome:' || o.id || ':' || o.outcome)")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def quiet_until(tz_name: str | None, now: datetime) -> datetime:
    """Когда можно писать человеку: сейчас, если у него не тихие часы (22:00-08:00 по его поясу), иначе ближайшие 08:00
    его времени. Неизвестный пояс: Москва."""
    try:
        zone = ZoneInfo(tz_name or "Europe/Moscow")
    except (ZoneInfoNotFoundError, ValueError):
        zone = MSK
    local = now.astimezone(zone)
    if QUIET_TO <= local.hour < QUIET_FROM:
        return now
    morning = local.date() + (timedelta(days=1) if local.hour >= QUIET_FROM else timedelta())
    return datetime.combine(morning, time(QUIET_TO), zone).astimezone(timezone.utc)


def _enqueue(conn, kind: str, key: str, payload: dict[str, Any], *, user_id: int | None, not_before: datetime,
             expires_at: datetime) -> None:
    conn.execute(
        "INSERT INTO bot_outbox (kind, dedupe_key, user_id, payload, not_before, expires_at)"
        " VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (dedupe_key) DO NOTHING",
        (kind, key, user_id, Jsonb(payload), not_before, expires_at),
    )


def _people(conn) -> dict[int, str]:
    """Связанные допущенные учётки и их часовой пояс."""
    return {int(row[0]): row[1] for row in conn.execute(
        "SELECT u.id, u.timezone FROM users u JOIN telegram_links l ON l.user_id = u.id WHERE u.admitted_at IS NOT NULL"
    ).fetchall()}


def produce(now: datetime) -> None:
    """Поставить в очередь, что накопилось: итоги по материалам, сводку недели, выход выпуска. Сбой одного вида не держит
    остальные."""
    for step in (_material_outcomes, _weekly_summary, _issue_released):
        try:
            step(now)
        except Exception:  # noqa: BLE001 - очередь бота важнее одного вида сообщений
            logger.exception("bot_outbox: %s не поставлено", step.__name__)


def _material_outcomes(now: datetime) -> None:
    outcomes = material_signals.pending_outcomes(unless=_OUTCOME_NOT_QUEUED)
    if not outcomes:
        return
    with connection.get_connection() as conn:
        people = _people(conn)
        for row in outcomes:
            if row["user_id"] not in people:
                # Автору нет Telegram: сообщать некому, итог виден в «Материалах» кабинета.
                material_signals.mark_notified(row["material_id"], row["outcome"])
                continue
            _enqueue(conn, MATERIAL_OUTCOME, f"material_outcome:{row['material_id']}:{row['outcome']}",
                     {"material_id": row["material_id"], "outcome": row["outcome"], "text": row["text"]},
                     user_id=row["user_id"], not_before=quiet_until(people[row["user_id"]], now),
                     expires_at=now + timedelta(days=PERSONAL_DAYS))
        conn.commit()


def _week_start(local: datetime) -> date:
    return local.date() - timedelta(days=local.isoweekday() - 1)


def week_label(first: date, last: date) -> str:
    if first.month == last.month:
        return f"{first.day}-{last.day} {MONTHS_GENITIVE[last.month - 1]}"
    return f"с {first.day} {MONTHS_GENITIVE[first.month - 1]} по {last.day} {MONTHS_GENITIVE[last.month - 1]}"


def _weekly_summary(now: datetime) -> None:
    settings = feedback_settings.current()
    local = now.astimezone(MSK)
    week = _week_start(local)
    hour, minute = (int(part) for part in str(settings["slice_time"]).split(":"))
    moment = datetime.combine(week + timedelta(days=int(settings["slice_weekday"]) - 1), time(hour, minute), MSK)
    key = f"weekly_summary:{week.isoformat()}"
    if local < moment or local >= moment + timedelta(days=SUMMARY_DAYS):
        return
    with connection.get_connection() as conn:
        if conn.execute("SELECT 1 FROM bot_outbox WHERE dedupe_key = %s", (key,)).fetchone():
            return
        payload = weekly_payload(conn, week - timedelta(days=7), week - timedelta(days=1))
        if not payload["cards"]:
            return
        previous = conn.execute(
            "SELECT result FROM bot_outbox WHERE kind = %s AND status = 'sent' ORDER BY id DESC LIMIT 1",
            (WEEKLY_SUMMARY,)).fetchone()
        payload["unpin"] = list(((previous[0] or {}).get("posts") or []) if previous else [])
        _enqueue(conn, WEEKLY_SUMMARY, key, payload, user_id=None, not_before=now,
                 expires_at=moment + timedelta(days=SUMMARY_DAYS))
        conn.commit()


def weekly_payload(conn, first: date, last: date) -> dict[str, Any]:
    """Сводка недели: числа новых карточек витрин за неделю (всего, сильных, полезных) и пять главных: сильные и полезные
    с наибольшим баллом. Только открытые поля."""
    window = "(s.first_seen_at AT TIME ZONE 'Europe/Moscow')::date BETWEEN %(first)s AND %(last)s"
    cur = conn.cursor(row_factory=dict_row)
    cur.execute(
        f"""
        SELECT count(*) AS total, count(*) FILTER (WHERE s.score_band = 'strong') AS strong,
               count(*) FILTER (WHERE s.score_band = 'useful') AS useful
        FROM signals s WHERE {signal_channel.VISIBLE_SQL} AND {window}
        """,
        {"first": first, "last": last},
    )
    numbers = cur.fetchone()
    cur.execute(
        f"""
        SELECT s.id FROM signals s
        WHERE {signal_channel.VISIBLE_SQL} AND {window} AND s.score_band IN ('strong', 'useful')
        ORDER BY s.score DESC, s.id LIMIT %(cards)s
        """,
        {"first": first, "last": last, "cards": WEEKLY_CARDS},
    )
    ids = [int(row["id"]) for row in cur.fetchall()]
    fields = signal_channel.open_fields(conn, ids)
    keys = ("id", "title", "theme_code", "hashtag", "score", "band")
    return {"week_from": first.isoformat(), "week_to": last.isoformat(), "label": week_label(first, last),
            "total": int(numbers["total"]), "strong": int(numbers["strong"]), "useful": int(numbers["useful"]),
            "cards": [{key: fields[one][key] for key in keys} for one in ids if one in fields]}


def _issue_released(now: datetime) -> None:
    local = now.astimezone(MSK)
    closes = local.replace(day=config.FEED_ROLLOVER_DAY, hour=0, minute=0, second=0, microsecond=0)
    if not timedelta() <= local - closes < timedelta(hours=ISSUE_NOTICE_HOURS):
        return
    month = month_key((closes.date().replace(day=1) - timedelta(days=1)).replace(day=1))
    from oiltech_digest import downloads

    issue = next((one for one in downloads.closed_issues() if one["month"] == month), None)
    if issue is None:
        return
    with connection.get_connection() as conn:
        for user_id, tz_name in _people(conn).items():
            _enqueue(conn, ISSUE_RELEASED, f"issue_released:{month}:{user_id}",
                     {"month": month, "label": month_label(parse_month(month)), "materials": issue["materials"]},
                     user_id=user_id, not_before=quiet_until(tz_name, now),
                     expires_at=closes + timedelta(days=PERSONAL_DAYS))
        conn.commit()


def claim(limit: int = 10, now: datetime | None = None) -> list[dict[str, Any]]:
    """Наполнить очередь и выдать боту, что пора отправить: личное сообщение с номером Telegram адресата и его именем
    (без имени: «коллега» решает бот) и группами, куда оно уже дошло при прошлой попытке; общее для групп; исключение
    из канала. Личное, у адресата которого больше нет связки или допуска, закрывается без отправки; личное, у адресата
    которого сейчас тихие часы, ждёт его утра; исключение номера, снова связанного с учёткой, не нужно."""
    now = now or _now()
    produce(now)
    with connection.get_connection() as conn:
        conn.execute("UPDATE bot_outbox SET status = 'expired', done_at = %s WHERE status = 'pending'"
                     " AND expires_at < %s", (now, now))
        cur = conn.cursor(row_factory=dict_row)
        cur.execute(
            """
            SELECT o.id, o.kind, o.user_id, o.payload, o.result, l.tg_user_id, u.display_name, u.admitted_at,
                   u.timezone,
                   EXISTS (SELECT 1 FROM telegram_links k WHERE o.kind = %(kick)s
                           AND k.tg_user_id = (o.payload->>'tg_user_id')::bigint) AS relinked
            FROM bot_outbox o
            LEFT JOIN telegram_links l ON l.user_id = o.user_id
            LEFT JOIN users u ON u.id = o.user_id
            WHERE o.status = 'pending' AND o.not_before <= %(now)s AND o.attempts < %(attempts)s
              AND (o.claimed_until IS NULL OR o.claimed_until < %(now)s)
            ORDER BY o.id
            LIMIT %(limit)s
            FOR UPDATE OF o SKIP LOCKED
            """,
            {"now": now, "attempts": ATTEMPTS, "limit": int(limit), "kick": CHANNEL_KICK},
        )
        items = []
        for row in cur.fetchall():
            item = _claimed(conn, row, now)
            if item is not None:
                items.append(item)
        conn.commit()
    return items


def _claimed(conn, row: dict[str, Any], now: datetime) -> dict[str, Any] | None:
    """Строка очереди, взятая боту на CLAIM_SECONDS; None: не сейчас (закрыта или ждёт утра адресата)."""
    personal = row["user_id"] is not None
    if personal and (row["tg_user_id"] is None or row["admitted_at"] is None):
        conn.execute("UPDATE bot_outbox SET status = 'skipped', done_at = %s, result = %s WHERE id = %s",
                     (now, Jsonb({"reason": "нет связки с Telegram"}), row["id"]))
        return None
    if row["kind"] == CHANNEL_KICK and row["relinked"]:
        conn.execute("UPDATE bot_outbox SET status = 'skipped', done_at = %s, result = %s WHERE id = %s",
                     (now, Jsonb({"reason": "номер снова связан с учёткой"}), row["id"]))
        return None
    if personal:
        morning = quiet_until(row["timezone"], now)
        if morning > now:  # поставлено днём, а бот забирает ночью (или это повтор): ждёт утра адресата
            conn.execute("UPDATE bot_outbox SET not_before = %s WHERE id = %s", (morning, row["id"]))
            return None
    conn.execute("UPDATE bot_outbox SET attempts = attempts + 1, claimed_until = %s WHERE id = %s",
                 (now + timedelta(seconds=CLAIM_SECONDS), row["id"]))
    item = {"id": int(row["id"]), "kind": row["kind"], "payload": row["payload"],
            "audience": "person" if personal else ("channel" if row["kind"] == CHANNEL_KICK else "groups"),
            "tg_user_id": int(row["tg_user_id"]) if personal else None,
            "name": profile_store.public_name(row["display_name"]) if personal else None}
    if personal:
        item["done_groups"] = [int(chat) for chat in ((row["result"] or {}).get("groups") or [])]
    return item


SENT, FAILED, UNDELIVERABLE = "sent", "failed", "undeliverable"


def finish(item_id: int, status: str, result: dict[str, Any] | None = None) -> bool:
    """Итог бота по сообщению: отправлено (у итога по материалу отмечается доставленный итог, у сводки недели её посты
    в группах запоминаются для реакций и открепления), сбой (повтор, пока не кончились попытки) или доставить некуда.
    False: такого сообщения нет."""
    if status not in (SENT, FAILED, UNDELIVERABLE):
        raise ValueError(f"Неизвестный итог отправки: {status!r}")
    result = result or {}
    with connection.get_connection() as conn:
        row = conn.execute("SELECT kind, payload, attempts FROM bot_outbox WHERE id = %s FOR UPDATE",
                           (item_id,)).fetchone()
        if row is None:
            return False
        kind, payload, attempts = row
        if status == FAILED and attempts < ATTEMPTS:
            conn.execute("UPDATE bot_outbox SET claimed_until = NULL, result = %s WHERE id = %s",
                         (Jsonb(result), item_id))
        else:
            conn.execute("UPDATE bot_outbox SET status = %s, done_at = now(), claimed_until = NULL, result = %s"
                         " WHERE id = %s", (status, Jsonb(result), item_id))
        if status == SENT and kind == WEEKLY_SUMMARY:
            for one in result.get("posts") or []:
                conn.execute("INSERT INTO bot_messages (chat_id, message_id, kind, ref) VALUES (%s, %s, %s, %s)"
                             " ON CONFLICT DO NOTHING",
                             (int(one["chat_id"]), int(one["message_id"]), WEEKLY_SUMMARY, payload.get("week_from")))
        conn.commit()
    if kind == MATERIAL_OUTCOME and status in (SENT, UNDELIVERABLE):
        material_signals.mark_notified(int(payload["material_id"]), str(payload["outcome"]))
    return True
