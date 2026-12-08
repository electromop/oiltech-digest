import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { lowPerformance } from "../telegram/webApp";

// Тёмная тема дизайн-системы v2: текст не ниже 4,5:1 к своим фонам, метки, рамки полей и фокус не ниже 3:1.

const css = readFileSync(resolve(__dirname, "theme-dark.css"), "utf-8");
const dark = Object.fromEntries([...css.matchAll(/(--[\w-]+):\s*(#[0-9a-fA-F]{6})/g)].map((match) => [match[1], match[2]]));

function luminance(hex: string): number {
  const [r, g, b] = [1, 3, 5].map((index) => parseInt(hex.slice(index, index + 2), 16) / 255)
    .map((channel) => (channel <= 0.03928 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function ratio(a: string, b: string): number {
  const [light, darker] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (light + 0.05) / (darker + 0.05);
}

const SURFACES = ["--ot-background", "--ot-layer-01", "--ot-layer-02", "--ot-layer-hover", "--ot-field-01",
  "--ot-field-02", "--ot-selected-subtle", "--ot-layer-accent"];
const TEXT = ["--ot-text-primary", "--ot-text-secondary", "--ot-text-helper", "--ot-text-placeholder", "--ot-text-error",
  "--ot-link", "--ot-interactive", "--ot-button-tertiary"];
const MARKS = ["--ot-border-strong", "--ot-focus", "--ot-support-success", "--ot-support-warning", "--ot-support-error",
  "--ot-support-info", "--ot-marker-current", "--ot-border-interactive"];
const PAIRS: Array<[string, string]> = [
  ["--sem-ok-fg", "--sem-ok-bg"], ["--sem-warn-fg", "--sem-warn-bg"], ["--sem-bad-fg", "--sem-bad-bg"],
  ["--sem-muted-fg", "--sem-muted-bg"], ["--sem-info-fg", "--sem-info-bg"], ["--sem-special-fg", "--sem-special-bg"],
  ["--ot-kind-technology-fg", "--ot-kind-technology-bg"], ["--ot-kind-business-fg", "--ot-kind-business-bg"],
  ["--ot-shell-text", "--ot-shell-bg"], ["--ot-inverse-text", "--ot-inverse-bg"],
  ["--ot-text-on-color", "--ot-button-primary"], ["--ot-text-on-color", "--ot-button-danger"],
  ["--ot-text-on-color", "--ot-button-secondary"], ["--viz-ink", "--viz-surface"], ["--viz-muted", "--viz-surface"],
];

describe("тёмная тема", () => {
  it("текст читается на всех поверхностях: не ниже 4,5:1", () => {
    for (const text of TEXT) {
      for (const surface of SURFACES) {
        expect(ratio(dark[text], dark[surface]), `${text} на ${surface}`).toBeGreaterThanOrEqual(4.5);
      }
    }
    for (const [text, surface] of PAIRS) expect(ratio(dark[text], dark[surface]), `${text} на ${surface}`).toBeGreaterThanOrEqual(4.5);
  });

  it("метки, рамки полей и фокус видны: не ниже 3:1", () => {
    for (const mark of MARKS) {
      for (const surface of ["--ot-background", "--ot-layer-01", "--ot-field-01"]) {
        expect(ratio(dark[mark], dark[surface]), `${mark} на ${surface}`).toBeGreaterThanOrEqual(3);
      }
    }
    for (const mark of ["--viz-s1", "--viz-s2", "--viz-s3"]) expect(ratio(dark[mark], dark["--viz-surface"])).toBeGreaterThanOrEqual(3);
  });
});

describe("класс производительности Telegram", () => {
  it("LOW в строке агента Android выключает движение, остальные нет", () => {
    const base = "Mozilla/5.0 (Linux; Android 14; K) Chrome/113.0 Mobile Safari/537.36 Telegram-Android/11.3.3";
    expect(lowPerformance(`${base} (Google sdk_gphone64_arm64; Android 14; SDK 34; LOW)`)).toBe(true);
    expect(lowPerformance(`${base} (Google Pixel 8; Android 14; SDK 34; HIGH)`)).toBe(false);
    expect(lowPerformance("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)")).toBe(false);
  });
});
