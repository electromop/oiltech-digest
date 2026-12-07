import { NO_THEME } from "./signalCardFormat";
import type { Signal } from "../../api/types";

// Подставной сервер витрин в тестах экрана: группа темы и сводка тем, как их считает сервер. Тема из 13 тематик или
// «Без темы» (ранние карточки со свободной темой, пустая тема); число карточек и средний балл, «Без темы» последней.

export function groupOf(card: Signal): string {
  return card.theme && card.theme_is_topic !== false ? card.theme : NO_THEME;
}

export function inGroup(card: Signal, theme: string | undefined): boolean {
  return !theme || groupOf(card) === theme;
}

export function summaryThemes(cards: Signal[]): Array<{ theme: string; count: number; avg_score: number | null }> {
  const byTheme = new Map<string, Signal[]>();
  for (const card of cards) byTheme.set(groupOf(card), [...(byTheme.get(groupOf(card)) ?? []), card]);
  return [...byTheme.entries()]
    .sort(([a], [b]) => Number(a === NO_THEME) - Number(b === NO_THEME) || a.localeCompare(b))
    .map(([theme, items]) => {
      const scored = items.filter((card) => !card.unscored && !card.scores_pending);
      const avg = scored.length ? Math.round(scored.reduce((sum, card) => sum + Number(card.score || 0), 0) / scored.length) : null;
      return { theme, count: items.length, avg_score: avg };
    });
}
