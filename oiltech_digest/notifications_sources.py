"""Уведомление администраторам «Неполадки источников», по понедельникам в 9:00.

В строке включённые источники, у которых тревогу сторожа подтвердили после запуска колокольчика и не меньше трёх дней
назад (дни календарные, по Москве). Строка приходит, только если среди них есть поломка, о которой ещё не сообщали, и
называет все. Список при чтении сверяется с проверками: починившийся источник из него пропадает, сломавшийся на неделе
ждёт своего понедельника. «Всего с тревогой» считается так же, как фильтр сторожа на экране «Источники»."""

from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import Any

from oiltech_digest.db import notifications_store as store
from oiltech_digest.db import source_watch_store
from oiltech_digest.feed_window import MSK
from oiltech_digest.notifications_base import CATCH_UP, SOURCES, Action, Event, Planned, Shown, day, since_day
from oiltech_digest.processing.digest_materials import plural

REPORT_TIME, HOLDS_DAYS, NAMED = time(9), 3, 5
# Память шага: о какой поломке источника уже сообщили.
_SOURCE = "source"
# Что с источником, продолжением его имени. Застывшая лента и смена вёрстки случились в этот день, остальное длится с
# него. Вид тревоги, которого здесь ещё нет, назван общими словами.
_TROUBLE = {"silent": "молчит {}", "feed_failed": "не открывается {}", "feed_empty": "отдаёт пустую ленту {}",
            "feed_misses": "лента пропускает статьи {}", "same_text": "один текст у разных статей {}",
            "article_drift": "статьи извлекаются иначе {}"}
_UNNAMED = "есть неполадка {}"
_HAPPENED = {"feed_frozen": "лента застыла {}", "layout_changed": "сменилась вёрстка {}"}


def planned(_conn, now: datetime) -> list[Planned]:
    local = now.astimezone(MSK)
    at = datetime.combine(local.date() - timedelta(days=local.isoweekday() - 1), REPORT_TIME, MSK)
    if at > local:
        at -= timedelta(days=7)
    return [Planned(f"{SOURCES}:{at:%Y-%m-%d}", at, at + CATCH_UP)]


def build(conn, planned: Planned, since: datetime) -> Event | None:
    found = [one for one in source_watch_store.open_breaks(conn) if one["confirmed_at"] >= since
             and (planned.at.date() - one["confirmed_at"].astimezone(MSK).date()).days >= HOLDS_DAYS]
    fresh = [one for one in found if store.remember(conn, _SOURCE, str(one["source_id"]), str(one["check_id"]))]
    if not fresh:
        return None
    return Event(SOURCES, planned.key, planned.at, store.admitted(conn, admins=True),
                 data={"checks": [one["check_id"] for one in found]})


def show(conn, row: dict[str, Any], _user_id: int, _now: datetime) -> Shown | None:
    told = set(row["data"]["checks"])
    broken = [one for one in source_watch_store.open_breaks(conn) if one["check_id"] in told]
    if not broken:
        return None
    n, rest = len(broken), len(broken) - NAMED
    text = f"Ещё у {rest} {plural(rest, 'источника', 'источников', 'источников')}. " if rest > 0 else ""
    return Shown(f"Неполадки у {n} {plural(n, 'источника', 'источников', 'источников')} дольше 3 дней",
                 f"{text}Всего с тревогой {source_watch_store.alarms_now(conn)}.",
                 Action("Открыть источники", "?screen=sources&problem=watch", phone=False),
                 lines=[(one["name"], _trouble(one)) for one in broken[:NAMED]])


def _trouble(one: dict[str, Any]) -> str:
    """У молчащего источника день последней публикации, у остальных день первой тревожной проверки."""
    verdict = one["verdict"]
    at = ((one["published_at"] if verdict == "silent" else None) or one["first_at"]).astimezone(MSK).date()
    if verdict in _HAPPENED:
        return _HAPPENED[verdict].format(day(at))
    return _TROUBLE.get(verdict, _UNNAMED).format(since_day(at))
