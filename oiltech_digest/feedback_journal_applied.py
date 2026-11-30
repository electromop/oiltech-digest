"""Вкладка «Применено автоматически» журнала ОС (ОС v2): что отметки администратора сделали с
карточкой сразу.

Строка: действие «сразу» по отметке администратора (и «Вернуть» без отметки): заголовок карточки, кто и когда, витрина,
одна строка итога («Убрано (шум)», «Регион: Россия → Ближний Восток», «Баллы: 81 → 64»), изменения «поле: было → стало»
с цитатой, что не применено и почему, что ждёт модели, тексты отметки (свёрнуты на экране). Статус по тому, что
произошло: применено, отменено, не применено, ждёт агента. Отмена по одному изменению: кнопка называет, что вернётся
(«Отменить склейку», «Вернуть категорию», «Вернуть текст модели»). Фильтры: вид правки и «показать отменённые».
"""

from __future__ import annotations

from typing import Any

from oiltech_digest import feedback_describe
from oiltech_digest.db import feedback_journal_store
from oiltech_digest.db.feedback_marks_store import PART_LABELS
from oiltech_digest.db.feedback_store import DONE, UNDONE

# Вид правки (фильтр вкладки): поля изменений, отказов и ждущих частей.
EDIT_KINDS: dict[str, tuple[str, ...]] = {
    "removal": ("removed",),
    "category": ("signal_category",),
    "merge": ("duplicate_of",),
    "scores": ("scores",),
    "text": ("correction", "title", "summary", "fit"),
    "attributes": ("theme", "event_type", "region", "event_countries", "technology_class", "technology_maturity",
                   "participants", "event_date", "oilfield_relevance", "agent"),
    "return": ("returned",),
}
EDIT_LABELS = {"removal": "Уборка", "category": "Категория", "merge": "Склейка", "scores": "Баллы", "text": "Текст",
               "attributes": "Атрибуты", "return": "Возврат"}
STATUS_LABELS = {"applied": "применено", "undone": "отменено", "refused": "не применено", "pending": "ждёт агента",
                 "recorded": "записано"}


def entries(*, is_admin: bool, since: Any, until: Any, showcase: str | None, agent: str | None,
            signal_id: int | None, q: str | None, edit: str | None, undone: bool, limit: int,
            offset: int) -> list[dict[str, Any]]:
    rows = feedback_journal_store.applied_actions(
        since=since, until=until, showcase=showcase, agent=agent, signal_id=signal_id, q=q,
        fields=EDIT_KINDS.get(edit or "") or None, undone=undone, limit=limit, offset=offset)
    return [entry(row, is_admin=is_admin) for row in rows]


def entry(row: dict[str, Any], *, is_admin: bool) -> dict[str, Any]:
    details = row["details"] or {}
    changes = list(details.get("changes") or [])
    refused = [dict(one) for one in details.get("refused") or []]
    pending = [{"part": one.get("part"), "label": PART_LABELS.get(one.get("part"), one.get("part"))}
               for one in details.get("pending") or []]
    status = status_of(row["status"], changes, refused, pending)
    shown = [_change(index, change) for index, change in enumerate(changes)]
    undo = ([{"change": one["change"], "label": one["undo_label"]} for one in shown if not one["undone"]]
            if is_admin and row["status"] == DONE else [])
    return {
        "key": f"action:{row['id']}", "kind": "immediate", "tab": "applied", "id": int(row["id"]),
        "at": _iso(row["created_at"]), "author": row["author"], "role": row.get("author_role"),
        "role_label": feedback_describe.role_label(row.get("author_role")), "signal_id": row["signal_id"],
        "signal_title": row["signal_title"], "showcase": row["showcase"], "agents": list(row["agents"] or []),
        "event_id": row.get("mark_id"), "verdict": row.get("verdict"), "status": status,
        "status_label": STATUS_LABELS[status], "result": result_line(shown, refused, pending),
        "changes": shown, "refused": refused, "pending": pending, "undo": undo,
        "details": _details(row), "action_id": int(row["id"]), "accepted_from": _accepted_from(details),
        # Путь у этой строки не нужен: его заменяет строка итога (разбор интерфейса строки журнала).
        "path": [], "can_undo": bool(undo),
    }


def _accepted_from(details: dict[str, Any]) -> dict[str, Any] | None:
    """Строка «сразу» принятой правки участника: чья правка (номер, автор, роль словами)."""
    origin = details.get("origin") or {}
    if not origin.get("edit_id"):
        return None
    return {"edit_id": int(origin["edit_id"]), "author": origin.get("author"),
            "role_label": feedback_describe.role_label(origin.get("role") or "user")}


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


def applied_line(action: dict[str, Any]) -> str:
    """Строка итога строки «сразу» по её записи: что легло на карточку, что ждёт модели или почему не применено."""
    details = action.get("details") or {}
    shown = [_change(index, change) for index, change in enumerate(details.get("changes") or [])]
    pending = [{"part": one.get("part"), "label": PART_LABELS.get(one.get("part"), one.get("part"))}
               for one in details.get("pending") or []]
    return result_line(shown, list(details.get("refused") or []), pending)


def _change(index: int, change: dict[str, Any]) -> dict[str, Any]:
    """Изменение для строки: текст «поле: было → стало», цитата и откуда (у атрибута: поле формы или рекомендации), три
    слоя подогнанного текста, отменено ли, кнопка отмены."""
    shown = {"change": index, "field": change.get("field"), "text": feedback_describe.describe(change),
             "undone": bool(change.get("undone_at")), "undo_label": feedback_describe.undo_label(change)}
    for key in ("quote", "source", "event_id", "layers", "rescore"):
        if change.get(key) is not None:
            shown[key] = change[key]
    return shown


def _details(row: dict[str, Any]) -> dict[str, Any]:
    """Тексты отметки (на экране свёрнуты под «Обоснование и рекомендации»)."""
    return {key: row.get(key) for key in ("reason", "comment", "corrected_title", "corrected_thesis",
                                          "duplicate_of_signal_id", "attributes_json") if row.get(key)}


def _iso(value: Any) -> str | None:
    return value.isoformat() if hasattr(value, "isoformat") else value
