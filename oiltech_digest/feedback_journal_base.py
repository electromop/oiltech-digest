"""Общее журнала ОС без зависимостей от его модулей: отказ и «нет такого» для ответа API, статусы словами и время для
ответа."""

from __future__ import annotations

from typing import Any

from oiltech_digest.db.feedback_store import (APPLIED_STATUS, APPROVED, DISMISSED, DONE, PENDING, STALE, UNDONE)

STATUS_RU = {DONE: "сделано", PENDING: "ждёт решения", APPROVED: "согласовано", DISMISSED: "отклонено",
             APPLIED_STATUS: "применено", UNDONE: "отменено", STALE: "устарело", "refused": "не применено"}


class JournalRefused(Exception):
    """Действие в журнале не выполнено: причина словами для ответа (409)."""


class JournalNotFound(Exception):
    pass


def iso(value: Any) -> str | None:
    return value.isoformat() if hasattr(value, "isoformat") else value
