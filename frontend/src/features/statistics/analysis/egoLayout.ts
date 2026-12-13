// Схема связей вокруг одной компании: центр и партнёры рамками в колонках (на узком месте в одну). Линия к партнёру
// выходит из своей точки края центра и подходит к середине рамки; у линий одной колонки общие абсциссы опорных
// точек, порядок точек выхода тот же, что у рамок, поэтому линии нигде не пересекаются и не заходят в рамки.

export type Partner = { name: string; n: number; deal: boolean; tech: boolean };

export type CenterItem = {
  kind: "center"; name: string; x0: number; y0: number; w: number; h: number; label: string; sub: string; active: boolean;
};
export type PartnerItem = {
  kind: "partner"; name: string; n: number; order: number; dir: 1 | -1; bx: number; by: number; bw: number; bh: number;
  label: string; sx: number; sy: number; ex: number; ey: number; mx: number; lw: number; deal: boolean; tech: boolean;
  selected: boolean;
};
export type EgoItem = CenterItem | PartnerItem;

export const ROW = 36;
const BOX = 26;

let canvas: CanvasRenderingContext2D | null | undefined;

// Ширина текста шрифтом экрана; без канвы (тесты) по средней ширине знака.
export function textWidth(text: string, font: string): number {
  if (canvas === undefined) canvas = typeof document === "undefined" ? null : document.createElement("canvas").getContext("2d");
  if (!canvas) return text.length * 7.4;
  canvas.font = font;
  return canvas.measureText(text).width;
}

export function fitText(text: string, maxWidth: number, font: string): string {
  if (textWidth(text, font) <= maxWidth) return text;
  let low = 0;
  let high = text.length;
  while (low < high) {
    const middle = (low + high + 1) >> 1;
    if (textWidth(`${text.slice(0, middle)}…`, font) <= maxWidth) low = middle;
    else high = middle - 1;
  }
  return `${text.slice(0, low).trimEnd()}…`;
}

export function oneColumn(width: number): boolean {
  return width < 720;
}

export function capFor(width: number): number {
  return oneColumn(width) ? 12 : 20;
}

export function egoHeight(partnerCount: number, width: number): number {
  const shown = Math.min(partnerCount, capFor(width));
  const rows = oneColumn(width) ? shown : Math.ceil(shown / 2);
  return Math.max(oneColumn(width) ? 180 : 240, Math.max(rows, 1) * ROW + 36);
}

type Input = {
  center: string;
  centerSub: string;
  partners: Partner[];
  width: number;
  selected: string | null;
  active: boolean;
  fonts: { regular: string; bold: string; center: string; small: string };
};

export function egoLayout({ center, centerSub, partners, width, selected, active, fonts }: Input): EgoItem[] {
  const one = oneColumn(width);
  const cap = capFor(width);
  let shown = partners.slice(0, cap);
  if (selected && !shown.some((p) => p.name === selected)) {
    const chosen = partners.find((p) => p.name === selected);
    if (chosen) shown = [...shown.slice(0, cap - 1), chosen];
  }
  const sides: Partner[][] = one ? [shown, []] : [shown.filter((_, i) => i % 2 === 0), shown.filter((_, i) => i % 2 === 1)];
  const most = Math.max(sides[0].length, sides[1].length, 1);
  const height = egoHeight(partners.length, width);
  const cy = height / 2;
  const cw = Math.min(one ? 132 : 210, Math.ceil(Math.max(textWidth(center, fonts.center), textWidth(centerSub, fonts.small))) + 32);
  const ch = Math.max(46, most * 6 + 18);
  const cx = one ? cw / 2 + 2 : width / 2;
  const gap = one ? Math.max(34, Math.min(70, width * 0.1)) : Math.max(70, Math.min(170, width * 0.13));
  const xR = cx + cw / 2 + gap;
  const xL = cx - cw / 2 - gap;
  const maxBox = one ? Math.min(width - xR - 4, 400) : Math.max(90, Math.min(240, width - xR - 6, xL - 6));
  const items: EgoItem[] = [{ kind: "center", name: center, x0: cx - cw / 2, y0: cy - ch / 2, w: cw, h: ch,
    label: fitText(center, cw - 20, fonts.center), sub: centerSub, active }];
  sides.forEach((side, sideIndex) => {
    const dir: 1 | -1 = sideIndex === 0 ? 1 : -1;
    const k = side.length;
    const spread = Math.min(6, (ch - 14) / Math.max(1, k - 1));
    side.forEach((partner, i) => {
      const count = String(partner.n);
      const bw = Math.min(maxBox, Math.ceil(textWidth(partner.name, fonts.regular) + textWidth(count, fonts.bold)) + 34);
      const by = cy + (i - (k - 1) / 2) * ROW;
      const sx = cx + (dir * cw) / 2;
      const ex = dir > 0 ? xR : xL;
      const sy = cy + (i - (k - 1) / 2) * spread;
      items.push({ kind: "partner", name: partner.name, n: partner.n, order: items.length, dir,
        bx: dir > 0 ? xR : xL - bw, by: by - BOX / 2, bw, bh: BOX,
        label: fitText(partner.name, bw - 30 - textWidth(count, fonts.bold), fonts.regular),
        sx, sy, ex, ey: by, mx: (sx + ex) / 2, lw: 1.25 + Math.min(2.25, (partner.n - 1) * 0.75), deal: partner.deal,
        tech: partner.tech, selected: partner.name === selected });
    });
  });
  return items;
}
