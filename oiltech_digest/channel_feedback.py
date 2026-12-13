"""Кнопки оценки под постом канала сигналов («Сильный», «Полезный», «Наблюдать», «Шум»).

Нажатие пишет отметку обратной связи от связанной учётки нажавшего тем же путём, что форма на сайте
(signal_feedback.record_feedback): у администратора поле оценки действует сразу («Шум» убирает карточку в «Убрано
людьми»), у участника отметка ждёт решения администратора, как на сайте. Несвязанному номеру и по карточке, которой нет
в витринах, отметки нет: бот предлагает связать учётку или пишет, что карточка снята. То же нажатие ещё раз в течение
минуты отметку не двоит. Нажатие и отметка пишутся событиями интереса с местом «бот»."""

from __future__ import annotations

from typing import Any

from oiltech_digest import cabinet_share, interest
from oiltech_digest import colleague_materials as cm
from oiltech_digest.db import connection, telegram_links_store

VERDICTS = ("strong_signal", "approved", "watch_later", "reject")
REPEAT_SECONDS = 60
_SHORT = {value: short for value, short, _full in cm.VERDICTS}


def press(tg_user_id: int, signal_id: int, verdict: str) -> dict[str, Any]:
    """Нажатие кнопки оценки: saved и подпись оценки, removed (карточка убрана отметкой администратора), repeat (то же
    нажатие только что было); без отметки: saved False и причина (unlinked, gone)."""
    if verdict not in VERDICTS:
        raise ValueError(f"Оценка не из кнопок канала: {verdict!r}")
    person = telegram_links_store.user_of_telegram(int(tg_user_id))
    if person is None or person.get("admitted_at") is None:
        return {"ok": True, "saved": False, "reason": "unlinked"}
    if cabinet_share.open_fields(int(signal_id)) is None:
        return {"ok": True, "saved": False, "reason": "gone"}
    user_id = int(person["id"])
    answer = {"ok": True, "saved": True, "verdict": verdict, "label": _SHORT[verdict], "removed": False,
              "repeat": _pressed_just_now(user_id, int(signal_id), verdict)}
    if answer["repeat"]:
        return answer
    from oiltech_digest.signal_feedback import record_feedback

    result = record_feedback({"signal_id": int(signal_id), "verdict": verdict, "comment": ""}, user_id=user_id,
                             author=person.get("email"), applies=(person.get("role") or "user") == "admin")
    interest.record(user_id, "channel_button", "bot", signal_id=int(signal_id))
    interest.record(user_id, "feedback_saved", "bot", signal_id=int(signal_id))
    answer["removed"] = bool(result.get("removed"))
    return answer


def _pressed_just_now(user_id: int, signal_id: int, verdict: str) -> bool:
    with connection.get_connection() as conn:
        row = conn.execute(
            "SELECT 1 FROM signal_feedback_events WHERE signal_id = %s AND user_id = %s AND verdict = %s"
            " AND created_at > now() - make_interval(secs => %s) LIMIT 1",
            (signal_id, user_id, verdict, REPEAT_SECONDS),
        ).fetchone()
    return row is not None
