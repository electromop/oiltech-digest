import type { IndustryEvent } from "../../api/industryEvents";
import world from "../statistics/analysis/world-ru.json";
import { cityOf, HOME, isHome, type Scope } from "./model";
import russia from "./ru-regions.json";

// Две карты целиком: Россия по регионам в проекции Альберса и мир в проекции Natural Earth. У обеих один лист шириной 4000
// единиц, поэтому карта, приближение и подписи считаются одинаково. Контур России на карте мира тот же, что на карте
// регионов. Данные: scripts/industry_events/make_map_data.py.

export type Shape = { key: string; name: string; d: string };
export type Sheet = { width: number; height: number; shapes: Shape[]; point: (lon: number, lat: number) => [number, number] };
export type Frame = { x0: number; y0: number; x1: number; y1: number };
type Ring = [number, number][];
type WorldData = {
  features: { properties: { name: string }; geometry: { type: string; coordinates: unknown } }[];
  points: Record<string, [number, number]>;
};

const RAD = Math.PI / 180;
const WIDTH = 4000;
const WORLD_DATA = world as unknown as WorldData;

const albers = russia.albers;
const RUSSIA: Sheet = {
  width: russia.width,
  height: russia.height,
  shapes: russia.regions.map((region) => ({ key: region.name, name: region.name, d: region.d })),
  point(lon, lat) {
    // Чукотка за 180-м меридианом продолжает счёт долготы.
    const r = Math.sqrt(albers.c - 2 * albers.n * Math.sin(lat * RAD)) / albers.n;
    const angle = albers.n * ((lon < -20 ? lon + 360 : lon) - albers.l0) * RAD;
    return [(r * Math.sin(angle) - albers.x0) * albers.k, (r * Math.cos(angle) - albers.r0 - albers.y0) * albers.k];
  },
};

// Проекция Natural Earth, срединный меридиан 11°: Чукотка не разрезана.
function naturalEarth([lon, lat]: [number, number]): [number, number] {
  const l = (lon - 11) * RAD;
  const p = lat * RAD;
  const p2 = p * p;
  const p4 = p2 * p2;
  return [l * (0.8707 - 0.131979 * p2 + p4 * (-0.013791 + p4 * (0.003971 * p2 - 0.001529 * p4))),
    -(p * (1.007226 + p2 * (0.015085 + p4 * (-0.044475 + 0.028874 * p2 - 0.005916 * p4))))];
}

const WORLD: Sheet = (() => {
  const countries = WORLD_DATA.features.filter((one) => one.properties.name !== "Антарктида" && one.properties.name !== HOME).map((one) => ({
    name: one.properties.name,
    rings: one.geometry.type === "Polygon" ? (one.geometry.coordinates as Ring[]) : (one.geometry.coordinates as Ring[][]).flat(),
  }));
  // Россия последней: её контур ложится поверх соседей.
  countries.push({ name: HOME, rings: russia.outline as unknown as Ring[] });
  const flat = countries.map((one) => ({ name: one.name, rings: one.rings.map((ring) => ring.map(naturalEarth)) }));
  let [x0, x1, y0, y1] = [Infinity, -Infinity, Infinity, -Infinity];
  for (const one of flat) for (const ring of one.rings) for (const [x, y] of ring) {
    if (x < x0) x0 = x;
    if (x > x1) x1 = x;
    if (y < y0) y0 = y;
    if (y > y1) y1 = y;
  }
  const k = WIDTH / (x1 - x0);
  const at = ([x, y]: [number, number]): [number, number] => [(x - x0) * k, (y - y0) * k];
  const path = (ring: Ring) => `M${ring.map((p) => at(p).map((v) => v.toFixed(0)).join(" ")).join("L")}Z`;
  return {
    width: WIDTH,
    height: (y1 - y0) * k,
    shapes: flat.map((one, i) => ({ key: `${one.name}-${i}`, name: one.name, d: one.rings.map(path).join("") })),
    point: (lon, lat) => at(naturalEarth([lon, lat])),
  };
})();

export const SHEETS: Record<Scope, Sheet> = { ru: RUSSIA, world: WORLD };

// Точка мероприятия на листе. Города нет в справочнике: на карте мира середина его страны, на карте России точки нет.
export function spot(e: IndustryEvent, scope: Scope): [number, number] | null {
  const at = e.point ?? (scope === "world" && e.country ? WORLD_DATA.points[e.country] : undefined);
  return at ? SHEETS[scope].point(at[0], at[1]) : null;
}

const ringsOf = (d: string) => d.split("M").slice(1).map((ring) => ring.replace("Z", "").split("L").map((p) => p.split(" ").map(Number) as [number, number]));
const REGIONS = russia.regions.map((region) => ({ name: region.name, rings: ringsOf(region.d) }));

function inside(x: number, y: number, ring: Ring): boolean {
  let on = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i, i += 1) {
    const [xi, yi] = ring[i];
    const [xj, yj] = ring[j];
    if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) on = !on;
  }
  return on;
}

// Регион города. Приморский город после прореживания берега может оказаться в воде: тогда ближайший регион.
const known = new Map<string, string>();
function regionAt(lon: number, lat: number): string {
  const key = `${lon} ${lat}`;
  const before = known.get(key);
  if (before !== undefined) return before;
  const [x, y] = RUSSIA.point(lon, lat);
  let found = REGIONS.find((region) => region.rings.some((ring) => inside(x, y, ring)))?.name;
  if (!found) {
    let best = Infinity;
    for (const region of REGIONS) for (const ring of region.rings) for (const [rx, ry] of ring) {
      const far = Math.hypot(rx - x, ry - y);
      if (far < best) [best, found] = [far, region.name];
    }
  }
  known.set(key, found ?? "");
  return found ?? "";
}

// Город, который сам регион: на карте страны он меньше точки, и прореженная граница могла его потерять.
const CITY_REGIONS = new Set(["Москва", "Санкт-Петербург", "Севастополь"]);

// Область на карте, где проходит мероприятие: регион России или страна; места нет на карте: пусто.
export function areaOf(e: IndustryEvent): string {
  if (!isHome(e)) return e.country ?? "";
  if (CITY_REGIONS.has(cityOf(e))) return cityOf(e);
  return e.point ? regionAt(e.point[0], e.point[1]) : "";
}

// Москва и Петербург на карте страны меньше курсора, поэтому область вокруг отвечает и за город.
const AROUND: Record<string, string> = { "Московская область": "Москва", "Ленинградская область": "Санкт-Петербург" };
export const answersFor = (area: string, name: string) => area === name || AROUND[area] === name;

// Рамка самого большого куска области в единицах листа, для приближения к ней.
export function frameOf(scope: Scope, name: string): Frame | null {
  let big: Frame | null = null;
  const size = (frame: Frame) => (frame.x1 - frame.x0) * (frame.y1 - frame.y0);
  for (const shape of SHEETS[scope].shapes) {
    if (shape.name !== name) continue;
    for (const ring of ringsOf(shape.d)) {
      const xs = ring.map((p) => p[0]);
      const ys = ring.map((p) => p[1]);
      const frame = { x0: Math.min(...xs), x1: Math.max(...xs), y0: Math.min(...ys), y1: Math.max(...ys) };
      if (!big || size(frame) > size(big)) big = frame;
    }
  }
  return big;
}
