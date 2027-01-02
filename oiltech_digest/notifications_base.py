"""Основа колокольчика: виды уведомлений, событие, по которому шаг заводит строки, показанная строка и слова о сроках.

Уведомлением называем строку списка у одного человека, напоминанием уведомление о деле со сроком."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
import math
import re
from typing import Any

from oiltech_digest import feed_window
from oiltech_digest.feed_window import MONTHS_GENITIVE
from oiltech_digest.processing.digest_materials import plural

CLOSE, DECIDE, ISSUE, MATERIAL, SOURCES = "close", "decide", "issue", "material", "sources"
# Состояние строки: горит (дело не сделано, срок не вышел), новое (человек ещё не смотрел), просмотрено, погасло. Первые
# два входят в число на колокольчике.
DUE, NEW, SEEN, PAST = "due", "new", "seen", "past"
# Столько шаг догоняет пропущенное событие без срока.
CATCH_UP = timedelta(days=7)


@dataclass(frozen=True)
class Planned:
    """Событие по расписанию: ключ, плановый момент, до какого времени шаг заводит его с опозданием и месяц, если оно о
    выпуске."""

    key: str
    at: datetime
    until: datetime
    month: str = ""


@dataclass(frozen=True)
class Event:
    """Событие, о котором шаг сообщает: кому и что сказать. Ключ не даёт завести его второй раз."""

    kind: str
    key: str
    at: datetime
    users: Sequence[int]
    subject: str = ""
    due_at: datetime | None = None
    data: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Action:
    """Кнопка строки: адрес собирает код из вида и номера. phone: раздел есть и в кабинете."""

    label: str
    url: str
    phone: bool = True


@dataclass(frozen=True)
class Shown:
    """Как строка выглядит сейчас. state: состояние напоминания; пусто: к сведению, решает просмотр. lines: пары «имя и
    состояние». deadline: срок дела, пока оно горит."""

    title: str
    text: str = ""
    action: Action | None = None
    state: str | None = None
    lines: Sequence[tuple[str, str]] = ()
    deadline: datetime | None = None


def month_name(month: str) -> str:
    """«2026-09» словом: «сентябрь»."""
    return feed_window.month_label(feed_window.parse_month(month)).split()[0]


def day(value: date) -> str:
    return f"{value.day} {MONTHS_GENITIVE[value.month - 1]}"


def since_day(value: date) -> str:
    """С какого дня: «с 19 декабря», «со 2 декабря»."""
    return f"{'со' if value.day == 2 else 'с'} {day(value)}"


def left(until: datetime, now: datetime) -> str:
    """Остаток срока: «осталось 9 дней». Счёт тот же, что на экране «Обратная связь» (timeLeft в wording.ts): часы до
    ближайшего целого, дни без остатка; иначе в двух местах стояли бы разные дни."""
    hours = max(0, math.floor((until - now).total_seconds() / 3600 + 0.5))
    n, words = (hours // 24, ("день", "дня", "дней")) if hours >= 24 else (hours, ("час", "часа", "часов"))
    return f"{plural(n, 'остался', 'осталось', 'осталось')} {n} {plural(n, *words)}"


def bind(text: str) -> str:
    """При переносе строки число не отрывается от своего слова, а предлог и союз не повисают в её конце."""
    text = re.sub(r"(?<![:\d])(\d+) (?=[а-яё])", "\\1\u00a0", text)
    return re.sub(r"(?<![\w-])([А-Яа-яЁё]{1,2}) (?=\S)", "\\1\u00a0", text)
