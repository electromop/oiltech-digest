// Периоды экрана «Статистика»: пресеты, подписи дат и интервалов ряда. Без React: правило проверяет тест.
// Сутки платформы московские: «сегодня» берётся по Москве, а не по поясу браузера.
import type { StatsUnit } from "../../api/types";

export type Preset = "today" | "week" | "month" | "custom";

export const PRESETS: { id: Exclude<Preset, "custom">; label: string; days: number }[] = [
  { id: "today", label: "Сегодня", days: 1 },
  { id: "week", label: "Неделя", days: 7 },
  { id: "month", label: "Месяц", days: 30 },
];

export type Range = { since: string; until: string };

const MONTHS_GENITIVE = [
  "января", "февраля", "марта", "апреля", "мая", "июня",
  "июля", "августа", "сентября", "октября", "ноября", "декабря",
];
const MONTHS_FULL = [
  "Январь", "Февраль", "Март", "Апрель", "Май", "Июнь",
  "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь",
];
const MONTHS_SHORT = ["янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"];
const MONTHS_SHORT_NOMINATIVE = ["янв", "фев", "мар", "апр", "май", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"];

export function moscowToday(now = new Date()): string {
  // en-CA пишет дату как ГГГГ-ММ-ДД.
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Europe/Moscow", year: "numeric", month: "2-digit", day: "2-digit",
  }).format(now);
}

function parts(day: string): [number, number, number] {
  const [year, month, date] = day.slice(0, 10).split("-").map(Number);
  return [year, month, date];
}

export function addDays(day: string, days: number): string {
  const [year, month, date] = parts(day);
  return new Date(Date.UTC(year, month - 1, date + days)).toISOString().slice(0, 10);
}

export function daysBetween(since: string, until: string): number {
  const [y1, m1, d1] = parts(since);
  const [y2, m2, d2] = parts(until);
  return Math.round((Date.UTC(y2, m2 - 1, d2) - Date.UTC(y1, m1 - 1, d1)) / 86_400_000) + 1;
}

export function presetRange(preset: Exclude<Preset, "custom">, today: string): Range {
  const days = PRESETS.find((item) => item.id === preset)?.days ?? 7;
  return { since: addDays(today, -(days - 1)), until: today };
}

/** «12 декабря 2026»; без года, если год не нужен. */
export function dayLabel(day: string, withYear = true): string {
  const [year, month, date] = parts(day);
  return `${date} ${MONTHS_GENITIVE[month - 1]}${withYear ? ` ${year}` : ""}`;
}

/** «12 декабря 2026», «с 6 по 12 декабря 2026», «с 29 ноября по 5 декабря 2026», «с 15 декабря 2025 по 12 января 2026». */
export function rangeLabel(since: string, until: string): string {
  if (since === until) return dayLabel(since);
  const [y1, , d1] = parts(since);
  const [y2] = parts(until);
  if (y1 !== y2) return `с ${dayLabel(since)} по ${dayLabel(until)}`;
  const sameMonth = since.slice(0, 7) === until.slice(0, 7);
  return `с ${sameMonth ? d1 : dayLabel(since, false)} по ${dayLabel(until)}`;
}

/** Подпись интервала на оси: коротко, чтобы подписи не налезали друг на друга. */
export function bucketLabel(key: string, unit: StatsUnit): string {
  const [year, month, date] = parts(key);
  if (unit === "hour") return `${Number(key.slice(11, 13))}:00`;
  if (unit === "month") return month === 1 ? `${MONTHS_SHORT_NOMINATIVE[0]} ${year}` : MONTHS_SHORT_NOMINATIVE[month - 1];
  return `${date} ${MONTHS_SHORT[month - 1]}`;
}

/** Подпись интервала в подсказке: полностью. */
export function bucketTitle(key: string, unit: StatsUnit): string {
  const [year, month] = parts(key);
  if (unit === "hour") {
    const hour = Number(key.slice(11, 13));
    return `${dayLabel(key, false)}, ${hour}:00-${hour + 1}:00`;
  }
  if (unit === "week") return `Неделя с ${dayLabel(key)}`;
  if (unit === "month") return `${MONTHS_FULL[month - 1]} ${year}`;
  return dayLabel(key);
}

/** Сколько дней в интервале ряда: для бюджета на столбец. */
export function bucketDays(unit: StatsUnit): number | null {
  return unit === "day" ? 1 : unit === "week" ? 7 : unit === "month" ? 30 : null;
}
