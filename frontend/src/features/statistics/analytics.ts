// Чистые расчёты экрана «Статистика»: дельты, форматы, деления оси, склонения. Без React: правило проверяет тест.

export type Delta = { text: string; tone: "good" | "bad" | "flat" | "neutral"; arrow: "▲" | "▼" | "=" };

/** upIsGood: null: рост ни хорош, ни плох (объём сбора), только направление. */
export function delta(current: number | null, base: number | null, upIsGood: boolean | null): Delta | null {
  if (current == null || base == null) return null;
  if (base === 0) return current === 0 ? { text: "без изменений", tone: "flat", arrow: "=" } : null;
  const change = (current - base) / base;
  if (Math.abs(change) < 0.005) return { text: "без изменений", tone: "flat", arrow: "=" };
  const up = change > 0;
  const ratio = current / base;
  const text = ratio >= 2 ? `×${formatDecimal(ratio, 1)}` : `${up ? "+" : "−"}${Math.round(Math.abs(change) * 100)}%`;
  const tone = upIsGood === null ? "neutral" : up === upIsGood ? "good" : "bad";
  return { text, tone, arrow: up ? "▲" : "▼" };
}

const INT = new Intl.NumberFormat("ru-RU");
// Значения нет: за период не из чего считать.
const NO_VALUE = "нет";

export function formatInt(value: number | null | undefined): string {
  return value == null ? NO_VALUE : INT.format(Math.round(value));
}

export function formatDecimal(value: number, digits = 1): string {
  return new Intl.NumberFormat("ru-RU", { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(value);
}

export function share(part: number, total: number): number | null {
  return total ? part / total : null;
}

export function formatShare(value: number | null): string {
  if (value == null) return NO_VALUE;
  const pct = value * 100;
  return `${pct > 0 && pct < 1 ? "<1" : Math.round(pct)}%`;
}

export function formatHours(hours: number | null): string {
  if (hours == null) return NO_VALUE;
  if (hours < 1) return `${Math.max(1, Math.round(hours * 60))} мин`;
  if (hours < 48) return `${formatDecimal(hours, hours < 10 ? 1 : 0)} ч`;
  return `${formatDecimal(hours / 24, 1)} дн`;
}

export function formatRub(value: number | null): string {
  return value == null ? NO_VALUE : `${INT.format(Math.round(value))} ₽`;
}

/** Склонение по числу: 1 действие, 2 действия, 5 действий. */
export function plural(count: number, one: string, few: string, many: string): string {
  const n = Math.abs(count) % 100;
  const last = n % 10;
  const word = n > 10 && n < 20 ? many : last === 1 ? one : last >= 2 && last <= 4 ? few : many;
  return `${formatInt(count)} ${word}`;
}

/** «Красивые» деления оси: 0 / 1 000 / 2 000, а не 0 / 1 137 / 2 274. */
// integer: ось счёта (люди, действия): шаг не меньше 1 и без 2,5, иначе подписи «2, 2, 1, 1, 0».
export function niceTicks(max: number, count = 4, integer = false): number[] {
  if (max <= 0) return [0];
  const rough = max / count;
  const power = 10 ** Math.floor(Math.log10(rough));
  const factors = integer && power <= 1 ? [1, 2, 5, 10] : [1, 2, 2.5, 5, 10];
  const found = factors.map((k) => k * power).find((candidate) => candidate >= rough) ?? rough;
  const step = integer ? Math.max(1, found) : found;
  const ticks = [];
  for (let value = 0; value <= max + step * 0.001; value += step) ticks.push(Math.round(value * 1000) / 1000);
  if (ticks[ticks.length - 1] < max) ticks.push(ticks[ticks.length - 1] + step);
  return ticks;
}

/** Через сколько подписывать интервалы оси, чтобы подписи не налезали: шаг от последнего интервала назад. */
export function labelStep(count: number, plotWidth: number, minGap = 56): number {
  const fits = Math.max(1, Math.floor(plotWidth / minGap));
  return Math.max(1, Math.ceil(count / fits));
}
