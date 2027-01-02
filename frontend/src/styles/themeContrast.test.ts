import { describe, expect, it } from "vitest";
import darkCss from "./theme-dark.css?raw";
import tokensCss from "./tokens.css?raw";
import { lowPerformance } from "../telegram/webApp";

// Обе темы дизайн-системы v2: текст не ниже 4,5:1 к своим фонам, метки, рамки полей и фокус не ниже 3:1. Светлая
// тема это роли tokens.css (через примитивы), тёмная те же роли с заменами из theme-dark.css.

function declarations(css: string): Record<string, string> {
  return Object.fromEntries([...css.matchAll(/(--[\w-]+):\s*([^;]+);/g)].map((match) => [match[1], match[2].trim()]));
}

function palette(table: Record<string, string>): Record<string, string> {
  const resolve = (name: string, seen: Set<string> = new Set()): string | undefined => {
    const value = table[name];
    if (!value || seen.has(name)) return undefined;
    if (/^#[0-9a-fA-F]{6}$/.test(value)) return value;
    const reference = value.match(/^var\((--[\w-]+)\)$/);
    return reference ? resolve(reference[1], new Set([...seen, name])) : undefined;
  };
  return Object.fromEntries(Object.keys(table).map((name) => [name, resolve(name)]).filter(([, hex]) => hex)) as Record<string, string>;
}

const light = palette(declarations(tokensCss));
const dark = palette({ ...declarations(tokensCss), ...declarations(darkCss) });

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
  ["--ot-text-on-color", "--ot-button-secondary"], ["--ot-text-on-warning-fill", "--ot-support-warning-fill"],
  ["--ot-text-on-color", "--ot-button-primary-hover"], ["--ot-text-on-color", "--ot-button-danger-hover"],
  ["--ot-text-on-tertiary", "--ot-button-tertiary-hover"], ["--ot-text-on-tertiary", "--ot-button-tertiary-active"],
  ["--viz-ink", "--viz-surface"], ["--viz-muted", "--viz-surface"], ["--ot-text-on-color", "--ot-attention"],
];
// Метки на своих поверхностях: число колокольчика на шапке и на кнопке кабинета, точка у строки уведомления.
const OWN_MARKS: Array<[string, string]> = [
  ["--ot-attention", "--ot-shell-bg"], ["--ot-attention", "--ot-layer-01"], ["--ot-attention", "--ot-layer-02"],
];

for (const [name, theme] of [["светлая тема", light], ["тёмная тема", dark]] as const) {
  describe(name, () => {
    it("у каждой проверяемой роли есть цвет", () => {
      for (const role of [...SURFACES, ...TEXT, ...MARKS, ...PAIRS.flat(), "--viz-s1", "--viz-s2", "--viz-s3", "--viz-s4", "--viz-surface"]) {
        expect(theme[role], role).toMatch(/^#[0-9a-fA-F]{6}$/);
      }
    });

    it("текст читается на всех поверхностях: не ниже 4,5:1", () => {
      for (const text of TEXT) {
        for (const surface of SURFACES) {
          expect(ratio(theme[text], theme[surface]), `${text} на ${surface}`).toBeGreaterThanOrEqual(4.5);
        }
      }
      for (const [text, surface] of PAIRS) expect(ratio(theme[text], theme[surface]), `${text} на ${surface}`).toBeGreaterThanOrEqual(4.5);
    });

    it("метки, рамки полей и фокус видны: не ниже 3:1", () => {
      for (const mark of MARKS) {
        for (const surface of ["--ot-background", "--ot-layer-01", "--ot-field-01"]) {
          expect(ratio(theme[mark], theme[surface]), `${mark} на ${surface}`).toBeGreaterThanOrEqual(3);
        }
      }
      for (const [mark, surface] of OWN_MARKS) expect(ratio(theme[mark], theme[surface]), `${mark} на ${surface}`).toBeGreaterThanOrEqual(3);
      for (const mark of ["--viz-s1", "--viz-s2", "--viz-s3", "--viz-s4"]) expect(ratio(theme[mark], theme["--viz-surface"]), mark).toBeGreaterThanOrEqual(3);
    });
  });
}

describe("класс производительности Telegram", () => {
  it("LOW в строке агента Android выключает движение, остальные нет", () => {
    const base = "Mozilla/5.0 (Linux; Android 14; K) Chrome/113.0 Mobile Safari/537.36 Telegram-Android/11.3.3";
    expect(lowPerformance(`${base} (Google sdk_gphone64_arm64; Android 14; SDK 34; LOW)`)).toBe(true);
    expect(lowPerformance(`${base} (Google Pixel 8; Android 14; SDK 34; HIGH)`)).toBe(false);
    expect(lowPerformance("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)")).toBe(false);
  });
});

// Стрелка раскрывающегося списка нарисована картинкой, цвет роли в неё не подставить: у каждой темы своя.
describe("стрелка раскрывающегося списка", () => {
  for (const [name, table, theme] of [["светлая тема", declarations(tokensCss), light], ["тёмная тема", declarations(darkCss), dark]] as const) {
    it(`видна на поле: не ниже 3:1, ${name}`, () => {
      const colour = table["--ot-select-arrow"]?.match(/fill='%23([0-9a-fA-F]{6})'/)?.[1];
      expect(colour, "цвет стрелки").toBeDefined();
      for (const field of ["--ot-field-01", "--ot-field-02", "--ot-field-hover"]) {
        expect(ratio(`#${colour}`, theme[field]), field).toBeGreaterThanOrEqual(3);
      }
    });
  }
});
