import { apiFetch } from "./client";

// Вкладки «Сигналы», «Карта мира», «Взаимодействия» экрана «Статистика» и список сигналов за элементом графика.

export type StatsShowcase = "technology" | "business";
export type StatsFilters = { showcase: StatsShowcase | null; country: string | null; theme: string | null };
export type ScoreStep = "strong" | "useful" | "watch" | "weak" | "none";
export type VerdictGroup = "good" | "neutral" | "bad" | "fix" | "none" | "other";
export type Stage = "arrived" | "selected" | "rated" | "digest";

export type AnalysisSource = {
  source_id: number | null;
  origin: string;
  label: string;
  method: string | null;
  brought: number;
  accepted: number;
  shown: number;
  digest: number;
};

export type StatsAnalysis = {
  filters: StatsFilters & { active: boolean };
  options: { themes: string[]; countries: string[] };
  unit: "hour" | "day" | "week" | "month";
  buckets: string[];
  conveyor: {
    arrived: number;
    selected: number;
    rated: number;
    digest: number;
    technology: number;
    business: number;
    no_country: number;
  };
  sources: AnalysisSource[];
  themes: { names: string[]; totals: number[]; cells: [number, number, number][] };
  tech: { classes: string[]; maturities: string[]; cells: [number, number, number][] };
  agreement: { cells: [VerdictGroup, ScoreStep, number][] };
  countries: { country: string; count: number; technology: number }[];
  network: {
    companies: [string, number, number][];
    pairs: [number, number, number, boolean][];
    total_companies: number;
    total_pairs: number;
  };
  labels: {
    steps: Record<ScoreStep, string>;
    verdict_groups: Record<VerdictGroup, string>;
    methods: Record<string, string>;
    showcases: Record<StatsShowcase, string>;
  };
};

// Элемент графика: ровно один вид, имена полей как у параметров адреса.
export type DrillElement =
  | { stage: Stage }
  | { source: number }
  | { origin: "radar" | "material" }
  | { cell_theme: string; bucket: string }
  | { tech_class: string; maturity: string }
  | { verdict_group: VerdictGroup; step: ScoreStep }
  | { in_country: string }
  | { company: string; partner?: string };

export type DrillItem = {
  id: number;
  title: string;
  showcase: StatsShowcase | null;
  status: "shown" | "rejected" | "outside";
  step: ScoreStep;
  score: number | null;
  theme: string;
  event_type: string | null;
  countries: string[];
  first_seen: string;
  digest: boolean;
  rated: boolean;
  summary: string;
  why: string;
  participants: { name: string; country: string | null; quote: string }[];
  publications: { title: string; publisher: string | null; date: string | null; url: string | null }[];
  marks: { group: VerdictGroup; label: string; comment: string; date: string }[];
};

export type DrillPage = { total: number; offset: number; page: number; items: DrillItem[] };
export type DrillSort = "new" | "score";

function query(since: string, until: string, filters: StatsFilters, extra: Record<string, string | number | undefined>) {
  const params = new URLSearchParams({ since, until });
  for (const [key, value] of Object.entries({ ...filters, ...extra })) {
    if (value !== null && value !== undefined && value !== "") params.set(key, String(value));
  }
  return params.toString();
}

export function getStatsAnalysis(since: string, until: string, filters: StatsFilters) {
  return apiFetch<StatsAnalysis>(`/api/stats/analysis?${query(since, until, filters, {})}`);
}

export function getDrillSignals(since: string, until: string, filters: StatsFilters, element: DrillElement,
  options: { q?: string; sort?: DrillSort; offset?: number } = {}) {
  const extra: Record<string, string | number | undefined> = { ...element, q: options.q, sort: options.sort,
    offset: options.offset || undefined };
  return apiFetch<DrillPage>(`/api/stats/analysis/signals?${query(since, until, filters, extra)}`);
}
