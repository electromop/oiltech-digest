import type { DrillElement, DrillItem, ScoreStep, Stage, StatsShowcase, VerdictGroup } from "../../../api/statsAnalysis";

// Что открыто в боковой панели: элемент графика и подпись над списком.
export type Drill = { element: DrillElement; title: string; note?: string };

export const STAGE_LABELS: Record<Stage, string> = {
  arrived: "Пришло", selected: "Отобрано", rated: "Оценено", digest: "В дайджесте",
};
export const STEP_LABELS: Record<ScoreStep, string> = {
  strong: "Сильный сигнал", useful: "Полезный сигнал", watch: "Наблюдать", weak: "Слабый", none: "Без балла",
};
export const SHOWCASE_SHORT: Record<StatsShowcase, string> = { technology: "Техрадар", business: "Бизнес-лента" };
export const GROUP_LABELS: Record<VerdictGroup, string> = {
  good: "Хорошие", neutral: "Нейтральные", bad: "Плохие", fix: "Поправки", none: "Без оценки", other: "Прежние оценки",
};
export const STATUS_LABELS: Record<DrillItem["status"], string> = {
  shown: "в витрине", rejected: "не взято «Отбором»", outside: "вне витрин",
};

// Карточка в витрине: поиск по номеру со знаком «#» (только номер, не текст), витрина сама ищет во всех месяцах.
export function showcaseLink(item: DrillItem): string | null {
  if (item.status !== "shown" || !item.showcase) return null;
  const screen = item.showcase === "technology" ? "signal-radar" : "business-feed";
  return `?screen=${screen}&q=${encodeURIComponent(`#${item.id}`)}`;
}

export function shortDate(iso: string | null): string {
  if (!iso) return "";
  const [year, month, day] = iso.split("-");
  return `${day}.${month}.${year}`;
}
