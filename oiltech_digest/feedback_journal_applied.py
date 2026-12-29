"""«Уже применено» экрана «Обратная связь»: что отметки поменяли в карточках.

Изменение: было и стало, слова эксперта, отменено ли; строка несёт и то, что не применилось (с причиной), и то, что ждёт
модели. Сюда входят действия по отметкам администратора, принятые правки участников, «Вернуть» в «Отклонённых» и
изменения прежних согласованных предложений разбора. Отменяет и применяет снова feedback_undo. Здесь же итог одной
строки «сразу» словами (outcome): его показывает решённая правка участника.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any

from oiltech_digest import feedback_changes, feedback_describe
from oiltech_digest.db import feedback_journal_store
from oiltech_digest.db.feedback_marks_store import PART_LABELS
from oiltech_digest.db.feedback_store import APPLIED_STATUS, APPROVED, DONE, UNDONE
from oiltech_digest.feed_window import MSK
from oiltech_digest.feedback_marks import NOT_NEEDED

ROWS = 500


def listing(*, week: str | None, signal_id: int | None, q: str | None, is_admin: bool) -> dict[str, Any]:
    """«Уже применено»: что отметки поменяли в карточках за неделю (week: её понедельник или любой день; пусто:
    последняя, в которую что-то менялось), а при поиске по номеру или словам за все недели. ValueError: неделя не
    дата."""
    weeks = feedback_journal_store.change_weeks(NOT_NEEDED)
    searching = bool(q) or signal_id is not None
    since, until, monday = (None, None, None) if searching else week_bounds(
        date.fromisoformat(week) if week else weeks[0][0] if weeks else None)
    rows = (feedback_journal_store.changes(since=since, until=until, signal_id=signal_id, q=q, limit=ROWS)
            if weeks else [])
    return {"week": monday.isoformat() if monday and weeks else None,
            "weeks": [{"start": start.isoformat(), "changes": count} for start, count in weeks],
            "rows": [_shown_row(row, is_admin) for row in rows]}


def week_bounds(day: date | None) -> tuple[datetime | None, datetime | None, date | None]:
    """Неделя с понедельника по воскресенье по Москве, в которую попадает день: начало, конец и понедельник."""
    if day is None:
        return None, None, None
    monday = day - timedelta(days=day.isoweekday() - 1)
    start = datetime.combine(monday, time(), MSK)
    return start, start + timedelta(days=7), monday


def _shown_row(row: dict[str, Any], is_admin: bool) -> dict[str, Any]:
    details = row["details"] or {}
    _shown, refused, pending = _parts(details)
    refused = [one for one in refused if one.get("reason") != NOT_NEEDED]
    live = row["status"] in (DONE, APPLIED_STATUS)
    # Правка участника, решение по которой взяли назад: применяет её только новое решение.
    stands = row["edit_status"] in (None, APPROVED)
    changes = []
    for index, change in enumerate(details.get("changes") or []):
        undone = bool(change.get("undone_at"))
        changes.append({
            "change": index, "field": change.get("field"), **feedback_describe.before_after(change),
            "quote": change.get("quote") or row["quote"], "undone": undone, "can_undo": is_admin and live and not undone,
            "can_redo": is_admin and undone and stands and feedback_changes.redoable(change)})
    return {"id": int(row["id"]), "at": iso(row["created_at"]), "by": row["author"] if is_admin else None,
            "signal_id": row["signal_id"], "signal_title": row["signal_title"], "showcase": row["showcase"],
            "participant": bool((details.get("origin") or {}).get("edit_id")), "mark": row["mark_id"],
            "reason": row["reason"], "comment": row["comment"], "changes": changes, "refused": refused,
            "pending": pending}


def _parts(details: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Изменения строки «сразу» словами, отказы и части, ждущие модели."""
    shown = [{"text": feedback_describe.describe(change), "undone": bool(change.get("undone_at"))}
             for change in details.get("changes") or []]
    refused = [dict(one) for one in details.get("refused") or []]
    pending = [{"part": one.get("part"), "label": PART_LABELS.get(one.get("part"), one.get("part"))}
               for one in details.get("pending") or []]
    return shown, refused, pending


def status_of(action_status: str, changes: list[dict[str, Any]], refused: list[dict[str, Any]],
              pending: list[dict[str, Any]]) -> str:
    """Что стало с отметкой: применено (хоть одно изменение на карточке), отменено (все изменения отменены), не
    применено (только отказы), ждёт агента (модель ещё не ответила), записано (ничего не легло и не отказано: агент ОС
    не нашёл, что перенести)."""
    live = [one for one in changes if not one.get("undone_at")]
    if changes and (action_status == UNDONE or not live):
        return "undone"
    if live:
        return "applied"
    if pending:
        return "pending"
    return "refused" if refused else "recorded"


def result_line(shown: list[dict[str, Any]], refused: list[dict[str, Any]], pending: list[dict[str, Any]]) -> str:
    """Одна строка итога: что изменилось (два первых изменения и сколько ещё), иначе что ждёт или почему не
    применено."""
    live = [one["text"] for one in shown if not one["undone"]] or [one["text"] for one in shown]
    if live:
        more = f" и ещё {len(live) - 2}" if len(live) > 2 else ""
        return "; ".join(live[:2]) + more
    if pending:
        return "Ждёт: " + ", ".join(one["label"] for one in pending)
    if refused:
        return f"Не применено: {refused[0]['label']}: {refused[0]['reason']}"
    return "Записано"


def outcome(action: dict[str, Any]) -> tuple[str, str]:
    """Что вышло у строки «сразу» по её записи: статус (применено, ждёт агента, не применено, отменено, записано) и
    строка итога."""
    details = action.get("details") or {}
    shown, refused, pending = _parts(details)
    return (status_of(action["status"], details.get("changes") or [], refused, pending),
            result_line(shown, refused, pending))


def touched_fields(details: dict[str, Any]) -> set[str]:
    """Поля карточки, которые задела строка журнала: изменения и отмены по полю (правка текста: заголовок и суть,
    «Вернуть»: уборка и категория), части, ждущие модели; смена категории задевает и баллы."""
    fields: set[str] = set()
    for change in [*(details.get("changes") or []), *(details.get("undone") or []), *(details.get("redone") or [])]:
        field = change.get("field")
        if field == "correction":
            fields |= {name for name in ("title", "summary") if change.get(name)}
        elif field == "returned":
            fields |= {"removed", "signal_category"}
        elif field:
            fields.add(str(field))
    for part in details.get("pending") or []:
        if part.get("part") == "fit":
            fields |= set(part.get("fields") or [])
        elif part.get("part") == "scores":
            fields.add("scores")
    if "signal_category" in fields:
        fields.add("scores")
    return fields


def mark_texts(row: dict[str, Any]) -> dict[str, Any]:
    """Тексты отметки (на экране свёрнуты под «Обоснование и рекомендации»)."""
    return {key: row.get(key) for key in ("reason", "comment", "corrected_title", "corrected_thesis",
                                          "duplicate_of_signal_id", "attributes_json") if row.get(key)}


def iso(value: Any) -> str | None:
    return value.isoformat() if hasattr(value, "isoformat") else value
