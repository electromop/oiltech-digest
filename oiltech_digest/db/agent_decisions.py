"""Решение агента, а не человека: одно условие выборок по сигналам на агента для выборки потока проверки набора правил
и для сторожа решений агента.

«Отбор»: решение и категорию поставил агент (человек ставит их уборкой в «Убрано людьми», «Вернуть» и «Не тот
блок»), не пробный прогон поиска. «Карточка»: меряемые поля поставил не человек (поле формы «Атрибуты сигнала»,
перенос из рекомендаций, принятая правка участника пишут их с отметкой «человек»). Условия для выборки с алиасом s.
"""

from __future__ import annotations

from collections.abc import Iterable

from oiltech_digest.db.repository import CARD_SET_BY_HUMAN

OTBOR_SQL = (f"COALESCE(s.card_set_by->>'otbor_decision', '') <> '{CARD_SET_BY_HUMAN}'"
             f" AND COALESCE(s.card_set_by->>'signal_category', '') <> '{CARD_SET_BY_HUMAN}'"
             " AND s.selector IS DISTINCT FROM 'otbor_trial'")


def card_sql(fields: Iterable[str]) -> str:
    """Ни одно из полей «Карточки» (и их колонок) не поставил человек."""
    from oiltech_digest import feedback_changes

    keys = sorted({key for field in fields for key in (field, *feedback_changes.FIELDS[field].columns)})
    return " AND ".join(f"COALESCE(s.card_set_by->>'{key}', '') <> '{CARD_SET_BY_HUMAN}'" for key in keys) or "TRUE"
