"""Общее журнала ОС без зависимостей от его модулей: отказ и «нет такого» для ответа API, статусы словами и шаг пути
строки. Модули действий журнала (правила агентов, сторож, отмена, правки участников) берут их отсюда, а не из
feedback_journal, который сам их собирает в строки."""

from __future__ import annotations

from typing import Any

from oiltech_digest.db.feedback_store import (APPLIED_STATUS, APPROVED, DISMISSED, DONE, MODIFIED, PENDING, STALE,
                                              UNDONE)

STATUS_RU = {DONE: "сделано", PENDING: "ждёт решения", APPROVED: "согласовано", MODIFIED: "изменено",
             DISMISSED: "отклонено", APPLIED_STATUS: "применено", UNDONE: "отменено", STALE: "устарело",
             "refused": "не применено"}


class JournalRefused(Exception):
    """Действие в журнале не выполнено: причина словами для ответа (409)."""


class JournalNotFound(Exception):
    pass


def step(label: str, at: Any, author: str | None) -> dict[str, Any]:
    """Шаг пути строки журнала: что произошло, когда и кто."""
    return {"label": label, "at": iso(at), "author": author}


def iso(value: Any) -> str | None:
    return value.isoformat() if hasattr(value, "isoformat") else value
