import type { PeriodStats } from "../../api/types";

// Синтетика: репозиторий публичный, люди и деньги выдуманные. Неделя с 6 по 12 декабря 2026, ряды по дням.
const days = ["06", "07", "08", "09", "10", "11", "12"].map((day) => `2026-12-${day}T00:00`);

export const statsFixture: PeriodStats = {
  period: {
    since: "2026-12-06", until: "2026-12-12", days: 7, unit: "day",
    previous: { since: "2026-11-29", until: "2026-12-05" }, today: "2026-12-12", timezone: "Europe/Moscow",
  },
  buckets: days,
  signals: {
    total: { arrived: 700, feed: 640, radar: 50, material: 10, technology: 60, business: 80, digest_technology: 2,
      digest_business: 5 },
    previous: { arrived: 650, feed: 600, radar: 40, material: 10, technology: 50, business: 70, digest_technology: 0,
      digest_business: 3 },
    series: {
      arrived: [100, 90, 110, 100, 100, 100, 100], feed: [90, 85, 100, 90, 95, 90, 90], radar: [8, 5, 7, 8, 5, 9, 8],
      material: [2, 0, 3, 2, 0, 1, 2], technology: [9, 8, 9, 8, 9, 8, 9], business: [10, 12, 11, 12, 11, 12, 12],
      digest_technology: [0, 0, 1, 0, 0, 1, 0], digest_business: [1, 0, 1, 1, 0, 1, 1],
    },
  },
  people: {
    rows: [
      { user_id: 1, person: "Анна (ann@example.test)", society: "Общество Север", feedback: 30, digest: 4, decisions: 1,
        materials: 2, total: 37 },
      { user_id: 2, person: "bob@example.test", society: null, feedback: 12, digest: 0, decisions: 0, materials: 1,
        total: 13 },
      { user_id: 3, person: "idle@example.test", society: null, feedback: 0, digest: 0, decisions: 0, materials: 0,
        total: 0 },
    ],
    totals: { feedback: 42, digest: 4, decisions: 1, materials: 3, total: 50 },
    worked: 2, admitted: 3, previous_total: 40, previous_worked: 1,
    series: {
      feedback: [5, 6, 7, 6, 6, 6, 6], digest: [1, 0, 1, 0, 1, 0, 1], decisions: [0, 0, 1, 0, 0, 0, 0],
      materials: [0, 1, 0, 1, 0, 1, 0], people: [1, 2, 1, 2, 2, 1, 2],
    },
  },
  verdicts: [
    { verdict: "strong_signal", label: "Сильный сигнал", group: "good", count: 5 },
    { verdict: "approved", label: "Полезный сигнал", group: "good", count: 7 },
    { verdict: "watch_later", label: "Наблюдать", group: "neutral", count: 10 },
    { verdict: "background_material", label: "Фоновый материал", group: "neutral", count: 3 },
    { verdict: "reject", label: "Низкая ценность / шум", group: "bad", count: 9 },
    { verdict: "wrong_domain", label: "Не релевантно", group: "bad", count: 2 },
    { verdict: "wrong_block", label: "Не тот блок", group: "fix", count: 1 },
    { verdict: "merge_duplicate", label: "Дубль", group: "fix", count: 0 },
    { verdict: "overrated", label: "Оценка завышена", group: "fix", count: 0 },
    { verdict: "none", label: "Без оценки", group: "none", count: 5 },
  ],
  costs: {
    rate: { usd_rub: 80, date: "2026-12-12", source: "ЦБ РФ" },
    ai_usd: 20, ai_rub: 1600, apify_usd: 0.25, apify_rub: 20, apify_runs: 3, servers_rub: 0, total_rub: 1620,
    previous_total_rub: 1800, budget_rub: 2258,
    areas: [
      { area: "otbor", label: "«Отбор»", calls: 400, cost_usd: 12, cost_rub: 960 },
      { area: "feed", label: "Лента: суть, перевод, перепечатки", calls: 300, cost_usd: 8, cost_rub: 640 },
    ],
    series: { ai_rub: [200, 220, 240, 230, 240, 230, 240], apify_rub: [0, 0, 20, 0, 0, 0, 0], servers_rub: [0, 0, 0, 0, 0, 0, 0] },
  },
  feed: {
    collected: 640, relevant: 140, rejected: 500, summarized: 130, scored: 120, strong: 20, top: 8, digest_selected: 5,
    en: 200, full_text: 600, hidden: 10, reprints: 15, sources_active: 90, sources_relevant: 40, sources_strong: 10,
    speed_p50_hours: 6, speed_p90_hours: 30, digest_exports: 2, sources_enabled: 130,
    score_thresholds: { strong: 61, top: 74 }, targets: { sources: 120, articles_month: 5000 },
  },
  sources: [{ source_id: 1, source: "Источник А", collected: 50, relevant: 20, strong: 5 }],
  themes: [{ theme: "Бурение", technology: 10, business: 20 }, { theme: "Без темы", technology: 1, business: 0 }],
  interest: {
    launch_date: "2026-12-10",
    kinds: [{ kind: "open_card", label: "Открыл карточку", count: 30, people: 2 }],
    places: { site: 20, cabinet: 10, bot: 0 },
    series: { site: [0, 0, 0, 0, 5, 7, 8], cabinet: [0, 0, 0, 0, 2, 3, 5], bot: [0, 0, 0, 0, 0, 0, 0] },
  },
  societies: [{ society: "Общество Север", people: 1, actions: 37 }, { society: "Без общества", people: 1, actions: 13 }],
  labels: {
    origins: { feed: "Лента", radar: "Поиск радара", material: "Материалы коллег" },
    showcases: { technology: "Технологический радар", business: "Бизнес-лента" },
    actions: { feedback: "Отметки обратной связи", digest: "«В дайджест»", decisions: "Решения по предложениям",
      materials: "Материалы" },
    places: { site: "Сайт", cabinet: "Кабинет", bot: "Бот" },
    verdict_groups: { good: "Хорошие", neutral: "Нейтральные", bad: "Плохие", fix: "Поправки", none: "Без оценки",
      other: "Прежние оценки" },
  },
};
