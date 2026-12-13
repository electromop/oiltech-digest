import type { DrillPage, StatsAnalysis } from "../../../api/statsAnalysis";

// Сигналы витрин за период для тестов экрана: числа выдуманные.
export const analysisFixture: StatsAnalysis = {
  filters: { showcase: null, country: null, theme: null, active: false },
  options: { themes: ["Бурение", "Добыча", "Без темы"], countries: ["Бразилия", "Россия"] },
  unit: "day",
  buckets: ["2026-12-12T00:00", "2026-12-13T00:00"],
  conveyor: { arrived: 700, selected: 140, rated: 60, digest: 7, technology: 80, business: 60, no_country: 5 },
  sources: [{ source_id: 5, origin: "feed", label: "Alpha Media", method: "rss", brought: 50, accepted: 20, shown: 18, digest: 1 }],
  themes: { names: ["Бурение", "Добыча"], totals: [90, 50], cells: [[0, 0, 40], [0, 1, 50], [1, 1, 50]] },
  tech: { classes: ["робототехника"], maturities: ["пилот/ОПИ"], cells: [[0, 0, 3]] },
  agreement: { cells: [["good", "strong", 4]] },
  countries: [{ country: "Россия", count: 30, technology: 20 }, { country: "Бразилия", count: 10, technology: 2 }],
  network: { companies: [["Alpha", 5, 3], ["Beta", 3, 1], ["Gamma", 2, 0]], pairs: [[0, 1, 2, true], [0, 2, 1, false]],
    total_companies: 3, total_pairs: 2 },
  labels: {
    steps: { strong: "Сильный сигнал", useful: "Полезный сигнал", watch: "Наблюдать", weak: "Слабый", none: "Без балла" },
    verdict_groups: { good: "Хорошие", neutral: "Нейтральные", bad: "Плохие", fix: "Поправки", none: "Без оценки", other: "Прежние оценки" },
    methods: { rss: "RSS" },
    showcases: { technology: "Технологический радар", business: "Бизнес-лента" },
  },
};

export const drillFixture: DrillPage = {
  total: 1, offset: 0, page: 30,
  items: [{
    id: 501, title: "Alpha и Beta подписали контракт", showcase: "technology", status: "shown", step: "strong", score: 82,
    theme: "Бурение", event_type: "контракт", countries: ["Россия"], first_seen: "2026-12-12", digest: true, rated: true,
    summary: "Суть сигнала", why: "Почему важно", participants: [{ name: "Alpha", country: "Россия", quote: "Alpha подписала" }],
    publications: [{ title: "Новость", publisher: "Издание", date: "2026-12-11", url: "https://e.example/1" }],
    marks: [{ group: "good", label: "Сильный сигнал", comment: "ок", date: "2026-12-12" }],
  }],
};
