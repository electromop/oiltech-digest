"""Способ сбора карточки витрины: каким путём пришла её собственная публикация. Сигнал ленты собран способом источника
своей статьи (sources.parse_strategy), находка поиска радара и материал коллеги из бота рабочей группы своим
происхождением (signals.origin: radar, material). Публикации склеенных дублей способ карточки не меняют: он один, по её
своей публикации.
"""

from __future__ import annotations

from collections.abc import Iterable

TITLE = "Способ сбора"
# Коды фильтра и подписи списка на экране, в порядке списка: пять способов источника, затем два происхождения сигнала.
METHODS = {
    "rss": "RSS",
    "request": "Листинг сайта",
    "playwright": "Браузер",
    "telegram": "Telegram",
    "linkedin": "LinkedIn",
    "radar": "Поиск радара",
    "material": "Материал коллеги",
}

# Способ сбора карточки s одним кодом: у сигнала ленты способ источника его статьи, у остальных происхождение сигнала.
METHOD_SQL = (
    "(CASE WHEN s.origin = 'feed' THEN (SELECT src.parse_strategy FROM articles a JOIN sources src ON src.id = a.source_id"
    " WHERE a.id = s.origin_article_id) ELSE s.origin END)"
)
# Фильтр витрины: способ карточки один из выбранных; параметр: список кодов.
CONDITION_SQL = f"{METHOD_SQL} = ANY(%s)"


def checked(values: Iterable[str] | None) -> list[str] | None:
    """Коды фильтра из адреса: из списка METHODS, без повторов, в порядке списка; пустые не в счёт, и если кодов нет,
    фильтра нет. Чужой код даёт ValueError, как у справочных полей карточки: опечатка в адресе выглядела бы как
    «сигналов нет»."""
    wanted = {value for value in values or () if value}
    unknown = sorted(wanted - METHODS.keys())
    if unknown:
        raise ValueError(f"Фильтр «{TITLE}»: значения «{unknown[0][:60]}» нет в списке")
    return [code for code in METHODS if code in wanted] or None


def choices() -> list[dict[str, str]]:
    """Значения фильтра для экрана: код и подпись, в порядке списка."""
    return [{"code": code, "label": label} for code, label in METHODS.items()]
