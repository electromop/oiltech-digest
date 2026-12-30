import type { IndustryEvent } from "../../api/industryEvents";
import { shortRange } from "./dates";
import { areaOf, spot } from "./geo";
import { settle, type Box, type Place } from "./labels";
import { textWidth } from "./measure";
import { cityOf, countSignals, listed, type Scope } from "./model";

// Города на карте: мероприятия одного города и соседних городов одной области собраны в кружок с числом, рядом подпись.

export type Town = { key: string; names: string[]; area: string; u: number; v: number; events: IndustryEvent[] };
export type Laid = { town: Town; x: number; y: number; lines: string[]; at: Place | null };
export type Look = { width: number; height: number; compact: boolean; touch: boolean; large: boolean; zoomed: boolean; scope: Scope;
  // Все мероприятия карты прошли: под городами сразу видно, сколько у них сигналов.
  past: boolean };

export const CAPTION = "в круге число мероприятий";
const NEAR_TOWNS = 24;
const COMPACT_DOT = 4;

export const isBig = (width: number) => width >= 1000;
// На небольшой карте мира подписи мельче: у Каспия и Северного моря города стоят вплотную.
const NARROW_WORLD = 560;
export const labelSize = (look: Look) => (isBig(look.width) ? 16 : look.scope === "world" && look.width < NARROW_WORLD ? 12 : 14);

export function dotRadius({ compact, touch, zoomed, scope, width }: Look): number {
  if (compact) return COMPACT_DOT;
  if (touch) return 9;
  if (zoomed || scope === "ru") return isBig(width) ? 13 : 11;
  return isBig(width) ? 11 : 8.5;
}

export function townsOf(list: IndustryEvent[], scope: Scope, scale: number): Town[] {
  const found: Town[] = [];
  for (const e of list) {
    const at = spot(e, scope);
    if (!at) continue;
    const area = areaOf(e);
    const name = cityOf(e);
    const town = found.find((one) => one.names.includes(name))
      ?? found.find((one) => one.area === area && Math.hypot(one.u - at[0], one.v - at[1]) * scale < NEAR_TOWNS);
    if (!town) found.push({ key: name, names: [name], area, u: at[0], v: at[1], events: [e] });
    else {
      town.events.push(e);
      if (!town.names.includes(name)) town.names.push(name);
    }
  }
  for (const town of found) {
    const held = (name: string) => town.events.filter((e) => cityOf(e) === name).length;
    town.names.sort((a, b) => held(b) - held(a));
  }
  return found;
}

// Соседние города ближе кружка: кружки чуть расходятся, чтобы был виден каждый.
function spread(seen: { x: number; y: number }[], radius: number) {
  for (let turn = 0; turn < 24; turn += 1) for (let i = 0; i < seen.length; i += 1) for (let j = i + 1; j < seen.length; j += 1) {
    const [a, b] = [seen[i], seen[j]];
    const far = Math.hypot(b.x - a.x, b.y - a.y) || 0.01;
    const need = radius * 2 + 1 - far;
    if (need <= 0) continue;
    const sx = ((b.x - a.x) / far) * need * 0.25;
    const sy = ((b.y - a.y) / far) * need * 0.25;
    [a.x, a.y, b.x, b.y] = [a.x - sx, a.y - sy, b.x + sx, b.y + sy];
  }
}

// Подписи городов в окне карты. Одинаково у всех: целиком подписаны только города, при приближении и у прошедших под
// каждым ещё мероприятия; места не хватило хоть одному, под всеми остаются одни города.
export function layTowns(towns: Town[], place: (town: Town) => { x: number; y: number }, look: Look): { laid: Laid[]; note: boolean } {
  const { width, height, compact, touch, large, past, zoomed } = look;
  const radius = dotRadius(look);
  const seen = towns.map((town) => ({ town, ...place(town) })).filter((p) => p.x > 0 && p.x < width && p.y > 0 && p.y < height);
  spread(seen, radius);
  if (compact) return { laid: seen.map((p) => ({ ...p, lines: [], at: null })), note: false };
  const size = labelSize(look);
  const fine = isBig(width) ? 14 : 12;
  const under = (town: Town) => town.events.map((e) => (e.past ? `${e.short}, ${countSignals(e.signals)}` : `${shortRange(e)}, ${e.short}`));
  const attempt = (named: boolean, note: boolean) => {
    const pins = seen.map((p) => {
      const lines = named ? under(p.town) : [];
      const widest = Math.max(textWidth(listed(p.town.names), size, true), ...lines.map((line) => textWidth(line, fine)));
      return { ...p, r: radius, lines, w: widest * 1.02 + 8, h: size * 1.3 + lines.length * fine * 1.28 };
    });
    // Пояснение о числах в кружках занимает левый нижний угол, города его обходят.
    const corner: Box[] = note ? [{ l: 12, t: height - (large ? 34 : 30), r: 20 + textWidth(CAPTION, large ? 14 : 12), b: height - 8 }] : [];
    return { pins, note, ...settle(pins, width, height, corner, touch ? 3 : 24) };
  };
  const clashes = (one: ReturnType<typeof attempt>) => one.places.filter((p) => p.clash).length;
  let best = attempt(past || zoomed, !zoomed);
  if (!best.clean) best = attempt(false, !zoomed);
  // На узком телефоне пояснение уступает место городам.
  if (!best.clean && best.note) {
    const free = attempt(false, false);
    if (clashes(free) < clashes(best)) best = free;
  }
  return { laid: best.pins.map((p, i) => ({ town: p.town, x: p.x, y: p.y, lines: p.lines, at: best.places[i] })), note: best.note };
}
