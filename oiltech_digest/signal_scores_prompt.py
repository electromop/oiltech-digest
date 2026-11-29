"""Промпт второго вызова «Карточки» (#132, спека #128): инструкция с критериями профиля и линейками, схема ответа и
вход модели о сигнале. Модуль вынесен из signal_scores (имена там те же). ОС v2 (#220): у пересчёта по «Оценка
завышена» во входе оценка и обоснование человека (human): модель проверяет критерии с их учётом, а ядро не пишет ступень
выше прежней (feedback_rescore).
"""

from __future__ import annotations

from typing import Any

from oiltech_digest import expert_rules
from oiltech_digest.db import signal_scores_store
from oiltech_digest.signal_card import EXPERT_RULES
from oiltech_digest.signal_card_pack import UNDEFINED

_SCALE_LABELS = (("strong", "80 и выше"), ("useful", "65-79"), ("watch", "40-64"), ("weak", "ниже 40"))
# Пересчёт по отметке «Оценка завышена»: что меняется в задаче модели. Повышать из-за оценки нельзя: ядро такой ответ
# всё равно не запишет.
HUMAN_NOTE = """Во входе есть оценка эксперта: он считает итоговый балл этого сигнала завышенным и объясняет почему.
Пересмотри баллы критериев с учётом его обоснования и только по тексту публикации: где обоснование верно, балл ниже;
где неверно, балл прежний по линейке. Повышать баллы из-за этой оценки нельзя."""


_TASK = """Ты оцениваешь сигнал рынка нефтесервиса по критериям ниже — по тексту ОДНОЙ публикации и полям её
карточки. Опирайся только на вход, не выдумывай фактов.

Каждому критерию — балл от 0 до 100 по его линейке: ступень (80 и выше, 65-79, 40-64, ниже 40) — по правилу ступени,
внутри ступени выше то, что подтверждено цифрами, названными участниками и независимыми источниками. why — коротко
по-русски, почему такой балл; что линейка велит писать в «почему» раздельно (масштаб и эффект), пиши раздельно."""


def profile_category(profile: Any) -> str | None:
    """Профиль баллов → категория сигнала (правила эксперта своей категории, #190)."""
    return next((category for category, one in signal_scores_store.PROFILES.items() if one == profile), None)


def instructions(criteria: list[dict[str, Any]], rules_block: Any = None, *, category: str | None = None,
                 human: Any = None) -> str:
    """Инструкция с критериями профиля и правилами эксперта своей категории (#190); правил нет: прежняя. human: у
    пересчёта по «Оценка завышена» (ОС v2) пункт об оценке эксперта."""
    base = _base_instructions(criteria)
    if human:
        base = f"{base}\n\n{HUMAN_NOTE}"
    return expert_rules.with_rules(base, rules_block, category=category)


def _base_instructions(criteria: list[dict[str, Any]]) -> str:
    lines = [_TASK, "", EXPERT_RULES, "", "Критерии:"]
    for number, criterion in enumerate(criteria, start=1):
        lines.append(f"{number}. {criterion['name']}. {criterion['description']} {criterion['note']}".rstrip())
        for code, scale in _SCALE_LABELS:
            band = criterion["bands"].get(code) or {}
            example = f" Пример: {band['example']}." if band.get("example") else ""
            lines.append(f"   {scale}: {band.get('rule', '')}{example}")
        if criterion.get("stage_bands"):
            stages = "; ".join(f"{stage} — {dict(_SCALE_LABELS)[band]}" for stage, band in criterion["stage_bands"].items())
            lines.append(f"   Ступень задаёт «Стадия зрелости» во входе: {stages}. Внедрение — 80 и выше, только если "
                         "в тексте назван заказчик, у которого технология внедрена; иначе это запуск продукта: 40-64. "
                         "named_customer — назван ли такой заказчик.")
    return "\n".join(lines)


def answer_schema(criteria: list[dict[str, Any]]) -> dict[str, Any]:
    """Схема ответа модели (строгий JSON): балл и «почему» по каждому критерию; при «Зрелости»: назван ли заказчик
    внедрения. По ней же ядро проверяет ответ (score_values)."""
    properties: dict[str, Any] = {"scores": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["criterion", "score", "why"],
        "properties": {"criterion": {"type": "string", "enum": [criterion["name"] for criterion in criteria]},
                       "score": {"type": "integer", "minimum": 0, "maximum": 100}, "why": {"type": "string"}},
    }}}
    if any(criterion.get("stage_bands") for criterion in criteria):
        properties["named_customer"] = {"type": "boolean"}
    return {"name": "signal_scores", "schema": {
        "type": "object", "additionalProperties": False, "required": list(properties), "properties": properties,
    }}


def model_input(item: dict[str, Any]) -> str:
    """Вход модели о сигнале: публикация и поля по договорённости; рассуждений других агентов в нём нет. У пересчёта
    по «Оценка завышена» (ОС v2): оценка и обоснование человека и прежний итог платформы."""
    application = item.get("oilfield_application")
    human = item.get("human") if isinstance(item.get("human"), dict) else None
    return "\n".join([
        f"Заголовок: {item.get('title') or ''}",
        f"Издатель: {item.get('publisher') or 'не указан'}",
        f"Дата публикации: {item.get('published') or 'не указана'}",
        f"Категория: {item.get('category') or UNDEFINED}",
        f"Отрасль: {item.get('industry') or UNDEFINED}",
        f"Связь с нефтесервисом: {item.get('oilfield_relevance') or UNDEFINED}",
        *([f"Применение в нефтесервисе: {application}"] if application else []),
        f"Дата события из текста: {item.get('event_date') or 'не названа'}",
        f"Стадия зрелости: {item.get('stage') or UNDEFINED}",
        f"Суть: {item.get('summary') or 'не указана'}",
        *(human_lines(human) if human else []),
        "Текст публикации:",
        item.get("text") or "",
    ])


def human_lines(human: dict[str, Any]) -> list[str]:
    """Оценка человека во входе пересчёта: «Оценка завышена», его обоснование и прежний итог платформы."""
    reason = " ".join(str(human.get("reason") or "").split())[:1500]
    before = human.get("score_before")
    lines = ["Оценка эксперта: «Оценка завышена»: сигнал годный, балл слишком высокий"]
    if reason:
        lines.append(f"Обоснование эксперта: {reason}")
    if before is not None:
        lines.append(f"Прежний итог платформы: {before:g}" + (f" ({human['band_label']})" if human.get("band_label")
                                                              else ""))
    return lines
