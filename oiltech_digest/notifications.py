"""Колокольчик: уведомления человека на сайте и в кабинете. Бот их не присылает.

Видов пять. У первых двух есть срок, они горят, пока дело не сделано, срок не вышел и человек не убрал строку; остальные к
сведению, они гаснут, когда список посмотрели и закрыли. Строки заводит шаг планировщика (step), текст и состояние
собирает чтение (listing): дело сделал один администратор, и у другого оно погасло без шага. У человека видна последняя
строка каждого вида, у материалов последняя по каждому. Виды для администраторов отбираются по роли при каждом чтении."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
import os
from typing import Any

from oiltech_digest import config as _config  # noqa: F401  (загружает .env до чтения переменной ниже)
from oiltech_digest import notifications_issue as issue
from oiltech_digest import notifications_materials as materials
from oiltech_digest import notifications_rules as rules
from oiltech_digest import notifications_sources as sources
from oiltech_digest.db import connection
from oiltech_digest.db import notifications_store as store
from oiltech_digest.feed_window import MSK
from oiltech_digest.notifications_base import (CLOSE, DECIDE, DUE, ISSUE, MATERIAL, NEW, SEEN, SOURCES, Event, Planned,
                                               Shown, bind, day, left)

logger = logging.getLogger(__name__)

# Момент запуска (ГГГГ-ММ-ДД или с временем; без пояса: по Москве): уведомления дают только события после него. Пусто:
# колокольчика на экране нет, шаг ничего не делает.
SINCE = os.environ.get("NOTIFICATIONS_SINCE", "").strip()
# Строк в ответе.
LIMIT = 50


@dataclass(frozen=True)
class Kind:
    """Вид уведомления: как он назван в печати шага, что делает шаг (сколько строк завёл) и как строка выглядит сейчас
    (None: показывать нечего). refresh: что шаг обновляет в заведённых строках, если считать это при чтении долго."""

    name: str
    label: str
    step: Callable[[Any, datetime, datetime], int]
    show: Callable[[Any, dict[str, Any], int, datetime], Shown | None]
    admin_only: bool = False
    refresh: Callable[[Any, datetime], None] | None = None


def _scheduled(planned: Callable[[Any, datetime], list[Planned]],
               build: Callable[[Any, Planned, datetime], Event | None]) -> Callable[[Any, datetime, datetime], int]:
    """Шаг вида по расписанию: событие заводится один раз, не раньше своего момента и запуска колокольчика; пропущенное
    шаг догоняет, пока не вышел его срок. Получателей выбирает build, и только тогда, когда событие заводится; он знает
    и момент запуска."""
    def step(conn, now: datetime, since: datetime) -> int:
        rows = 0
        for one in planned(conn, now):
            if not since <= one.at <= now < one.until or store.announced(conn, one.key):
                continue
            event = build(conn, one, since)
            rows += store.announce(conn, event) if event else 0
        return rows
    return step


KINDS = (
    Kind(CLOSE, "закрывается выпуск", _scheduled(issue.planned_closing, issue.build_closing), issue.show_closing,
         refresh=issue.refresh_closing),
    Kind(DECIDE, "предложения правил", _scheduled(rules.planned, rules.build), rules.show, admin_only=True),
    Kind(ISSUE, "вышел выпуск", _scheduled(issue.planned_release, issue.build_release), issue.show_release),
    Kind(MATERIAL, "решения по материалам", materials.step, materials.show),
    Kind(SOURCES, "неполадки источников", _scheduled(sources.planned, sources.build), sources.show, admin_only=True),
)
_BY_NAME = {kind.name: kind for kind in KINDS}


def started(now: datetime) -> datetime | None:
    """Момент запуска, если он наступил; настройки нет или она не дата: None, колокольчика нет."""
    if not SINCE:
        return None
    try:
        since = datetime.fromisoformat(SINCE)
    except ValueError:
        logger.warning("notifications: NOTIFICATIONS_SINCE не дата: %s", SINCE)
        return None
    since = since if since.tzinfo else since.replace(tzinfo=MSK)
    return since if since <= now else None


def step() -> tuple[dict[str, int], list[str]]:
    """Шаг планировщика: сколько строк каждого вида заведено и какие виды упали. Каждый вид своей транзакцией: сбой одного
    не мешает остальным, его повторит следующий цикл."""
    with connection.get_connection() as conn:
        now = store.clock(conn)
    since = started(now)
    created: dict[str, int] = {}
    failed: list[str] = []
    for kind in KINDS if since else ():
        try:
            with connection.get_connection() as conn:
                store.without_jit(conn)
                rows = kind.step(conn, now, since)
                if kind.refresh:
                    kind.refresh(conn, now)
                conn.commit()
            created[kind.label] = rows
        except Exception:  # noqa: BLE001 - остальные виды от этого сбоя не зависят
            logger.exception("notifications: шаг вида %s упал", kind.name)
            failed.append(kind.label)
    return created, failed


def listing(user: dict[str, Any]) -> dict[str, Any]:
    """Список человека, свежие сверху, и число на колокольчике: сколько строк горит и сколько новых."""
    admin = (user.get("role") or "user") == "admin"
    with connection.get_connection() as conn:
        store.without_jit(conn)
        now = store.clock(conn)
        items = []
        for row in store.latest(conn, int(user["id"]), LIMIT) if started(now) else ():
            kind = _BY_NAME.get(row["kind"])
            shown = kind.show(conn, row, int(user["id"]), now) if kind and (admin or not kind.admin_only) else None
            if shown is not None:
                items.append(_item(row, shown, now))
    items.sort(key=lambda one: (one["at"], one["id"]), reverse=True)
    return {"now": now.astimezone(MSK).isoformat(timespec="seconds"), "items": items,
            "count": sum(one["state"] in (DUE, NEW) for one in items)}


def _item(row: dict[str, Any], shown: Shown, now: datetime) -> dict[str, Any]:
    """Строка ответа. until: последний день, когда дело ещё можно сделать, словами."""
    due = shown.deadline
    return {"id": int(row["id"]), "kind": row["kind"], "at": row["event_at"].astimezone(MSK).isoformat(timespec="seconds"),
            "title": bind(shown.title), "text": bind(shown.text),
            "lines": [{"name": name, "state": bind(state)} for name, state in shown.lines],
            "left": bind(left(due, now)) if due else None,
            "until": bind(day((due - timedelta(minutes=1)).astimezone(MSK).date())) if due else None,
            "deadline": due.astimezone(MSK).isoformat(timespec="seconds") if due else None,
            "action": vars(shown.action) if shown.action else None,
            "state": shown.state or (NEW if row["seen_at"] is None else SEEN)}
