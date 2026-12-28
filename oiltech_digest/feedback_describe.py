"""Изменения карточки контура ОС словами (#189, ОС v2): строка журнала и итог отметки, кнопка отмены с объектом.

Запись изменения (change) лежит в действии журнала ОС (feedback_changes): что поменяно и каким было до него. Здесь из
неё делается текст для человека: «Убрано (шум)», «Склеено: №12 → №7», «Баллы: 81 → 64», «Регион: Россия → Ближний
Восток», и подпись отмены, которая называет, что вернётся: «Отменить склейку», «Вернуть категорию», «Вернуть текст
модели».
"""

from __future__ import annotations

from typing import Any

from oiltech_digest.colleague_materials import VERDICTS
from oiltech_digest.db.removed_by_people import CAUSE_LABELS

CATEGORY_RU = {"business": "бизнес", "technology": "технология", "other": "другое"}
# Оценка шкалы отметки коротко («Наблюдать», «Не тот блок»): во входе агента ОС, в тексте отметки для цитаты.
VERDICT_RU = {code: short for code, short, _full in VERDICTS}
REMOVAL_CAUSE_RU = {cause: label.lower() for cause, label in CAUSE_LABELS.items()}
ROLE_RU = {"admin": "администратор", "user": "участник"}
_UNDO_LABELS = {
    "correction": "Вернуть текст модели",
    "signal_category": "Вернуть категорию",
    "duplicate_of": "Отменить склейку",
    "removed": "Вернуть в витрину",
    "returned": "Отменить возврат",
    "scores": "Вернуть баллы",
}


def describe(change: dict[str, Any]) -> str:
    """Изменение словами для журнала."""
    from oiltech_digest.feedback_changes import FIELDS

    field = change.get("field")
    if field == "correction":
        parts = [name for name, flag in (("заголовок", change.get("title")), ("суть", change.get("summary"))) if flag]
        if not change.get("fitted"):
            return "Правка: " + " и ".join(parts or ["текст"])
        if len(parts) == 2:
            return "Заголовок и суть подогнаны"
        return "Суть подогнана" if parts == ["суть"] else "Заголовок подогнан"
    if field == "signal_category":
        return f"Категория: {CATEGORY_RU.get(change.get('after'), change.get('after'))}"
    if field == "duplicate_of":
        merged = change.get("merged")
        return f"Склеено: №{merged} → №{change.get('root')}" if merged else f"Склеено с №{change.get('root')}"
    if field == "removed":
        cause = REMOVAL_CAUSE_RU.get(change.get("cause") or "")
        return f"Убрано ({cause})" if cause else "Убрано в «Убрано людьми»"
    if field == "returned":
        category = (change.get("after") or {}).get("signal_category")
        section = f" ({change['section']})" if change.get("section") else ""
        return f"Вернул из «Отклонённых»{section}: {CATEGORY_RU.get(category, category or 'без категории')}"
    if field == "scores":
        before, after = change.get("before") or {}, change.get("after") or {}
        return f"Баллы: {score_text(before.get('score'))} → {score_text(after.get('score'))}"
    spec = FIELDS.get(str(field))
    label = spec.label if spec else str(field)
    if field in ("title", "summary"):
        return f"{label}: {change.get('after')}"
    after = display_value(str(field), (change.get("after") or {}).get("columns") or {})
    before_columns = (change.get("before") or {}).get("columns")
    if before_columns is None:
        return f"{label}: {after}"
    return f"{label}: {display_value(str(field), before_columns)} → {after}"


# Как изменение видно на экране «Уже применено»: правка текста, поле карточки или уход из лент.
TEXT, FIELD, REMOVED = "text", "field", "removed"


def before_after(change: dict[str, Any]) -> dict[str, Any]:
    """Изменение частями для экрана: группа, подпись, было и стало (у правки текста список: заголовок и суть), у ухода
    из лент почему. Прежнее значение неизвестно (правка без подгонки, старые записи): before = None."""
    from oiltech_digest.feedback_changes import FIELDS

    field = str(change.get("field") or "")
    shown: dict[str, Any] = {"group": FIELD, "label": None, "before": None, "after": None, "note": None, "texts": []}
    if field in ("correction", "title", "summary"):
        layers = change.get("layers") or {}
        names = [name for name in ("title", "summary") if change.get(name) or name in layers] or [field]
        texts = [{"label": FIELDS[name].label, "before": (layers.get(name) or {}).get("before"),
                  "after": (layers.get(name) or {}).get("fitted") or (change.get("after") if name == field else None)}
                 for name in names if name in FIELDS]
        return {**shown, "group": TEXT, "label": " и ".join(one["label"] for one in texts) or "Текст", "texts": texts}
    if field == "removed":
        return {**shown, "group": REMOVED, "label": "Убрано из лент", "note": REMOVAL_CAUSE_RU.get(change.get("cause") or "")}
    if field == "duplicate_of":
        return {**shown, "group": REMOVED, "label": "Склеено с повтором", "note": f"главная карточка №{change.get('root')}"}
    if field == "signal_category":
        before = (change.get("before") or {}).get("signal_category")
        return {**shown, "label": "Лента", "before": CATEGORY_RU.get(before or "", before),
                "after": CATEGORY_RU.get(change.get("after"), change.get("after"))}
    if field == "scores":
        return {**shown, "label": "Баллы", "before": score_text((change.get("before") or {}).get("score")),
                "after": score_text((change.get("after") or {}).get("score"))}
    if field == "returned":
        category = (change.get("after") or {}).get("signal_category")
        return {**shown, "label": "Возврат в ленту", "before": "в «Отклонённых»",
                "after": CATEGORY_RU.get(category, category or "без категории")}
    before_columns = (change.get("before") or {}).get("columns")
    return {**shown, "label": FIELDS[field].label if field in FIELDS else field,
            "before": None if before_columns is None else display_value(field, before_columns),
            "after": display_value(field, (change.get("after") or {}).get("columns") or {})}


def undo_label(change: dict[str, Any]) -> str:
    """Кнопка отмены одного изменения: что вернётся."""
    from oiltech_digest.feedback_changes import FIELDS

    field = str(change.get("field") or "")
    if field in _UNDO_LABELS:
        return _UNDO_LABELS[field]
    spec = FIELDS.get(field)
    return f"Вернуть: {spec.label.lower()}" if spec else "Отменить"


def display_value(field: str, columns: dict[str, Any]) -> str:
    """Значение поля карточки для человека."""
    from oiltech_digest.feedback_changes import FIELDS

    if field == "event_date":
        day, precision = columns.get("event_date"), columns.get("event_date_precision")
        if not day:
            return "не названа"
        text = str(day)
        return text[:4] if precision == "year" else text[:7] if precision == "month" else text[:10]
    if field == "event_countries":
        return "; ".join(columns.get("event_countries") or []) or "нет"
    if field == "participants":
        return "; ".join(one.get("name", "") for one in columns.get("participants_json") or []) or "нет"
    if field == "oilfield_relevance":
        return relevance_label(columns.get("oilfield_relevance"))
    spec = FIELDS[field]
    return str(columns.get(spec.columns[0]) or "не определено")


def relevance_label(code: Any) -> str:
    """Связь с нефтесервисом словами справочника «Отбора»."""
    from oiltech_digest.otbor_answer import code_label
    from oiltech_digest.otbor_pack_format import load_dictionaries

    if not code:
        return "не определено"
    return code_label(load_dictionaries(), "oilfield_relevance", code) or str(code)


def score_text(value: Any) -> str:
    """Балл для человека: целое без дробной части, «нет» без балла."""
    if value is None:
        return "нет"
    number = float(value)
    return f"{number:g}" if number != int(number) else str(int(number))


def role_label(role: str | None, *, without: str = "") -> str:
    """Роль автора словами: администратор или участник; без учётки (автор материала из бота): without."""
    return ROLE_RU.get(role or "", "участник") if role else without


def day(moment: Any) -> str:
    """День по Москве (дата отметки во входе модели и в эталоне), а не по поясу сессии базы."""
    from oiltech_digest.feed_window import MSK

    return moment.astimezone(MSK).date().isoformat() if hasattr(moment, "astimezone") else str(moment)[:10]


def plain(value: Any) -> str:
    """Текст для сравнения цитаты с текстом отметки: без регистра, «ё» как «е», кавычки-ёлочки как прямые, пробелы
    схлопнуты."""
    return " ".join(str(value or "").replace("ё", "е").replace("Ё", "Е").replace("«", "\"").replace("»", "\"")
                    .casefold().split())
