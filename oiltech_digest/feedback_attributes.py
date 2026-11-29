"""«Атрибуты сигнала» (ОС v2, #220, ADR 0010): поле формы ОС, где отметка правит атрибут карточки, и перенос атрибутов,
которые администратор написал словами в «Рекомендациях AI-агенту», агентом ОС (feedback_agent). Правила значения одни
для обоих путей и для улучшений карточки разбора ОС (feedback_review.parse_value): значение из справочников витрин (тот
же источник, что у фильтров), проверка кодом. У администратора значение ложится сразу с отметкой «поставил человек»
(агент его больше не перезапишет) и записью изменения для отмены (feedback_changes); смена стадии или даты события
ставит пересчёт баллов: стадия держит «Зрелость», дата события даёт «Свежесть».

Атрибуты: тема, тип события, регион, страны события (до трёх), класс технологии, зрелость, компании-участники, дата
события с точностью (день, месяц, год), связь с нефтесервисом (прямая или переносимая; «отсутствует» это оценка «Не
релевантно»). Категорию меняет «Не тот блок», «Решение платформы», «Поступил» и «Публикаций» считает код.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

from oiltech_digest import event_dates, feedback_changes
from oiltech_digest.feedback_changes import FIELDS, ChangeRefused

ATTRIBUTES = ("theme", "event_type", "region", "event_countries", "technology_class", "technology_maturity",
              "participants", "event_date", "oilfield_relevance")
# Смена этих полей ставит пересчёт баллов.
RESCORE_FIELDS = frozenset({"technology_maturity", "event_date"})
# Значение уже такое: менять нечего (не отказ).
SAME = "same"
_COMPANY_CHARS, _COMPANIES, _RAW_CHARS = 120, 10, 2000
_DATE_RE = re.compile(r"\d{4}(?:-\d{2}(?:-\d{2})?)?")


def form_values(raw: Any) -> dict[str, str]:
    """Поле «Атрибуты сигнала» из формы: {поле: значение строкой}, пустое значение («не менять») не берётся; списки
    (страны, участники) строкой через «;». ValueError: поле не из списка или значение не строка."""
    if raw in (None, ""):
        return {}
    if not isinstance(raw, dict):
        raise ValueError("attributes: ожидается {поле: значение}")
    values: dict[str, str] = {}
    for field, value in raw.items():
        if field not in ATTRIBUTES:
            raise ValueError(f"attributes: поля «{str(field)[:40]}» нет в «Атрибутах сигнала»")
        if isinstance(value, list):
            value = "; ".join(str(one) for one in value if str(one).strip())
        if value is None:
            continue
        if not isinstance(value, str):
            raise ValueError(f"attributes.{field}: значение строкой")
        text = " ".join(value.split())[:_RAW_CHARS]
        if text:
            values[field] = text
    return values


def context() -> dict[str, Any]:
    """Справочники значений атрибутов: тот же источник, что у фильтров витрин (signal_card_filters), темы радара,
    связь из справочника «Отбора» (только прямая и переносимая)."""
    from oiltech_digest import signal_themes
    from oiltech_digest.db import repository
    from oiltech_digest.otbor_answer import LINKED, return_choices
    from oiltech_digest.otbor_pack_format import load_dictionaries as otbor_dictionaries
    from oiltech_digest.signal_card_countries import Countries
    from oiltech_digest.signal_card_pack import load_dictionaries

    dictionaries = load_dictionaries()
    choices = {field: [str(one) for one in (dictionaries.get(spec.dictionary) or {}).get("values") or []]
               for field, spec in FIELDS.items() if spec.kind == "choice"}
    choices["theme"] = signal_themes.names(repository.list_enabled_tags())
    choices["signal_category"] = ["бизнес", "технология"]
    relevance = [one for one in return_choices(otbor_dictionaries())["oilfield_relevance"] if one["code"] in LINKED]
    return {"choices": choices, "countries": Countries(dictionaries), "relevance": relevance}


def parse(field: str, raw: str, card: dict[str, Any], ctx: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    """Значение атрибута из строки (форма, ответ агента ОС, улучшение разбора ОС): (колонки, None), (None, SAME): уже
    такое, или (None, почему нет)."""
    from oiltech_digest.signal_card_countries import EVENT_LIMIT
    from oiltech_digest.signal_card_pack import UNDEFINED

    spec = FIELDS[field]
    text = " ".join(str(raw or "").split())
    label = spec.label
    if spec.kind in ("theme", "choice"):
        listed = list(ctx["choices"].get(field) or []) + ([UNDEFINED] if spec.kind == "choice" else [])
        value = next((item for item in listed if _plain(item) == _plain(text)), None)
        if value is None:
            return None, f"{label}: «{text[:60]}» не из справочника"
        return (None, SAME) if value == card.get(spec.columns[0]) else ({spec.columns[0]: value}, None)
    if spec.kind == "date":
        return _date_value(text, card)
    if spec.kind == "countries":
        names = [part.strip() for part in re.split(r"[;,]", text) if part.strip()]
        found = [ctx["countries"].canonical(name) for name in names]
        if not names or None in found or len(set(found)) > EVENT_LIMIT:
            return None, f"{label}: страна не из справочника или больше {EVENT_LIMIT}"
        value = list(dict.fromkeys(found))
        return (None, SAME) if value == list(card.get("event_countries") or []) else ({"event_countries": value}, None)
    if spec.kind == "companies":
        names = list(dict.fromkeys(" ".join(part.split()) for part in text.split(";") if part.strip()))
        if not names or len(names) > _COMPANIES or any(len(name) > _COMPANY_CHARS for name in names):
            return None, f"{label}: от 1 до {_COMPANIES} компаний через «;»"
        current = [one for one in card.get("participants_json") or [] if isinstance(one, dict)]
        if names == [one.get("name") for one in current]:
            return None, SAME
        # Участник, который уже был, остаётся со своей цитатой и страной; новый: без них (решение владельца 28.10).
        known = {one.get("name"): one for one in current}
        return {"participants_json": [known.get(name) or {"name": name, "quote": "", "verified": False}
                                      for name in names]}, None
    if spec.kind == "relevance":
        options = ctx.get("relevance") or []
        found = next((one["code"] for one in options if _plain(text) in (_plain(one["code"]), _plain(one["label"]))),
                     None)
        if found is None:
            return None, f"{label}: прямая или переносимая"
        return (None, SAME) if found == card.get("oilfield_relevance") else ({"oilfield_relevance": found}, None)
    return None, f"поле «{field[:40]}» не атрибут сигнала"


def _date_value(text: str, card: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    """Дата события ГГГГ-ММ-ДД, ГГГГ-ММ или ГГГГ: первый день периода и точность; не раньше 2000 года и не позже
    завтрашнего дня. Дату назвал человек: источник «из текста»."""
    found = event_dates.period(text) if _DATE_RE.fullmatch(text) else None
    latest = datetime.now(timezone.utc).date() + timedelta(days=1)
    if found is None or not event_dates.EARLIEST_EVENT <= found[0] <= latest:
        return None, "Дата события: ГГГГ-ММ-ДД, ГГГГ-ММ или ГГГГ, не раньше 2000 года и не в будущем"
    start, precision = found
    value = {"event_date": start.isoformat(), "event_date_precision": precision,
             "event_date_source": event_dates.FROM_TEXT}
    current = {"event_date": str(card.get("event_date") or "")[:10] or None,
               "event_date_precision": card.get("event_date_precision") or event_dates.DAY,
               "event_date_source": card.get("event_date_source")}
    return (None, SAME) if value == current else (value, None)


def apply(signal_id: int, field: str, value: dict[str, Any], *, author: str | None, source: str,
          event_id: int, quote: str | None = None) -> dict[str, Any]:
    """Положить значение атрибута на карточку (поставил человек) и вернуть запись изменения для отмены: откуда
    значение (form: поле формы, agent: рекомендации, перенёс агент ОС), номер отметки и цитата. Смена стадии или даты
    события ставит пересчёт баллов. ChangeRefused: не положено (причина)."""
    problem = feedback_changes.closed_issue_problem(signal_id)
    if problem:
        raise ChangeRefused(problem)
    spec = FIELDS[field]
    where = "поле «Атрибуты сигнала»" if source == "form" else "рекомендации, перенёс агент ОС"
    change = feedback_changes.apply_card_field(
        signal_id, field, value, author=author,
        step=f"Отметка ОС №{int(event_id)} ({author or 'без имени'}, {where}): {spec.label.lower()}")
    change.update({"source": source, "event_id": int(event_id), **({"quote": quote} if quote else {})})
    if field in RESCORE_FIELDS:
        from oiltech_digest import feedback_rescore

        change["rescore"] = feedback_rescore.after_card_change(signal_id)
    return change


def _plain(value: Any) -> str:
    return " ".join(str(value or "").replace("ё", "е").replace("Ё", "Е").casefold().split())
