"""Где на карте раздела «Конференции» стоит мероприятие: координаты города по русскому названию и стране.

Справочник industry_event_cities.json собран из GeoNames (CC BY 4.0, geonames.org) сценарием
scripts/industry_events/make_map_data.py: города России и крупные города мира. Города в нём нет: координат нет, и экран
ставит точку в середину страны."""

from __future__ import annotations

import functools
import json
from pathlib import Path

_CITIES = Path(__file__).with_name("industry_event_cities.json")


def point(city: str | None, country: str | None) -> list[float] | None:
    """Долгота и широта города или None. Уточнение после запятой («Вудлендс, Техас») в поиске не участвует."""
    if not city or not country:
        return None
    return _index().get((country, _key(city.split(",")[0])))


def _key(name: str) -> str:
    return " ".join(name.replace("-", " ").split()).casefold().replace("ё", "е")


@functools.lru_cache(maxsize=1)
def _index() -> dict[tuple[str, str], list[float]]:
    cities = json.loads(_CITIES.read_text(encoding="utf-8"))
    return {(country, _key(name)): place for country, names in cities.items() for name, place in names.items()}
