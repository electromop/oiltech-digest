"""Прежние предложения по карточке, которые писал недельный разбор ОС: «изменить» администратора.

Прежнего разбора больше нет, новых предложений по карточке тоже: поле формы ОС в отметке администратора меняет
карточку сразу, правки участников ждут решения во вкладке «Предложено пользователями». Ждущие предложения прошлых
срезов решаются как раньше («согласовать», «изменить», «убрать», feedback_journal.decide) или устаревают по сроку
жизни из настроек контура. Здесь новая формулировка администратора при «изменить», проверенная тем же правилом, что
было у ответа модели (без цитаты), и запись изменения для журнала. Снять вместе с путём решения прежних предложений,
когда ждущих не останется.
"""

from __future__ import annotations

import re
from typing import Any

from oiltech_digest import feedback_attributes, feedback_changes, feedback_describe
from oiltech_digest.db import feedback_store
from oiltech_digest.feedback_journal_base import JournalRefused

# Автор прежних предложений по карточке в журнале ОС.
AUTHOR = "Разбор ОС"
_CATEGORY_CODES = {"бизнес": "business", "технология": "technology", "business": "business",
                   "technology": "technology"}


def parse_value(field: str, raw: str, card: dict[str, Any], context: dict[str, Any]) -> tuple[Any, str | None]:
    """Значение поля из новой формулировки администратора. (значение, None) или (None, почему нет). Атрибут карточки:
    тот же разбор, что у поля формы «Атрибуты сигнала» (context: его справочники)."""
    spec = feedback_changes.FIELDS[field]
    text = " ".join(raw.split())
    label = spec.label
    if spec.kind == "text":
        value = text if field == "title" else raw.strip()
        if not value or len(value) > spec.limit:
            return None, f"{label}: пусто или длиннее {spec.limit} знаков"
        current = (card.get("title_ru") or card.get("title")) if field == "title" else card.get("summary")
        return (None, f"{label}: уже такой") if value == (current or "").strip() else (value, None)
    if spec.kind in feedback_changes.CARD_KINDS:
        value, problem = feedback_attributes.parse(field, raw, card, context)
        return (None, f"{label}: уже такое") if problem == feedback_attributes.SAME else (value, problem)
    if spec.kind == "category":
        value = _CATEGORY_CODES.get(feedback_describe.plain(text))
        if value is None:
            return None, f"{label}: бизнес или технология"
        if value == card.get("signal_category"):
            return None, f"{label}: уже {feedback_changes.CATEGORY_RU[value]}"
        return value, None
    if spec.kind == "duplicate":
        numbers = re.findall(r"\d+", text)
        digits = numbers[0] if len(numbers) == 1 else ""
        if not digits or int(digits) == int(card["id"]):
            return None, f"{label}: нужен один номер другой карточки"
        return int(digits), None
    return True, None


def change(field: str, value: Any, card: dict[str, Any], *, quote: str | None, event_ids: list[int],
           reaction_ids: list[int] | None = None) -> dict[str, Any]:
    """Изменение поля предложения: значение, как его показать, что на карточке было, цитата и основание."""
    spec = feedback_changes.FIELDS[field]
    if spec.kind in feedback_changes.CARD_KINDS:
        shown = feedback_describe.display_value(field, value)
        previous = feedback_describe.display_value(field, {column: card.get(column) for column in spec.columns}
                                                  | {"event_date_precision": card.get("event_date_precision")})
    elif spec.kind == "text":
        previous = (card.get("title_ru") or card.get("title")) if field == "title" else card.get("summary")
        shown = value
    elif spec.kind == "category":
        shown = feedback_changes.CATEGORY_RU[value]
        previous = feedback_changes.CATEGORY_RU.get(card.get("signal_category"), card.get("signal_category"))
    elif spec.kind == "duplicate":
        shown, previous = f"склеить с №{value}", "своя карточка"
    else:
        shown, previous = "убрать в «Убрано людьми»", "в витрине"
    return {"field": field, "label": spec.label, "value": value, "shown": str(shown), "previous": previous,
            "quote": quote, "event_ids": event_ids, "reaction_ids": list(reaction_ids or [])}


def admin_changes(signal_id: int, proposed: list[dict[str, Any]], edited: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """«Изменить»: формулировка администратора, проверенная как ответ модели (без цитаты). JournalRefused: не так."""
    by_field = {one["field"]: one for one in proposed}
    card = feedback_store.review_cards([signal_id]).get(int(signal_id))
    if card is None:
        raise JournalRefused(f"карточки №{int(signal_id)} нет")
    context, final = feedback_attributes.context(), []
    for one in edited:
        field = str(one.get("field") or "")
        if field not in by_field:
            raise JournalRefused(f"поля «{field[:40]}» в предложении нет")
        value, problem = parse_value(field, str(one.get("value") or ""), card, context)
        if problem:
            raise JournalRefused(problem)
        final.append(change(field, value, card, quote=by_field[field].get("quote"),
                            event_ids=by_field[field].get("event_ids") or [],
                            reaction_ids=by_field[field].get("reaction_ids") or []))
    if not final:
        raise JournalRefused("в новой формулировке нет ни одного поля")
    return final
