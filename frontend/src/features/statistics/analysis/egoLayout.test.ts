import { describe, expect, it } from "vitest";
import { egoHeight, egoLayout } from "./egoLayout";
import type { PartnerItem } from "./egoLayout";

const FONTS = { regular: "13px sans-serif", bold: "700 13px sans-serif", center: "700 15px sans-serif", small: "12px sans-serif" };
const partners = Array.from({ length: 25 }, (_, index) => ({
  name: index % 3 ? `Партнёр ${index}` : `Очень длинное название компании партнёра номер ${index}`,
  n: 25 - index, deal: index % 2 === 0, tech: index % 4 === 0,
}));

function point(item: PartnerItem, t: number): [number, number] {
  const u = 1 - t;
  const x = u ** 3 * item.sx + 3 * u * u * t * item.mx + 3 * u * t * t * item.mx + t ** 3 * item.ex;
  const y = u ** 3 * item.sy + 3 * u * u * t * item.sy + 3 * u * t * t * item.ey + t ** 3 * item.ey;
  return [x, y];
}

describe("схема связей вокруг компании", () => {
  for (const width of [1100, 375]) {
    it(`при ширине ${width} рамки не накрывают друг друга, линии не пересекаются и не заходят в рамки`, () => {
      const items = egoLayout({ center: "Компания в центре", centerSub: "40 сигналов", partners, width, selected: "Партнёр 22",
        active: false, fonts: FONTS });
      const height = egoHeight(partners.length, width);
      const boxes = items.map((item) => (item.kind === "center" ? [item.x0, item.y0, item.x0 + item.w, item.y0 + item.h]
        : [item.bx, item.by, item.bx + item.bw, item.by + item.bh]));
      for (const [index, a] of boxes.entries()) {
        expect(a[0]).toBeGreaterThanOrEqual(0);
        expect(a[2]).toBeLessThanOrEqual(width);
        expect(a[3]).toBeLessThanOrEqual(height);
        for (const b of boxes.slice(index + 1)) {
          expect(a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3]).toBe(false);
        }
      }
      const links = items.filter((item): item is PartnerItem => item.kind === "partner");
      expect(links.length).toBe(width < 720 ? 12 : 20);
      expect(links.some((item) => item.name === "Партнёр 22" && item.selected)).toBe(true);
      for (const dir of [1, -1]) {
        const side = links.filter((item) => item.dir === dir).sort((a, b) => a.ey - b.ey);
        for (let t = 0.02; t < 1; t += 0.02) {
          for (let i = 1; i < side.length; i += 1) {
            expect(point(side[i], t)[1] - point(side[i - 1], t)[1]).toBeGreaterThan((side[i].lw + side[i - 1].lw) / 2);
          }
        }
      }
      for (const link of links) {
        for (let t = 0.02; t < 0.99; t += 0.02) {
          const [x, y] = point(link, t);
          boxes.forEach((box, index) => {
            if (items[index] === link) return;
            expect(x > box[0] + 1 && x < box[2] - 1 && y > box[1] + 1 && y < box[3] - 1).toBe(false);
          });
        }
      }
    });
  }
});
