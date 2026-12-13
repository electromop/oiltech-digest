import { useEffect, useState } from "react";

// Цвета графиков из ролей tokens.css (--viz-*, --ot-*): светлая и тёмная тема берут свои значения сами.
export type ChartTheme = {
  font: string;
  ink: string;
  ink2: string;
  muted: string;
  grid: string;
  axis: string;
  surface: string;
  layer: string;
  selected: string;
  inverse: string;
  onColor: string;
  s1: string;
  s2: string;
  s3: string;
  s4: string;
  context: string;
  technology: string;
  business: string;
  good: string;
  bad: string;
  seq: string[];
  reduced: boolean;
};

function token(styles: CSSStyleDeclaration, name: string, fallback: string): string {
  return styles.getPropertyValue(name).trim() || fallback;
}

export function readChartTheme(): ChartTheme {
  const light = lightChartTheme();
  const styles = getComputedStyle(document.documentElement);
  const read = (name: string, fallback: string) => token(styles, name, fallback);
  return {
    font: light.font,
    ink: read("--viz-ink", light.ink),
    ink2: read("--viz-ink-2", light.ink2),
    muted: read("--viz-muted", light.muted),
    grid: read("--viz-grid", light.grid),
    axis: read("--viz-axis", light.axis),
    surface: read("--viz-surface", light.surface),
    layer: read("--ot-layer-02", light.layer),
    selected: read("--ot-layer-selected", light.selected),
    inverse: read("--ot-border-inverse", light.inverse),
    onColor: read("--ot-text-on-color", light.onColor),
    s1: read("--viz-s1", light.s1),
    s2: read("--viz-s2", light.s2),
    s3: read("--viz-s3", light.s3),
    s4: read("--viz-s4", light.s4),
    context: read("--viz-context", light.context),
    technology: read("--ot-kind-technology-fg", light.technology),
    business: read("--ot-kind-business-fg", light.business),
    good: read("--viz-good", light.good),
    bad: read("--viz-bad", light.bad),
    seq: [read("--viz-seq-0", light.seq[0]), read("--viz-seq-1", light.seq[1]), read("--viz-seq-2", light.seq[2]),
      read("--viz-seq-3", light.seq[3])],
    reduced: typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches,
  };
}

// Светлая тема: для выгрузки в PDF (лист всегда светлый, даже если экран в тёмной теме) и запасные значения, когда
// токен не прочитался. Значения светлых ролей tokens.css, шрифт экрана; без движения.
export function lightChartTheme(): ChartTheme {
  const font = token(getComputedStyle(document.documentElement), "--ot-font-sans", "Helvetica Neue, Arial, sans-serif");
  return {
    font, ink: "#1a2532", ink2: "#46515f", muted: "#5c6776", grid: "#d9e3f3", axis: "#b5bfcb", surface: "#ffffff",
    layer: "#f3f6fa", selected: "#dee5ef", inverse: "#042746", onColor: "#ffffff", s1: "#1f5fcc", s2: "#0f9a90",
    s3: "#e8530e", s4: "#a3367e", context: "#b5bfcb", technology: "#003da6", business: "#9a2e00", good: "#21763c",
    bad: "#a51c34", seq: ["#e6eefa", "#9bb8eb", "#1f5fcc", "#002166"], reduced: true,
  };
}

// Тема графиков, которая пересчитывается при смене темы платформы (атрибут data-theme на <html>).
export function useChartTheme(): ChartTheme {
  const [theme, setTheme] = useState(readChartTheme);
  useEffect(() => {
    if (typeof MutationObserver === "undefined") return undefined;
    const observer = new MutationObserver(() => setTheme(readChartTheme()));
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme", "class"] });
    return () => observer.disconnect();
  }, []);
  return theme;
}

// Общее у всех графиков: шрифт бренда, движение только без «уменьшить движение», подсказка в стиле карточек.
export function base(theme: ChartTheme) {
  return {
    textStyle: { fontFamily: theme.font, color: theme.ink2 },
    animation: !theme.reduced,
    animationDuration: 600,
    animationEasing: "cubicOut" as const,
    animationDurationUpdate: 400,
  };
}

export function tooltip(theme: ChartTheme) {
  return {
    confine: true,
    backgroundColor: theme.surface,
    borderColor: theme.grid,
    borderWidth: 1,
    padding: [8, 12],
    textStyle: { color: theme.ink, fontSize: 13, fontFamily: theme.font },
    extraCssText: "box-shadow:0 6px 18px rgba(0,0,0,.14);border-radius:4px;max-width:320px;white-space:normal;",
  };
}

export function escapeHtml(text: string): string {
  return text.replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[char] ?? char);
}

// Подсказка: заголовок и строки «подпись: значение»; весь текст экранируется (имена компаний и источников из данных).
export function tipHtml(title: string, rows: [string, string][], note?: string): string {
  const body = rows.map(([label, value]) => `<div style="display:flex;justify-content:space-between;gap:16px">`
    + `<span>${escapeHtml(label)}</span><b>${escapeHtml(value)}</b></div>`).join("");
  return `<div style="font-weight:700;margin-bottom:4px">${escapeHtml(title)}</div>${body}`
    + (note ? `<div style="margin-top:4px;opacity:.8">${escapeHtml(note)}</div>` : "");
}
