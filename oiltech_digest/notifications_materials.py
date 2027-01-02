"""Уведомление автору «Решение по вашему материалу».

Итог «Отбора» тот же, что сообщает бот (material_signals), но дошёл ли он до человека через бота, здесь не важно. Время
итога база хранит не всегда, поэтому событием считается итог, которого шаг ещё не видел, и момент события это время шага.
Итоги, которые были до запуска, первый шаг после него запоминает и строк по ним не заводит. Автор без допуска строки не
получает и потом."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from oiltech_digest import material_signals, summary_text
from oiltech_digest.db import notifications_store as store
from oiltech_digest.notifications_base import MATERIAL, Action, Event, Shown

# Название длиннее сокращается по слову: за ним в строке стоит причина, и она должна быть видна вся.
TITLE_CHARS = 80
_LAUNCH = "launch"
_TAKEN = {"technology": "в технологический радар", "business": "в бизнес-ленту"}


def step(conn, now: datetime, since: datetime) -> int:
    first = store.remember(conn, _LAUNCH, MATERIAL, since.isoformat())
    admitted, rows = set(store.admitted(conn)), 0
    for one in material_signals.outcomes(conn):
        number = str(one["id"])
        fresh = store.remember(conn, MATERIAL, number, one["outcome"])
        if fresh and not first and not one["silent"] and one["user_id"] in admitted:
            rows += store.announce(conn, Event(MATERIAL, f"{MATERIAL}:{number}:{now.isoformat()}", now, [one["user_id"]],
                                               subject=number, data={"outcome": one["outcome"]}))
    return rows


def show(conn, row: dict[str, Any], _user_id: int, _now: datetime) -> Shown | None:
    """Материал удалили, его карточку (у склеенной главную) убрали люди или сняли с платформы: сказать больше нечего."""
    found = conn.execute(
        """
        SELECT m.title, s.human_removal IS NOT NULL OR s.archived_at IS NOT NULL
        FROM colleague_materials m LEFT JOIN signals own ON own.id = m.signal_id
        LEFT JOIN signals s ON s.id = COALESCE(own.merged_into_signal_id, own.id)
        WHERE m.id = %s
        """, (int(row["subject"]),)).fetchone()
    if found is None or found[1]:
        return None
    title, text = _said(*str(row["data"]["outcome"]).partition(":")[::2])
    named = found[0] if len(found[0]) <= TITLE_CHARS else summary_text.clipped(found[0], TITLE_CHARS)
    return Shown(title, f"«{named}».{text}",
                 Action("Открыть материал", f"?screen=colleague-materials&material={int(row['subject'])}"))


def _said(kind: str, value: str) -> tuple[str, str]:
    if kind == "accept" and value in _TAKEN:
        return f"Ваш материал взят {_TAKEN[value]}", ""
    if kind == "accept":
        return "Ваш материал взят на платформу", " Он в разделе «Другое», в ленты такие не идут."
    if kind == "reject":
        reason = material_signals.reject_reasons().get(value)
        return "Ваш материал не взят", f" Причина отказа «{reason}»." if reason else ""
    return "По вашему материалу решения нет", " «Отбор» не ответил, материал сохранён на платформе."
