"""Карта мира для «Статистики»: Natural Earth 1:110 млн (пакет world-atlas 2.0.2, countries-110m.json, общественное
достояние) в GeoJSON с русскими именами стран из справочника карточки и точками для кружков с числом.

Запуск: python -I scripts/stats/build_world_map.py <countries-110m.json> <выходной .json>. Имена берутся по
написаниям справочника (signal_card_dictionaries.json); заморские и спорные территории получают своё имя, но точку
страны не задают (Тайвань и Косово окрашиваются вместе с Китаем и Сербией, как их сводит справочник); малые страны,
которых нет в карте этого масштаба, получают точку по столице."""

import json
import pathlib
import sys

DICTIONARY = pathlib.Path(__file__).resolve().parents[2] / "oiltech_digest" / "signal_card_dictionaries.json"
EXTRA = {"dem. rep. congo": "ДР Конго", "central african rep.": "ЦАР", "s. sudan": "Южный Судан",
         "bosnia and herz.": "Босния и Герцеговина", "dominican rep.": "Доминиканская Республика",
         "eq. guinea": "Экваториальная Гвинея", "solomon is.": "Соломоновы Острова", "côte d'ivoire": "Кот-д'Ивуар",
         "macedonia": "Северная Македония", "eswatini": "Эсватини", "timor-leste": "Восточный Тимор",
         # Справочник стран карточки сводит Тайвань к Китаю, Косово к Сербии: на карте они окрашиваются вместе.
         "taiwan": "Китай", "kosovo": "Сербия"}
TERRITORY = {"greenland": "Гренландия", "falkland is.": "Фолклендские острова", "puerto rico": "Пуэрто-Рико",
             "fr. s. antarctic lands": "Французские Южные территории", "new caledonia": "Новая Каледония",
             "w. sahara": "Западная Сахара", "somaliland": "Сомалиленд", "n. cyprus": "Северный Кипр"}
SMALL = {"Сингапур": [103.8, 1.35], "Бахрейн": [50.55, 26.07], "Мальта": [14.4, 35.9], "Маврикий": [57.55, -20.2],
         "Мальдивы": [73.5, 3.2], "Сейшельские Острова": [55.45, -4.6], "Барбадос": [-59.55, 13.15],
         "Люксембург": [6.13, 49.61], "Андорра": [1.52, 42.5], "Монако": [7.42, 43.74], "Лихтенштейн": [9.55, 47.14]}


def decode(topo: dict) -> list[dict]:
    (sx, sy), (tx, ty) = topo["transform"]["scale"], topo["transform"]["translate"]
    arcs = []
    for arc in topo["arcs"]:
        x = y = 0
        points = []
        for dx, dy in arc:
            x, y = x + dx, y + dy
            points.append([x * sx + tx, y * sy + ty])
        arcs.append(points)

    def ring(indices):
        out = []
        for k, index in enumerate(indices):
            segment = arcs[index] if index >= 0 else arcs[~index][::-1]
            out.extend(segment if k == 0 else segment[1:])
        return out

    features = []
    for geometry in topo["objects"]["countries"]["geometries"]:
        if geometry["type"] == "Polygon":
            polys = [[ring(r) for r in geometry["arcs"]]]
        elif geometry["type"] == "MultiPolygon":
            polys = [[ring(r) for r in poly] for poly in geometry["arcs"]]
        else:
            continue
        features.append({"name": geometry["properties"]["name"], "polys": polys})
    return features


def centroid(ring):
    area = cx = cy = 0.0
    for (x0, y0), (x1, y1) in zip(ring, ring[1:]):
        f = x0 * y1 - x1 * y0
        area, cx, cy = area + f, cx + (x0 + x1) * f, cy + (y0 + y1) * f
    return (abs(area) / 2, [cx / (3 * area), cy / (3 * area)]) if area else (0.0, ring[0])


def rounded(obj):
    return [rounded(item) for item in obj] if isinstance(obj[0], list) else [round(obj[0], 2), round(obj[1], 2)]


def build(topo: dict) -> dict:
    aliases = {}
    for country in json.loads(DICTIONARY.read_text())["countries"]:
        for alias in [country["name"], *country.get("aliases", [])]:
            aliases[alias.lower()] = country["name"]
    best, features, unnamed = {}, [], []
    for feature in decode(topo):
        key = feature["name"].lower()
        if key == "antarctica":
            continue
        for poly in feature["polys"]:
            for ring in poly:  # линия смены дат: кольцо с обоих краёв карты сдвигается вправо
                if any(x > 150 for x, _ in ring) and any(x < -150 for x, _ in ring):
                    for point in ring:
                        if point[0] < 0:
                            point[0] += 360
        own = False
        if key in TERRITORY:
            name = TERRITORY[key]
        else:
            name = aliases.get(key) or EXTRA.get(key)
            own = bool(name and name.lower() in aliases)
            if not own:
                unnamed.append(feature["name"])
                name = feature["name"]
        if own:
            biggest = max((centroid(poly[0]) for poly in feature["polys"]), key=lambda item: item[0])
            if name not in best or best[name][0] < biggest[0]:
                best[name] = biggest
        polys = rounded(feature["polys"])
        geometry = {"type": "Polygon", "coordinates": polys[0]} if len(polys) == 1 else {
            "type": "MultiPolygon", "coordinates": polys}
        features.append({"type": "Feature", "properties": {"name": name}, "geometry": geometry})
    points = {name: [round(value[1][0], 2), round(value[1][1], 2)] for name, value in best.items()}
    for name, point in SMALL.items():
        points.setdefault(name, point)
    if unnamed:
        print("без русского имени:", ", ".join(unnamed), file=sys.stderr)
    return {"type": "FeatureCollection", "features": features, "points": points}


if __name__ == "__main__":
    source, target = map(pathlib.Path, sys.argv[1:3])
    result = build(json.loads(source.read_text()))
    target.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    print(f"{target.name}: {len(result['features'])} стран, {len(result['points'])} точек, {target.stat().st_size // 1024} КБ")
