"""Поиск публикаций, которые называют мероприятие: при правке записи и раз в сутки шагом планировщика. Без ИИ.

Ищем с первого дня мероприятия и ещё полгода после конца, пока правило связи (industry_event_links) кого-то ещё пропустит.
До начала связи нет: у предстоящего экран сигналов не показывает. Карточки, статьи и ленты поиск не меняет."""

from __future__ import annotations

from datetime import timedelta
import logging
from typing import Any

from oiltech_digest import industry_event_links as rule
from oiltech_digest import industry_events
from oiltech_digest.db import industry_event_signals, industry_event_store

logger = logging.getLogger(__name__)
# Раз в сутки: цикл планировщика короче, а проход по текстам публикаций дорог.
REPEAT_HOURS = 20


def awaits(event: dict[str, Any]) -> bool:
    """Мероприятие началось, и связь после правки ещё не посчитана."""
    span = industry_events.days(event)
    return span is not None and span[0] <= industry_events.today() and event["linked_at"] is None


def link(event: dict[str, Any]) -> int | None:
    """Найти и записать публикации мероприятия; их число. Не началось, без дат или запись изменилась по дороге: None."""
    span = industry_events.days(event)
    if span is None or span[0] > industry_events.today():
        return None
    edition = rule.Edition(names=tuple(event["variants"]), starts_on=span[0], ends_on=span[1])
    since, last = rule.window(edition)
    found = []
    for row in industry_event_signals.candidates(rule.search_pattern(edition.names), since, last + timedelta(days=1)):
        place = rule.named(edition, rule.Publication(title=row["title"] or "", title_ru=row["title_ru"],
                                                     body=row["body"], day=row["day"], page=row["page"]))
        if place:
            found.append((row["kind"], int(row["id"]), place == rule.TITLE))
    return industry_event_signals.replace_links(int(event["id"]), event["updated_at"], found)


def link_saved(event_id: int) -> None:
    """Поиск сразу после правки записи, уже после ответа администратору. Сбой: связь досчитает шаг планировщика."""
    try:
        event = industry_event_store.event(event_id)
        if event is not None:
            link(event)
    except Exception:  # noqa: BLE001 - запись уже сохранена, а связь повторит шаг планировщика
        logger.exception("industry_event_linker: связь мероприятия %s не посчитана", event_id)


def step() -> tuple[list[tuple[str, int | None]], list[str]]:
    """Шаг планировщика: начавшиеся мероприятия, у которых связь не считали сутки. Имена с числом публикаций и имена тех,
    у кого поиск упал: сбой одного не держит остальных, его повторит следующий цикл."""
    done, failed = [], []
    for event in industry_event_store.to_link(industry_events.today(), repeat_hours=REPEAT_HOURS, window_days=rule.OWN_YEAR):
        try:
            done.append((event["name"], link(event)))
        except Exception:  # noqa: BLE001 - остальные мероприятия от этого сбоя не зависят
            logger.exception("industry_event_linker: связь мероприятия %s не посчитана", event["id"])
            failed.append(event["name"])
    return done, failed
