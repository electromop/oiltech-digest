"""События интереса: что люди делают на платформе, в кабинете и в боте, и раздел «Интерес» в «Статистике».

Событие: учётка, вид действия, место (cabinet, site, bot), сигнал, время. Просмотры шлёт клиент пачкой (CLIENT_KINDS);
действия (обратная связь, «в дайджест», материал, скачивание) пишет сервер там, где они случаются, чтобы не считать
их дважды. Запись события никогда не роняет само действие. Место: токен кабинета, иначе заголовок X-Oiltech-Place от
телефонной раскладки, иначе сайт. Хранятся INTEREST_RETENTION_DAYS дней (maintenance-cleanup).

В «Статистике» (db/analytics.py) события дают просмотры и место по периоду; работу людей (обратная связь, «в
дайджест», материалы) «Статистика» считает по их собственным записям: до запуска кабинета событий нет."""

from __future__ import annotations

from datetime import date
import logging
from typing import Any

from oiltech_digest import cabinet_config
from oiltech_digest.db import connection
from oiltech_digest.feed_window import MSK

logger = logging.getLogger(__name__)

KINDS: dict[str, str] = {
    "open_cabinet": "Открыл кабинет",
    "open_card": "Открыл карточку",
    "share_card": "Отправил коллеге",
    "feedback_saved": "Сохранил обратную связь",
    "digest_mark": "«В дайджест»",
    "material_sent": "Прислал материал",
    "collection_add": "«В подборку»",
    "file_download": "Скачал файл",
    "summary_button": "Кнопка сводки недели",
    "block_button": "Кнопка личного блока",
    "bot_reaction": "Реакция на сообщение бота",
    "channel_button": "Кнопка оценки в канале",
    "channel_join": "Вступил в канал",
    "channel_reaction": "Реакция в канале",
    "thanks": "Благодарность",
}
# Что шлёт клиент: просмотры и «Отправить коллеге». Остальное пишет сервер.
CLIENT_KINDS = frozenset({"open_cabinet", "open_card", "share_card"})
PLACES = ("cabinet", "site", "bot")
# Реакции в канале анонимны: Telegram сообщает только их число, поэтому событие пишется без учётки и номера.
ANONYMOUS_KINDS = frozenset({"channel_reaction"})


class TooMany(Exception):
    def __init__(self, retry_after: int) -> None:
        super().__init__("слишком много событий")
        self.retry_after = retry_after


def place_of(user: dict[str, Any] | None, header: str | None) -> str:
    """Место события: токен кабинета: кабинет; телефонная раскладка в браузере шлёт заголовок; иначе сайт."""
    if (user or {}).get("session_kind") == "cabinet":
        return "cabinet"
    return "cabinet" if (header or "").strip().lower() == "cabinet" else "site"


def record(user_id: int | None, kind: str, place: str, *, signal_id: int | None = None,
           tg_user_id: int | None = None) -> None:
    """Записать одно событие действия. Сбой записи действие не роняет: в журнал, и дальше."""
    if kind not in KINDS or place not in PLACES or (user_id is None and tg_user_id is None
                                                     and kind not in ANONYMOUS_KINDS):
        logger.warning("interest: событие не записано: вид %s, место %s", kind, place)
        return
    try:
        with connection.get_connection() as conn:
            conn.execute(
                "INSERT INTO interest_events (user_id, tg_user_id, kind, place, signal_id) VALUES (%s, %s, %s, %s, %s)",
                (user_id, tg_user_id, kind, place, signal_id),
            )
            conn.commit()
    except Exception:  # noqa: BLE001 - интерес считается, действие человека важнее
        logger.warning("interest: событие %s не записано", kind, exc_info=True)


def record_anonymous(kind: str, place: str, *, signal_id: int | None, count: int) -> int:
    """Несколько анонимных событий одного вида одной вставкой (реакции на пост канала). Сколько записано."""
    if kind not in ANONYMOUS_KINDS or place not in PLACES or count <= 0:
        return 0
    try:
        with connection.get_connection() as conn:
            conn.execute("INSERT INTO interest_events (kind, place, signal_id)"
                         " SELECT %s, %s, %s FROM generate_series(1, %s)", (kind, place, signal_id, int(count)))
            conn.commit()
    except Exception:  # noqa: BLE001 - интерес считается, действие человека важнее
        logger.warning("interest: события %s не записаны", kind, exc_info=True)
        return 0
    return int(count)


def record_batch(user_id: int, place: str, events: list[dict[str, Any]]) -> int:
    """Пачка событий от клиента: только CLIENT_KINDS, не больше INTEREST_BATCH_MAX, учётке не больше
    INTEREST_EVENTS_PER_MINUTE в минуту и INTEREST_EVENTS_PER_DAY в сутки (сверх TooMany). «Открыл карточку» той же
    карточки чаще раза в минуту не пишется: это одно открытие. Сколько записано."""
    rows = [(user_id, str(event.get("kind")), place, _signal(event.get("signal_id")))
            for event in events[:cabinet_config.INTEREST_BATCH_MAX] if event.get("kind") in CLIENT_KINDS]
    if not rows:
        return 0
    with connection.get_connection() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s, %s)", (21101, int(user_id) % 2_000_000_000))
        minute, day = conn.execute(
            "SELECT count(*) FILTER (WHERE created_at > now() - interval '1 minute'), count(*)"
            " FROM interest_events WHERE user_id = %s AND created_at > now() - interval '1 day'",
            (user_id,),
        ).fetchone()
        if int(minute) + len(rows) > cabinet_config.INTEREST_EVENTS_PER_MINUTE:
            raise TooMany(60)
        if int(day) + len(rows) > cabinet_config.INTEREST_EVENTS_PER_DAY:
            raise TooMany(3600)
        opened = {row[0] for row in conn.execute(
            "SELECT DISTINCT signal_id FROM interest_events WHERE user_id = %s AND kind = 'open_card'"
            " AND created_at > now() - interval '1 minute' AND signal_id IS NOT NULL",
            (user_id,),
        ).fetchall()}
        fresh = []
        for row in rows:
            if row[1] == "open_card" and row[3] is not None:
                if row[3] in opened:
                    continue
                opened.add(row[3])
            fresh.append(row)
        if fresh:
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO interest_events (user_id, kind, place, signal_id) VALUES (%s, %s, %s, %s)", fresh)
        conn.commit()
    return len(fresh)


def _signal(value: Any) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if 0 < number < 2**62 else None


def prune() -> int:
    with connection.get_connection() as conn:
        deleted = conn.execute("DELETE FROM interest_events WHERE created_at < now() - make_interval(days => %s)",
                               (cabinet_config.INTEREST_RETENTION_DAYS,)).rowcount
        conn.commit()
    return int(deleted or 0)


def count_prunable() -> int:
    with connection.get_connection() as conn:
        row = conn.execute("SELECT count(*) FROM interest_events WHERE created_at < now() - make_interval(days => %s)",
                           (cabinet_config.INTEREST_RETENTION_DAYS,)).fetchone()
    return int(row[0])


# --- «Статистика» ------------------------------------------------------------------------------------------------------

def launch_date() -> date | None:
    """День запуска кабинета: из настройки, иначе день первого события из кабинета или бота."""
    if cabinet_config.CABINET_LAUNCH_DATE:
        try:
            return date.fromisoformat(cabinet_config.CABINET_LAUNCH_DATE)
        except ValueError:
            logger.warning("interest: CABINET_LAUNCH_DATE не дата ГГГГ-ММ-ДД: %s", cabinet_config.CABINET_LAUNCH_DATE)
    with connection.get_connection() as conn:
        row = conn.execute(
            "SELECT min(created_at) FROM interest_events WHERE place IN ('cabinet', 'bot')").fetchone()
    return row[0].astimezone(MSK).date() if row and row[0] else None
