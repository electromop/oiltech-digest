import type { IndustryEvent, SignalStep } from "../../api/industryEvents";

// Общие слова и выборки раздела «Конференции».

export type Scope = "ru" | "world";
export const PLACES: Record<Scope, string> = { ru: "Россия", world: "Мир" };
const UNSET = "не определено";
export const NO_ORGANIZER = "не определён";
export const HOME = "Россия";

// Ступени балла в порядке показа: сначала сильные.
export const STEPS: [SignalStep, string][] = [["strong", "Сильные"], ["useful", "Полезные"], ["watch", "Наблюдать"], ["weak", "Слабые"],
  ["none", "Без балла"]];

export function plural(n: number, one: string, few: string, many: string): string {
  const tail = Math.abs(n) % 100;
  const last = tail % 10;
  if (tail > 10 && tail < 20) return many;
  return last === 1 ? one : last >= 2 && last <= 4 ? few : many;
}

export const count = (n: number, one: string, few: string, many: string) => `${n} ${plural(n, one, few, many)}`;
export const countEvents = (n: number) => count(n, "мероприятие", "мероприятия", "мероприятий");
export const countSignals = (n: number) => count(n, "сигнал", "сигнала", "сигналов");

export const isHome = (e: IndustryEvent) => e.country === HOME;
export const inScope = (e: IndustryEvent, scope: Scope) => isHome(e) === (scope === "ru");
// Город без уточнения после запятой; города нет: пусто.
export const townOf = (e: IndustryEvent) => e.city?.split(",")[0] ?? "";
// Город, без него страна.
export const cityOf = (e: IndustryEvent) => townOf(e) || (e.country ?? "");
export const place = (e: IndustryEvent) => [e.city, e.country].filter(Boolean).join(", ") || UNSET;
export const address = (e: IndustryEvent) => [place(e), e.venue].filter(Boolean).join(", ");
// «Хьюстон, Вудлендс и Денвер».
export const listed = (names: string[]) => (names.length > 1 ? `${names.slice(0, -1).join(", ")} и ${names[names.length - 1]}` : names[0] ?? "");
