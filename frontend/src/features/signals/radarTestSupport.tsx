import { fireEvent, render, screen, within } from "@testing-library/react";
import { vi } from "vitest";
import {
  createSignalFeedback,
  getSignalSearchHealth,
  getSignalSummary,
  listSignals,
  updateSignal,
  type SignalQuery,
  type SignalSearchHealth,
  type SignalSummary,
} from "../../api/signals";
import type { Signal } from "../../api/types";
import { SignalRadarPage } from "./SignalRadarPage";
import { inGroup, summaryThemes } from "./showcaseTestServer";

// Экран технологического радара в тестах: заготовки карточек, сервер в миниатюре и помощники. Тесты: SignalRadar*.test.tsx;
// подмену модуля API (vi.mock) каждый файл тестов объявляет сам.

export { GROUP_PAGE_SIZE as RADAR_PAGE_SIZE } from "./useShowcaseData";

export const baseSignal: Signal = {
  id: 107,
  signal_key: "k107",
  title: "MethaneSAT lost contact",
  title_ru: "Потеря связи со спутником MethaneSAT",
  theme: "Экология",
  summary: "Спутник мониторинга метана перестал выходить на связь.",
  thesis: null,
  transferability: "Спутниковый мониторинг утечек",
  maturity: "watch",
  confidence: 0.7,
  score: 72,
  why_now: "Сбой единственного открытого спутника",
  why_not_noise: null,
  companies_json: ["EDF / MethaneSAT"],
  industries_json: [],
  evidence_count: 2,
  first_seen_at: null,
  last_seen_at: null,
  created_at: null,
  updated_at: null,
  evidence: [],
};

export const DEFAULT_CARDS: Signal[] = [
  { ...baseSignal, interest_score: 91.4, why_interesting: "Единственный открытый источник данных по метану" },
  { ...baseSignal, id: 3, signal_key: "k3", title_ru: "Карточка без ревью пачки" },
];

// Сервер радара в миниатюре: выборка, страница и числа над списком считаются «на сервере»
// по всем карточкам, а не по тем, что экран уже загрузил.
export function matches(card: Signal, query: SignalQuery) {
  const q = (query.q || "").toLowerCase();
  const arrival = (card.first_seen_at || "").slice(0, 10);
  return (
    inGroup(card, query.theme)
    && (!query.maturity || card.maturity === query.maturity)
    && (!q || `${card.title_ru || ""} ${card.title}`.toLowerCase().includes(q))
    && (query.minScore == null || card.score >= query.minScore)
    && (query.maxScore == null || card.score <= query.maxScore)
    && (!query.since || arrival >= query.since)
    && (!query.until || arrival <= query.until)
  );
}

export function ordered(cards: Signal[], sort: SignalQuery["sort"]) {
  const seen = (card: Signal) => card.first_seen_at || "";
  if (sort === "date_desc") return [...cards].sort((a, b) => seen(b).localeCompare(seen(a)));
  if (sort === "score_asc") return [...cards].sort((a, b) => a.score - b.score);
  return [...cards].sort((a, b) => b.score - a.score);
}

type Tiles = Omit<SignalSummary, "matching" | "themes">;

export function serve(cards: Signal[], tiles: Partial<Tiles> = {}) {
  // Своя копия: «В дайджест» и отзывы меняют её, а не общие заготовки карточек; ответы:
  // снимки на момент ответа, как у настоящего сервера.
  const state = cards.map((card) => ({ ...card }));
  vi.mocked(listSignals).mockImplementation(async (query: SignalQuery = {}) => {
    const offset = query.offset ?? 0;
    return ordered(state.filter((card) => matches(card, query)), query.sort)
      .slice(offset, offset + (query.limit ?? 100))
      .map((card) => ({ ...card }));
  });
  vi.mocked(getSignalSummary).mockImplementation(async (query: SignalQuery = {}) => {
    return {
      total: state.length,
      new_7d: 0,
      in_digest: state.filter((card) => card.selected_for_digest).length,
      with_feedback: state.filter((card) => Number(card.feedback_count || 0) > 0).length,
      merged: state.reduce((sum, card) => sum + Number(card.merged_count || 0), 0),
      ...tiles,
      matching: state.filter((card) => matches(card, query)).length,
      themes: summaryThemes(state.filter((card) => matches(card, { ...query, theme: undefined }))),
    };
  });
  vi.mocked(updateSignal).mockImplementation(async (signalId, patch) => {
    const card = state.find((item) => item.id === signalId);
    if (card && patch.selected_for_digest != null) card.selected_for_digest = patch.selected_for_digest;
    return { ok: true };
  });
  vi.mocked(createSignalFeedback).mockImplementation(async (payload) => {
    const card = state.find((item) => item.id === payload.signal_id);
    // Блок ОС: запись с оценкой, причиной или комментарием; только она идёт в счётчик (решение владельца 03.11).
    const block = payload.verdict || payload.reason || payload.comment
      ? { id: 1, author: "radar@example.test", verdict: payload.verdict ?? null, reason: payload.reason ?? null,
          comment: payload.comment || null, created_at: "2026-11-03T10:00:00Z" }
      : null;
    if (card && block) {
      card.feedback_count = Number(card.feedback_count || 0) + 1;
      card.feedback_blocks = [...(card.feedback_blocks || []), block];
    }
    return { ok: true, event_id: 1, applied: true, block };
  });
}

// Ответ, который придёт, когда тест скажет: выборка «в пути».
export function deferred<T>() {
  let resolve: (value: T) => void = () => undefined;
  const promise = new Promise<T>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

export function tileValue(label: string) {
  return screen.getByText(label).closest(".statCardReact")?.querySelector(".statValueReact")?.textContent;
}

// Раскрыть «Подробнее» раскрытой карточки: флаги, балл по критериям и ход решения свёрнуты там.
export function openMore(root: HTMLElement) {
  for (const button of within(root).getAllByRole("button", { name: /^Подробнее/ })) {
    if (button.getAttribute("aria-expanded") !== "true") fireEvent.click(button);
  }
}

// Значение атрибута раскрытой карточки: таблица «подпись: значение» (пересмотр 23.10).
export function attribute(root: HTMLElement, label: string) {
  const cell = within(root.querySelector(".signalAttributes") as HTMLElement).getByText(label).closest(".signalAttribute");
  return cell?.querySelector("dd")?.textContent;
}

// Выборка, которую отправил экран: фильтры из запроса сводки (группы запрашивают список каждая со своей темой),
// порядок, страница и число публикаций из последнего запроса списка.
// Запрос карточек раскрытой группы: её тема, порядок, страница.
export function lastGroupQuery(): SignalQuery {
  return vi.mocked(listSignals).mock.lastCall?.[0] ?? {};
}

export function lastListQuery(): SignalQuery {
  const list = vi.mocked(listSignals).mock.lastCall?.[0] ?? {};
  const summary = vi.mocked(getSignalSummary).mock.lastCall?.[0] ?? {};
  return { ...summary, sort: list.sort, limit: list.limit, offset: list.offset, evidenceLimit: list.evidenceLimit };
}

// Прогон 27.09 в 07:15 МСК (04:15 UTC): поиск GPT не ответил во всех темах. Причина: первая ошибка поиска, как её
// записал сервер.
export const FIRST_ERROR = "AIClientError: OpenAI API error 429: Rate limit reached";
export const failedEverywhere: SignalSearchHealth = {
  run_id: 31,
  job_id: 5120,
  run_at: "2026-09-27T04:15:02+00:00",
  status: "failed",
  signals: 0,
  topics: 13,
  failed: 13,
  first_error: FIRST_ERROR,
};

export function renderRadar(isAdmin: boolean) {
  render(<SignalRadarPage onUnauthorized={() => undefined} showToast={() => undefined} isAdmin={isAdmin} />);
}

export const drilling = {
  ...baseSignal,
  id: 21,
  signal_key: "k21",
  theme: "Бурение",
  title_ru: "Роботизированная буровая установка",
  score: 80,
  first_seen_at: "2026-09-25T09:00:00Z",
  evidence: [
    { id: 1, signal_id: 21, article_id: null, source_url: "https://worldoil.com/a", title: "Robotic rig",
      title_ru: null, publisher: "worldoil.com", published_at: null } as never,
  ],
};
export const ecology = { ...baseSignal, id: 22, signal_key: "k22", theme: "Экология", title_ru: "Спутник MethaneSAT", score: 60 };

// Перед каждым тестом: подставной API чистый, на экране две карточки по умолчанию.
export function resetRadarApi() {
  vi.mocked(getSignalSearchHealth).mockReset();
  vi.mocked(listSignals).mockReset();
  vi.mocked(getSignalSummary).mockReset();
  vi.mocked(createSignalFeedback).mockReset();
  vi.mocked(updateSignal).mockReset();
  serve(DEFAULT_CARDS);
}
