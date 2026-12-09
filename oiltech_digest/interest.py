"""События интереса: что люди делают на платформе, в кабинете и в боте, и раздел «Интерес» в «Статистике».

Событие: учётка, вид действия, место (cabinet, site, bot), сигнал, время. Просмотры шлёт клиент пачкой (CLIENT_KINDS);
действия (обратная связь, «в дайджест», материал, скачивание) пишет сервер там, где они случаются, чтобы не считать
их дважды. Запись события никогда не роняет само действие. Место: токен кабинета, иначе заголовок X-Oiltech-Place от
телефонной раскладки, иначе сайт. Хранятся INTEREST_RETENTION_DAYS дней (maintenance-cleanup).

Раздел «Интерес» (только администратору): люди и действия по неделям, по видам и по обществам, до и после запуска
кабинета. До запуска событий нет, поэтому обратная связь, «в дайджест» и материалы считаются по их собственным
записям (журнал отметок, материалы), а просмотры только с запуска."""

from __future__ import annotations

from datetime import date, datetime, timedelta
import logging
from typing import Any

from psycopg.rows import dict_row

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
    "thanks": "Благодарность",
}
# Что шлёт клиент: просмотры и «Отправить коллеге». Остальное пишет сервер.
CLIENT_KINDS = frozenset({"open_cabinet", "open_card", "share_card"})
PLACES = ("cabinet", "site", "bot")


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
    if kind not in KINDS or place not in PLACES or (user_id is None and tg_user_id is None):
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


# --- раздел «Интерес» --------------------------------------------------------------------------------------------------

# Действия людей одной таблицей: обратная связь и «в дайджест» из журнала отметок, материалы, события интереса. Неделя по
# Москве с понедельника.
_ACTIONS_SQL = """
SELECT sfe.user_id, CASE WHEN sfe.event_type = 'added_to_digest' THEN 'digest_mark' ELSE 'feedback_saved' END AS kind,
       sfe.created_at
FROM signal_feedback_events sfe
WHERE sfe.user_id IS NOT NULL AND sfe.created_at >= %(since)s
  AND (sfe.event_type = 'added_to_digest' OR (sfe.event_type = 'comment_added'
       AND (COALESCE(sfe.verdict, '') <> '' OR COALESCE(sfe.reason, '') <> '' OR COALESCE(sfe.comment, '') <> '')))
UNION ALL
SELECT m.user_id, 'material_sent', m.created_at
FROM colleague_materials m
WHERE m.created_at >= %(since)s
UNION ALL
SELECT e.user_id, e.kind, e.created_at
FROM interest_events e
WHERE e.created_at >= %(since)s AND e.kind NOT IN ('feedback_saved', 'digest_mark', 'material_sent')
"""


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


def _week_start(moment: datetime) -> date:
    day = moment.astimezone(MSK).date()
    return day - timedelta(days=day.weekday())


# Неделя по Москве с понедельника (date_trunc('week') в PostgreSQL начинает с понедельника).
_WEEK_SQL = "(date_trunc('week', {column} AT TIME ZONE 'Europe/Moscow'))::date"


def summary(*, weeks: int = 12, now: datetime | None = None) -> dict[str, Any]:
    """Люди и действия по неделям и видам, по обществам за последние 4 недели, до и после запуска (по 4 недели).
    Считает база группировкой: в память приходят итоги, а не строки событий."""
    current = _week_start(now or datetime.now(MSK))
    first = current - timedelta(weeks=max(1, weeks) - 1)
    since = datetime.combine(first, datetime.min.time(), tzinfo=MSK)
    recent = current - timedelta(weeks=3)
    recent_since = datetime.combine(recent, datetime.min.time(), tzinfo=MSK)
    week = _WEEK_SQL.format(column="a.created_at")
    params = {"since": since, "recent": recent_since}
    with connection.get_connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        cur.execute(f"WITH actions AS ({_ACTIONS_SQL}) SELECT {week} AS week, a.kind, count(*) AS n"
                    " FROM actions a GROUP BY 1, 2", params)
        kinds = cur.fetchall()
        cur.execute(f"WITH actions AS ({_ACTIONS_SQL}) SELECT {week} AS week, count(DISTINCT a.user_id) AS people"
                    " FROM actions a WHERE a.user_id IS NOT NULL GROUP BY 1", params)
        people = {row["week"]: int(row["people"]) for row in cur.fetchall()}
        # Место знают только события интереса: действия с местом пишет сервер, просмотры шлёт клиент.
        cur.execute(f"SELECT {_WEEK_SQL.format(column='created_at')} AS week, place, count(*) AS n"
                    " FROM interest_events WHERE created_at >= %(since)s GROUP BY 1, 2", params)
        places = cur.fetchall()
        cur.execute(
            f"""
            WITH actions AS ({_ACTIONS_SQL})
            SELECT COALESCE(s.name, 'Без общества') AS society, count(DISTINCT a.user_id) AS people, count(*) AS actions
            FROM actions a
            LEFT JOIN users u ON u.id = a.user_id
            LEFT JOIN societies s ON s.id = u.society_id
            WHERE a.created_at >= %(recent)s
            GROUP BY 1
            """,
            params,
        )
        societies = [{"society": row["society"], "people": int(row["people"]), "actions": int(row["actions"])}
                     for row in cur.fetchall()]
    by_week: dict[date, dict[str, Any]] = {
        first + timedelta(weeks=index): {"kinds": {}, "places": {}} for index in range(weeks)}
    for row in kinds:
        if row["week"] in by_week:
            by_week[row["week"]]["kinds"][row["kind"]] = int(row["n"])
    for row in places:
        if row["week"] in by_week:
            by_week[row["week"]]["places"][row["place"]] = int(row["n"])
    launch = launch_date()
    weeks_out = [{"week": day.isoformat(), "people": people.get(day, 0), "kinds": bucket["kinds"],
                  "places": bucket["places"], "after_launch": bool(launch and day >= _monday(launch))}
                 for day, bucket in sorted(by_week.items())]
    return {
        "launch_date": launch.isoformat() if launch else None,
        "kinds": KINDS,
        "weeks": weeks_out,
        "societies": sorted(societies, key=lambda item: (-item["actions"], item["society"])),
        "before_after": _before_after(weeks_out, launch),
    }


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _before_after(weeks: list[dict[str, Any]], launch: date | None) -> dict[str, Any] | None:
    """Среднее в неделю за 4 недели до запуска и 4 недели после (неделя запуска считается «после»)."""
    if launch is None:
        return None
    start = _monday(launch)
    before = [week for week in weeks if date.fromisoformat(week["week"]) < start][-4:]
    after = [week for week in weeks if date.fromisoformat(week["week"]) >= start][:4]

    def average(items: list[dict[str, Any]]) -> dict[str, Any]:
        if not items:
            return {"weeks": 0}
        result: dict[str, Any] = {"weeks": len(items),
                                  "people": round(sum(item["people"] for item in items) / len(items), 1)}
        for kind in ("feedback_saved", "digest_mark", "material_sent"):
            result[kind] = round(sum(item["kinds"].get(kind, 0) for item in items) / len(items), 1)
        return result

    return {"before": average(before), "after": average(after)}
