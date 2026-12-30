"""Данные карт раздела «Конференции» из открытых наборов. Запуск, когда меняется состав регионов или список городов:

    python scripts/industry_events/make_map_data.py <ne_10m_admin_1_states_provinces без расширения> <cities15000.txt>

Границы регионов: Natural Earth, 10m Admin 1 (общественное достояние, naturalearthdata.com). Из них собираются 89 субъектов
Российской Федерации в проекции Альберса и внешний контур страны для карты мира. Соседи прореживаются по общим дугам и не
расходятся. Города: GeoNames cities15000 (CC BY 4.0, geonames.org), координаты по русскому названию и стране.

Пишет frontend/src/features/industryEvents/ru-regions.json и oiltech_digest/industry_event_cities.json."""

from __future__ import annotations

from collections import defaultdict
import heapq
import json
import math
from pathlib import Path
import re
import struct
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
REGIONS_OUT = ROOT / "frontend/src/features/industryEvents/ru-regions.json"
CITIES_OUT = ROOT / "oiltech_digest/industry_event_cities.json"
WIDTH = 4000
# Доля точек, которая остаётся после прореживания: на карте экрана шаг мельче пикселя не виден.
KEEP_REGIONS, KEEP_OUTLINE = 0.13, 0.04
# Имя на экране по коду набора. Остальные берутся из набора как есть.
NAMES = {
    "RU-AL": "Алтай", "RU-ALT": "Алтайский край", "RU-BA": "Башкортостан", "RU-KO": "Коми", "RU-SA": "Саха (Якутия)",
    "RU-SE": "Северная Осетия", "RU-YEV": "Еврейская АО", "RU-NEN": "Ненецкий АО", "RU-CHU": "Чукотский АО",
    "RU-KHM": "Ханты-Мансийский АО", "RU-YAN": "Ямало-Ненецкий АО", "UA-43": "Крым", "UA-40": "Севастополь",
    "UA-14": "Донецкая Народная Республика", "UA-09": "Луганская Народная Республика", "UA-23": "Запорожская область",
    "UA-65": "Херсонская область",
}
# Города, у которых в наборе нет русского названия: страна, имя по-русски, имя в наборе.
ALSO = (("США", "Вудлендс", "The Woodlands"),)
JOINED = ("UA-14", "UA-09", "UA-23", "UA-65")
# Те же регионы, Крым и Севастополь в кодах GeoNames: их города тоже российские, как на карте.
JOINED_CITIES = ("05", "14", "26", "08", "11", "20")
Point = tuple[float, float]


def read_polygons(base: str) -> list[tuple[dict[str, str], list[list[Point]]]]:
    table = Path(base + ".dbf").read_bytes()
    count, head, size = struct.unpack("<IHH", table[4:12])
    fields, at = [], 32
    while table[at] != 0x0D:
        fields.append((table[at:at + 11].split(b"\0")[0].decode(), table[at + 16]))
        at += 32
    rows = []
    for index in range(count):
        row, at = {}, head + index * size + 1
        for name, width in fields:
            row[name] = table[at:at + width].decode("utf-8", "replace").strip("\0 ")
            at += width
        rows.append(row)
    shapes, at, body = [], 100, Path(base + ".shp").read_bytes()
    while at < len(body):
        words = struct.unpack(">I", body[at + 4:at + 8])[0]
        record = body[at + 8:at + 8 + words * 2]
        at += 8 + words * 2
        rings: list[list[Point]] = []
        if struct.unpack("<I", record[:4])[0] == 5:
            parts, points = struct.unpack("<II", record[36:44])
            starts = [*struct.unpack(f"<{parts}I", record[44:44 + 4 * parts]), points]
            flat = struct.unpack(f"<{points * 2}d", record[44 + 4 * parts:44 + 4 * parts + 16 * points])
            rings = [[(flat[2 * i], flat[2 * i + 1]) for i in range(starts[k], starts[k + 1])] for k in range(parts)]
        shapes.append(rings)
    return list(zip(rows, shapes))


def east(point: Point) -> Point:
    """Долгота Чукотки за 180-м меридианом продолжает счёт: страна не разрезана."""
    lon, lat = point
    return (round(lon + 360 if lon < -20 else lon, 6), round(lat, 6))


def closed(ring: list[Point]) -> list[Point]:
    """Точки кольца без повторов подряд и без замыкающей."""
    out = [point for i, point in enumerate(ring) if point != ring[i - 1]]
    return out[:-1] if len(out) > 1 and out[0] == out[-1] else out


def cut_into_arcs(regions: dict[str, list[list[Point]]]) -> tuple[dict[tuple[Point, ...], int], dict[str, list[int]]]:
    """Дуги между узлами: участок границы двух соседей одна дуга. Регион: номера дуг, обратная с минусом (~номер)."""
    around: dict[Point, set[frozenset[Point]]] = defaultdict(set)
    for rings in regions.values():
        for ring in rings:
            for i, point in enumerate(ring):
                around[point].add(frozenset((ring[i - 1], ring[(i + 1) % len(ring)])))
    arcs: dict[tuple[Point, ...], int] = {}
    parts: dict[str, list[int]] = defaultdict(list)
    for name, rings in regions.items():
        for ring in rings:
            nodes = [i for i, point in enumerate(ring) if len(around[point]) > 1] or [ring.index(min(ring))]
            for start, end in zip(nodes, [*nodes[1:], nodes[0] + len(ring)]):
                arc = tuple(ring[i % len(ring)] for i in range(start, end + 1))
                back = arc[::-1]
                if back in arcs:
                    parts[name].append(~arcs[back])
                else:
                    parts[name].append(arcs.setdefault(arc, len(arcs)))
    return arcs, parts


def join(ids: list[int], lines: list[list[Point]]) -> list[list[Point]]:
    """Кольца из дуг. Дуга, пройденная туда и обратно, внутренняя (разрез по 180-му меридиану), её нет."""
    inner = {i for i in ids if ~i in ids}
    rest = [i for i in ids if i not in inner]
    line = {i: (lines[i] if i >= 0 else lines[~i][::-1]) for i in rest}
    starts = defaultdict(list)
    for i in rest:
        starts[line[i][0]].append(i)
    rings, used = [], set()
    for first in rest:
        if first in used:
            continue
        ring, i = [], first
        while i is not None and i not in used:
            used.add(i)
            ring += line[i][:-1]
            i = next((j for j in starts[line[i][-1]] if j not in used), None)
        rings.append(ring)
    return rings


def thinned(line: list[Point], limit: float) -> list[Point]:
    """Прореживание Висвалингама: точки, треугольник которых меньше limit, убраны; концы дуги на месте."""
    count = len(line)
    if count < 4:
        return line
    before, after, alive = list(range(-1, count - 1)), list(range(1, count + 1)), [True] * count
    weight = [math.inf] * count
    heap: list[tuple[float, int]] = []
    for i in range(1, count - 1):
        weight[i] = triangle(line[i - 1], line[i], line[i + 1])
        heapq.heappush(heap, (weight[i], i))
    left, ring = count, line[0] == line[-1]
    while heap:
        area, i = heapq.heappop(heap)
        if not alive[i] or area != weight[i]:
            continue
        if area > limit or (ring and left <= 5):
            break
        alive[i], left = False, left - 1
        after[before[i]], before[after[i]] = after[i], before[i]
        for j in (before[i], after[i]):
            if 0 < j < count - 1:
                weight[j] = max(area, triangle(line[before[j]], line[j], line[after[j]]))
                heapq.heappush(heap, (weight[j], j))
    return [line[i] for i in range(count) if alive[i]]


def triangle(a: Point, b: Point, c: Point) -> float:
    return abs((b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1])) / 2


def area_of(ring: list[Point]) -> float:
    return abs(sum(ring[i - 1][0] * ring[i][1] - ring[i][0] * ring[i - 1][1] for i in range(len(ring)))) / 2


def keep_share(lines: list[list[Point]], share: float) -> list[list[Point]]:
    total, low, high = sum(map(len, lines)), 0.0, 400.0
    for _ in range(22):
        middle = (low + high) / 2
        if sum(len(thinned(line, middle)) for line in lines) > total * share:
            low = middle
        else:
            high = middle
    return [thinned(line, high) for line in lines]


def albers():
    """Равновеликая проекция Альберса с параллелями 52 и 64 и срединным меридианом 100: обычный вид карты России."""
    first, second, centre = math.radians(52), math.radians(64), 100.0
    n = (math.sin(first) + math.sin(second)) / 2
    c = math.cos(first) ** 2 + 2 * n * math.sin(first)
    r0 = math.sqrt(c - 2 * n * math.sin(math.radians(56))) / n

    def project(point: Point) -> Point:
        r = math.sqrt(c - 2 * n * math.sin(math.radians(point[1]))) / n
        angle = n * math.radians(point[0] - centre)
        return r * math.sin(angle), r * math.cos(angle) - r0

    return project, {"n": n, "c": c, "r0": r0, "l0": centre}


def make_regions(base: str) -> None:
    regions: dict[str, list[list[Point]]] = {}
    for row, rings in read_polygons(base):
        code = row["iso_3166_2"]
        if (row["adm0_a3"] == "RUS" and row["name_ru"]) or code in JOINED:
            name = NAMES.get(code, row["name_ru"])
            assert name not in regions, f"два региона с именем {name}"
            regions[name] = [closed([east(point) for point in ring]) for ring in rings]
    assert len(regions) == 89, f"регионов {len(regions)}, а не 89"
    arcs, parts = cut_into_arcs(regions)
    project, shape = albers()
    flat = [[project(point) for point in arc] for arc in arcs]
    x0, x1 = min(p[0] for a in flat for p in a), max(p[0] for a in flat for p in a)
    y0, y1 = min(p[1] for a in flat for p in a), max(p[1] for a in flat for p in a)
    k = WIDTH / (x1 - x0)
    sheet = keep_share([[((x - x0) * k, (y - y0) * k) for x, y in arc] for arc in flat], KEEP_REGIONS)
    out = []
    for name, ids in sorted(parts.items()):
        rings = join(ids, sheet)
        largest = max(map(area_of, rings))
        rings = [ring for ring in rings if area_of(ring) > 14 or area_of(ring) == largest]
        out.append({"name": name, "d": "".join("M" + "L".join(f"{x:.0f} {y:.0f}" for x, y in ring) + "Z" for ring in rings)})
    # Внешний контур для карты мира, в градусах: дуги, которые есть только у одного региона.
    uses = defaultdict(int)
    for ids in parts.values():
        for i in ids:
            uses[i if i >= 0 else ~i] += 1
    outer = [i for ids in parts.values() for i in ids if uses[i if i >= 0 else ~i] == 1]
    lines = keep_share([list(arc) for arc in arcs], KEEP_OUTLINE)
    outline = [ring for ring in join(outer, lines) if area_of(ring) > 0.25]
    REGIONS_OUT.write_text(json.dumps({
        "width": WIDTH, "height": round((y1 - y0) * k), "albers": {**shape, "x0": x0, "y0": y0, "k": k}, "regions": out,
        "outline": [[[round(lon, 2), round(lat, 2)] for lon, lat in ring] for ring in outline],
    }, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"регионы: {len(out)}, точек {sum(map(len, arcs))} -> {sum(map(len, sheet))}, {REGIONS_OUT.stat().st_size // 1024} КБ")


def make_cities(base: str, cities: str) -> None:
    from oiltech_digest.signal_card_countries import Countries
    from oiltech_digest.signal_card_pack import load_dictionaries

    known = Countries(load_dictionaries())
    country = {row["iso_a2"]: known.canonical(row["admin"]) for row, _ in read_polygons(base) if known.canonical(row["admin"])}
    russian = re.compile(r"[А-ЯЁ][А-Яа-яЁё\- ]+")
    found: dict[str, dict[str, tuple[int, float, float]]] = defaultdict(dict)
    for line in Path(cities).read_text(encoding="utf-8").splitlines():
        cell = line.split("\t")
        people, place = int(cell[14] or 0), country.get(cell[8])
        if cell[8] == "UA" and cell[10] in JOINED_CITIES:
            place = "Россия"
        capital = cell[7] == "PPLC"
        if not place or not (place == "Россия" or capital or people >= 60_000):
            continue
        named = {part.strip() for part in cell[3].split(",")} | {name for where, name, own in ALSO
                                                                 if (where, own) == (place, cell[1])}
        for name in named:
            if russian.fullmatch(name) and people >= found[place].get(name, (-1,))[0]:
                found[place][name] = (people, round(float(cell[5]), 2), round(float(cell[4]), 2))
    out = {place: {name: [lon, lat] for name, (_, lon, lat) in sorted(names.items())} for place, names in sorted(found.items())}
    CITIES_OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"города: {sum(map(len, out.values()))} названий, стран {len(out)}, {CITIES_OUT.stat().st_size // 1024} КБ")


if __name__ == "__main__":
    make_regions(sys.argv[1])
    make_cities(sys.argv[1], sys.argv[2])
