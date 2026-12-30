import { MAP_HEAD } from "./AreaMap";
import type { NearLook } from "./NearEvents";
import type { Scope } from "./model";

// Раскладка верха страницы: большая карта, рядом маленькая карта другой половины и «Ближайшие». Правая колонка всегда той же
// высоты, что большая карта, поэтому пустых полос не остаётся.

const GAP = 16;
// Стороны листа карты: ширина к высоте.
const RATIO: Record<Scope, number> = { ru: 1.863, world: 2.22 };
const BORDERS = 2;
const NEAR_HEAD = 46;
// Строка «Ближайших»: в две строки текста, в три и в три крупных.
const TIGHT_ROW = 58;
const USUAL_ROW = 76;
const BIG_ROW = 96;
const BIG_FROM_WIDTH = 320;
// Карточка «Ближайших» на большом экране с шапкой блока.
const CARDS = 256;

export type TopLayout = { side: number; map: number; small: number; roomy: boolean; look: NearLook; count: number };

export function topLayout(width: number, windowHeight: number, scope: Scope): TopLayout {
  const other: Scope = scope === "ru" ? "world" : "ru";
  const roomy = width >= 1400;
  const huge = width >= 1900;
  const side = huge ? Math.round(width * 0.44) : roomy ? Math.round(width * 0.36) : Math.max(280, Math.round(width * 0.3));
  const map = Math.round(Math.min((width - side - GAP) / RATIO[scope] + MAP_HEAD + GAP, Math.max(360, windowHeight * 0.52)));
  const natural = Math.min((side - BORDERS) / RATIO[other], (map - MAP_HEAD) * 0.62);
  if (roomy) return { side, map, small: Math.round(Math.min(natural, map - MAP_HEAD - GAP - CARDS)), roomy, look: "cards", count: huge ? 3 : 2 };
  // Маленькая карта и ближайшие делят высоту большой карты; когда места мало, уступает карта.
  const spare = map - MAP_HEAD - GAP - NEAR_HEAD;
  if (spare - natural < USUAL_ROW * 2) return { side, map, small: Math.round(Math.min(natural, spare - TIGHT_ROW * 2)), roomy, look: "tight", count: 2 };
  const small = Math.round(natural);
  const count = Math.floor((spare - small) / USUAL_ROW);
  return { side, map, small, roomy, look: (spare - small) / count >= BIG_ROW && side >= BIG_FROM_WIDTH ? "big" : "usual", count };
}

// Сколько рядов карточек предложить в пустых «Моих»: российские два ряда, мир остатком экрана, на невысоком его нет.
export const emptyRows = (windowHeight: number) => ({ home: 2, away: Math.max(0, Math.round((windowHeight - 722) / 200)) });
