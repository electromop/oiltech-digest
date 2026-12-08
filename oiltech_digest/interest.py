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
PLACE_HEADER = "x-oiltech-place"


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
    INTEREST_EVENTS_PER_MINUTE в минуту (сверх TooMany). Сколько записано."""
    rows = [(user_id, str(event.get("kind")), place, _signal(event.get("signal_id")))
            for event in events[:cabinet_config.INTEREST_BATCH_MAX] if event.get("kind") in CLIENT_KINDS]
    if not rows:
        return 0
    with connection.get_connection() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s, %s)", (21101, int(user_id) % 2_000_000_000))
        recent = conn.execute(
            "SELECT count(*) FROM interest_events WHERE user_id = %s AND created_at > now() - interval '1 minute'",
            (user_id,),
        ).fetchone()[0]
        if int(recent) + len(rows) > cabinet_config.INTEREST_EVENTS_PER_MINUTE:
            raise TooMany(60)
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO interest_events (user_id, kind, place, signal_id) VALUES (%s, %s, %s, %s)", rows)
        conn.commit()
    return len(rows)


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


def summary(*, weeks: int = 12, now: datetime | None = None) -> dict[str, Any]:
    """Люди и действия по неделям и видам, по обществам за последние 4 недели, до и после запуска (по 4 недели)."""
    current = _week_start(now or datetime.now(MSK))
    first = current - timedelta(weeks=max(1, weeks) - 1)
    since = datetime.combine(first, datetime.min.time(), tzinfo=MSK)
    with connection.get_connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        cur.execute(
            f"""
            WITH actions AS ({_ACTIONS_SQL})
            SELECT a.user_id, a.kind, a.created_at, s.name AS society
            FROM actions a
            LEFT JOIN users u ON u.id = a.user_id
            LEFT JOIN societies s ON s.id = u.society_id
            """,
            {"since": since},
        )
        rows = cur.fetchall()
        # Место знают только события интереса: действия с местом пишет сервер, просмотры шлёт клиент.
        cur.execute("SELECT place, created_at FROM interest_events WHERE created_at >= %(since)s", {"since": since})
        placed = cur.fetchall()
    by_week: dict[date, dict[str, Any]] = {
        first + timedelta(weeks=index): {"people": set(), "kinds": {}, "places": {}} for index in range(weeks)}
    societies: dict[str, dict[str, Any]] = {}
    recent = current - timedelta(weeks=3)
    for row in rows:
        week = _week_start(row["created_at"])
        if week not in by_week:
            continue
        bucket = by_week[week]
        if row["user_id"] is not None:
            bucket["people"].add(row["user_id"])
        bucket["kinds"][row["kind"]] = bucket["kinds"].get(row["kind"], 0) + 1
        if week >= recent:
            name = row["society"] or "Без общества"
            entry = societies.setdefault(name, {"people": set(), "actions": 0})
            entry["actions"] += 1
            if row["user_id"] is not None:
                entry["people"].add(row["user_id"])
    for row in placed:
        week = _week_start(row["created_at"])
        if week in by_week:
            places = by_week[week]["places"]
            places[row["place"]] = places.get(row["place"], 0) + 1
    launch = launch_date()
    weeks_out = [{"week": week.isoformat(), "people": len(bucket["people"]), "kinds": bucket["kinds"],
                  "places": bucket["places"], "after_launch": bool(launch and week >= _monday(launch))}
                 for week, bucket in sorted(by_week.items())]
    return {
        "launch_date": launch.isoformat() if launch else None,
        "kinds": KINDS,
        "weeks": weeks_out,
        "societies": sorted(({"society": name, "people": len(entry["people"]), "actions": entry["actions"]}
                             for name, entry in societies.items()), key=lambda item: (-item["actions"], item["society"])),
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
