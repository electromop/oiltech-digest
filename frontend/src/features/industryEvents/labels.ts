// Подписи городов на карте: каждая встаёт рядом со своей точкой туда, где не закрывает соседей. Ушедшую далеко держит
// выноска.

export type Box = { l: number; t: number; r: number; b: number };
export type Pin = { x: number; y: number; r: number; w: number; h: number };
export type Place = { hide: boolean; clash: boolean; dx: number; dy: number; line: number; angle: number; side: "left" | "right" | "middle" };

const STEPS = [0, 6, 14, 24, 36, 50, 66, 84, 104, 130];
const TURNS = Array.from({ length: 24 }, (_, i) => (i * Math.PI) / 12);
const PASSES = 6;
const FAR_OUT = 1e6;

const boxOf = (x: number, y: number, w: number, h: number): Box => ({ l: x - w / 2, t: y - h / 2, r: x + w / 2, b: y + h / 2 });

function shared(a: Box, b: Box, pad: number): number {
  const w = Math.min(a.r, b.r) - Math.max(a.l, b.l) + pad;
  const h = Math.min(a.b, b.b) - Math.max(a.t, b.t) + pad;
  return w > 0 && h > 0 ? w * h : 0;
}

const nearest = (b: Box, x: number, y: number) => [Math.min(b.r, Math.max(b.l, x)), Math.min(b.b, Math.max(b.t, y))] as const;

function away(b: Box, dot: Box): number {
  const [cx, cy] = [(dot.l + dot.r) / 2, (dot.t + dot.b) / 2];
  const [x, y] = nearest(b, cx, cy);
  return Math.hypot(x - cx, y - cy);
}

function crosses(x: number, y: number, tx: number, ty: number, b: Box): boolean {
  for (let i = 1; i < 12; i += 1) {
    const px = x + ((tx - x) * i) / 12;
    const py = y + ((ty - y) * i) / 12;
    if (px > b.l && px < b.r && py > b.t && py < b.b) return true;
  }
  return false;
}

// cost: насколько далеко и удобно, вместе с наложениями; clash: только наложения, они решают, показывать ли подпись.
type Put = { box: Box; dx: number; dy: number; cost: number; clash: number };
type Field = { pins: Pin[]; dots: Box[]; width: number; height: number; walls: Box[] };

function bestPlace(i: number, put: (Put | null)[], field: Field): Put {
  const { pins, dots, width, height, walls } = field;
  const p = pins[i];
  let best = Infinity;
  let found = put[i];
  for (const step of STEPS) {
    if (step >= best) break;
    for (const turn of TURNS) {
      const c = Math.cos(turn);
      const s = Math.sin(turn);
      const reach = p.r + 5 + step;
      const dx = c * (reach + p.w / 2);
      const dy = s * (reach + p.h / 2);
      const box = boxOf(p.x + dx, p.y + dy, p.w, p.h);
      let soft = step + (step * step) / 60 + (Math.abs(s) > 0.05 ? 3 : 0) + (c < -0.05 ? 1 : 0);
      let clash = box.l < 4 || box.t < 4 || box.r > width - 4 || box.b > height - 4 ? FAR_OUT : 0;
      for (const wall of walls) clash += shared(box, wall, 4) * 4;
      clash += shared(box, dots[i], 1) * 4;
      if (soft + clash >= best) continue;
      const [nx, ny] = nearest(box, p.x, p.y);
      for (let j = 0; j < pins.length && soft + clash < best; j += 1) {
        if (j === i) continue;
        clash += shared(box, dots[j], 1) * 16;
        // Подпись ближе к чужой точке, чем к своей, читается как чужая.
        if (away(box, dots[j]) - pins[j].r < away(box, dots[i]) - p.r) soft += 45;
        const other = put[j];
        if (other) clash += shared(box, other.box, 0) * 12;
        if (step > 6) {
          if (crosses(p.x, p.y, nx, ny, dots[j])) clash += 400;
          if (other && crosses(p.x, p.y, nx, ny, other.box)) clash += 400;
        }
      }
      if (soft + clash < best) {
        best = soft + clash;
        found = { box, dx, dy, cost: best, clash };
      }
    }
  }
  return found!;
}

function tryOrder(order: number[], field: Field): Put[] {
  const put: (Put | null)[] = field.pins.map(() => null);
  for (let pass = 0; pass < PASSES; pass += 1) {
    let moved = false;
    for (const i of order) {
      const was = put[i];
      const next = bestPlace(i, put, field);
      put[i] = next;
      if (!was || was.dx !== next.dx || was.dy !== next.dy) moved = true;
    }
    if (!moved) break;
  }
  return put as Put[];
}

// clean: ни одна подпись не легла на соседа и ни одна выноска не прошла через чужое. more: сколько ещё перемешанных порядков
// пробовать на тесной карте; на телефоне их мало, иначе раскладка заметно подвисает.
export function settle(pins: Pin[], width: number, height: number, walls: Box[], more: number): { places: Place[]; clean: boolean } {
  const field: Field = { pins, dots: pins.map((p) => boxOf(p.x, p.y, p.r * 2, p.r * 2)), width, height, walls };
  const crowd = pins.map((p) => pins.filter((q) => Math.hypot(p.x - q.x, p.y - q.y) < 110).length);
  const base = pins.map((_, i) => i);
  // Порядок решает, кому достанется место рядом: пробуем несколько и берём расстановку с меньшей ценой.
  const orders = [
    [...base].sort((a, b) => crowd[b] - crowd[a] || pins[b].w - pins[a].w),
    [...base].sort((a, b) => pins[b].w - pins[a].w),
    [...base].sort((a, b) => pins[a].w - pins[b].w),
    [...base].sort((a, b) => pins[a].y - pins[b].y),
    [...base].sort((a, b) => pins[b].x - pins[a].x),
  ];
  // Перемешанные порядки одни и те же при каждом открытии: карта не меняется сама собой.
  let seed = 7;
  const random = () => {
    seed = (seed * 16807) % 2147483647;
    return seed;
  };
  for (let n = 0; n < more; n += 1) orders.push(base.map((i) => [random(), i]).sort((a, b) => a[0] - b[0]).map((one) => one[1]));
  let put: Put[] = [];
  let total = Infinity;
  for (const [tried, order] of orders.entries()) {
    const next = tryOrder(order, field);
    const sum = next.reduce((n, one) => n + one.cost, 0);
    if (sum < total) [total, put] = [sum, next];
    // Чисто и близко, дальше искать незачем; чисто, но далеко, хватит первой дюжины порядков.
    if (put.every((one) => one.cost < 45) || (tried >= 11 && put.every((one) => one.clash === 0))) break;
  }
  const places = pins.map((p, i): Place => {
    const one = put[i];
    const [nx, ny] = nearest(one.box, p.x, p.y);
    const gap = Math.hypot(nx - p.x, ny - p.y) - p.r;
    return {
      hide: one.clash > 60, clash: one.clash > 0, dx: one.dx, dy: one.dy, line: gap > 12 ? gap - 3 : 0, angle: Math.atan2(ny - p.y, nx - p.x),
      side: one.box.l >= p.x ? "left" : one.box.r <= p.x ? "right" : "middle",
    };
  });
  return { places, clean: put.every((one) => one.clash === 0) };
}
