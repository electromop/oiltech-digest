import { apiFetch } from "./client";

// Экран «Обратная связь»: что ждёт решения администратора, что отметки уже поменяли в карточках и история правил
// агентов. Решает только администратор, остальным сервер отвечает 403.

export type Showcase = "business" | "technology" | "other" | null;

// --- Ждут решения ----------------------------------------------------------------------------------------------------

export type RuleKind = "new" | "refine" | "merge" | "remove";
export type CheckVerdict = "better" | "worse" | "unseen";
export type DiscrepancyAnswer = "new" | "old" | "neither";

export type RuleText = { id: number; name: string | null; text: string };
export type AgentRule = {
  agent: string;
  step: string;
  step_label: string;
  category: "business" | "technology" | null;
  topic: string | null;
  // Короткое имя: у правил, предложенных до имён, его нет.
  name: string | null;
  text: string;
};

// Можно ли согласовать по итогу проверки: сразу, с причиной, после разметки карточек или нельзя.
export type Approval = {
  verdict: CheckVerdict | null;
  allowed: boolean;
  needs_reason: boolean;
  labels_needed: number;
};

export type CheckSample = {
  signal_id: number;
  label: string;
  expected: unknown;
  before: unknown;
  after: unknown;
  direction: "toward" | "away" | null;
};
export type Discrepancy = { key: string; signal_id: number; label: string; before: string; after: string };
// Решения агента за прошлую неделю, пересчитанные с новыми правилами.
export type CheckFlow = {
  total?: number;
  changed?: number;
  pct?: number;
  sample_pct?: number;
  errors?: number;
  no_count?: boolean;
  moves?: Array<{ before: string; after: string; count: number }>;
  discrepancies?: Discrepancy[];
  texts?: Array<{ signal_id: number; label: string; before: string; after: string }>;
};
export type Check = {
  id: number;
  status: "queued" | "done" | "postponed" | "failed";
  rows: number;
  verdict: CheckVerdict | null;
  p: number | null;
  // Вместе с разметкой карточек, если её закончили.
  toward_total: number;
  away_total: number;
  unchanged: number;
  no_count: boolean;
  samples: CheckSample[];
  flow: CheckFlow | null;
  answers: Record<string, DiscrepancyAnswer>;
};

// Отметка эксперта, на которой стоит правило: её карточка и процитированные слова.
export type Source = {
  mark: number;
  signal_id: number;
  title: string;
  at: string;
  verdict_label: string | null;
  quote: string | null;
  opening: string;
};

export type OutcomeId = "approve" | "dismiss" | "removed" | "keep" | "rollback" | "accept" | "reject" | "seen";
export type Outcome = { id: OutcomeId; at: string | null; by: string | null; reason: string | null };

type Common = { key: string; id: number; at: string; outcome: Outcome | null; can_decide: boolean; can_undo: boolean };

export type RuleDecision = Common & {
  kind: "rule";
  agent: string;
  rule: AgentRule;
  rule_kind: RuleKind;
  replaced: RuleText[];
  check_id: number | null;
  approval: Approval | null;
  marks: number;
  cards: number;
  basis: Source[];
  quotes: string[];
};

export type WatchShift = {
  key: string;
  label: string;
  before: number;
  after: number;
  before_count: number;
  after_count: number;
  unit: string;
};
export type StoppedRule = RuleText & { event_ids: number[]; quotes: string[] };
export type AlarmDecision = Common & {
  kind: "alarm";
  agent: string;
  agent_label: string;
  shifts: WatchShift[];
  windows: { before?: number; after?: number; days?: number | null };
  rollback: { stops: StoppedRule[]; returns: StoppedRule[] } | null;
};

export type EditChange = {
  field: string;
  label: string;
  previous?: string | null;
  shown?: string | null;
  text: string;
  // Поле после отметки участника уже менял администратор.
  admin_changed: boolean;
};
export type EditDecision = Common & {
  kind: "edit";
  author: string | null;
  signal_id: number;
  signal_title: string | null;
  showcase: Showcase;
  event_id: number | null;
  changes: EditChange[];
  refused: Refusal[];
  details: { reason?: string; comment?: string };
  result: string;
};

export type SampleDecision = Common & {
  kind: "sample";
  publications: Array<{ signal_id: number; title: string; url: string | null; theme: string; reason: string | null }>;
};

export type ReactionDecision = Common & {
  kind: "reaction";
  signal_id: number;
  signal_title: string | null;
  showcase: Showcase;
  reactions: Array<{ id: number; reaction: string; day: string }>;
  result: string;
};

export type Decision = RuleDecision | AlarmDecision | EditDecision | SampleDecision | ReactionDecision;

export type Waiting = {
  now: string;
  next_slice_at: string;
  // Сколько дней ждёт правка участника, потом устаревает.
  edit_days: number;
  // Ждущие правки сверх первых двухсот: придут, когда решат эти.
  edits_later: number;
  warnings: string[];
  counts: { waiting: number; applied: number; rules: number };
  checks: Record<string, Check>;
  decisions: Decision[];
};

const post = <T>(path: string, body?: unknown) =>
  apiFetch<T>(`/api/feedback-journal/${path}`, { method: "POST", ...(body === undefined ? {} : { body: JSON.stringify(body) }) });

export const getWaiting = () => apiFetch<Waiting>("/api/feedback-journal/waiting");

// Что стало с принятой правкой: не легло (refused) и ушло агенту (pending: fit текст, scores баллы).
export type EditAnswer = { status: string; pending?: string[]; refused?: Refusal[] };
// Правило агента или правка участника; reason: почему согласовать, когда проверка не дала ответа.
export const decideProposal = (id: number, decision: "approve" | "dismiss", reason?: string) =>
  post<EditAnswer>(`proposals/${id}/decision`,
    { decision, ...(reason ? { reason } : {}) });
export const takeBack = (id: number) => post<{ status: string }>(`proposals/${id}/undo`);
export const keepRules = (alarmId: number) => post<{ status: string }>(`alarms/${alarmId}/keep`);
export const rollbackRules = (alarmId: number) => post<{ status: string }>(`alarms/${alarmId}/rollback`, { confirm: true });
export const closeSample = (id: number) => post<{ status: string }>(`tasks/${id}/close`);
export const readReactions = (signalId: number, reactions: number[]) => post<{ ok: boolean }>(`reactions/${signalId}/seen`, { reactions });
// keepalive: ответы дойдут, даже если вкладку закрыли сразу после последнего.
export const labelCards = (checkId: number, answers: Map<string, DiscrepancyAnswer>) =>
  apiFetch<{ check_id: number }>(`/api/feedback-journal/checks/${checkId}/labels`, { method: "POST", keepalive: true,
    body: JSON.stringify({ labels: [...answers].map(([key, answer]) => ({ key, answer })) }) });

// --- Уже применено ---------------------------------------------------------------------------------------------------

export type Refusal = { field: string; label: string; reason: string };
export type CardChange = {
  change: number;
  group: "text" | "field" | "removed";
  label: string;
  before: string | null;
  after: string | null;
  note: string | null;
  texts: Array<{ label: string; before: string | null; after: string | null }>;
  quote: string | null;
  undone: boolean;
  can_undo: boolean;
  can_redo: boolean;
};
export type AppliedRow = {
  id: number;
  at: string;
  signal_id: number;
  signal_title: string | null;
  showcase: Showcase;
  // Изменение по принятой правке участника.
  participant: boolean;
  mark: number | null;
  reason: string | null;
  comment: string | null;
  changes: CardChange[];
  refused: Refusal[];
  pending: Array<{ part: string; label: string }>;
};
export type Applied = { week: string | null; weeks: Array<{ start: string; changes: number }>; rows: AppliedRow[] };

export function getApplied(filters: { week?: string; q?: string } = {}) {
  const params = new URLSearchParams();
  if (filters.week) params.set("week", filters.week);
  if (filters.q) params.set("q", filters.q);
  const query = params.toString();
  return apiFetch<Applied>(`/api/feedback-journal/applied${query ? `?${query}` : ""}`);
}
export const undoChange = (actionId: number, change: number) =>
  post<{ status: string; failed: string | null; consequence?: string }>(`actions/${actionId}/undo`, { change });
export const redoChange = (actionId: number, change: number) => post<{ status: string }>(`actions/${actionId}/redo`, { change });

// --- История правил --------------------------------------------------------------------------------------------------

export type RuleStatus = "acting" | "removed" | "replaced" | "rejected" | "missed";
export type ShortRule = { rule_id: number; name: string | null; text: string };
export type LibraryRule = {
  rule_id: number | null;
  proposal_id: number | null;
  agent: string;
  step_label: string;
  category: "business" | "technology" | null;
  name: string | null;
  text: string;
  status: RuleStatus;
  since: string | null;
  until: string | null;
  proposed_at: string | null;
  reason: string | null;
  event_ids: number[];
  quotes: string[];
  // Если правило вернуть: действующие, которые уступят ему место, и прежние, которые вернутся вместе с ним.
  displaces: ShortRule[];
  returns_with: ShortRule[];
  can_remove: boolean;
  can_restore: boolean;
  can_offer: boolean;
};

export const getLibrary = () => apiFetch<{ limit: number; rules: LibraryRule[] }>("/api/feedback-journal/library");
export const removeRule = (ruleId: number) => post<{ version: number }>(`library/${ruleId}/remove`);
// insteadOf: действующие правила, которые уступят место прежнему.
export const restoreRule = (ruleId: number, insteadOf: number[]) =>
  post<{ version: number }>(`library/${ruleId}/restore`, { instead_of: insteadOf });
export const offerRule = (proposalId: number) => post<{ proposal_id: number }>(`library/proposals/${proposalId}/offer`);

// --- Карточка и отметка в боковой панели -----------------------------------------------------------------------------

export type CardMark = {
  id: number;
  signal_id: number | null;
  at: string;
  verdict_label: string | null;
  author: string | null;
  reason: string | null;
  comment: string | null;
  corrected_title: string | null;
  corrected_thesis: string | null;
};
export type CardInfo = {
  id: number;
  title: string;
  summary: string | null;
  theme: string | null;
  band_label: string | null;
  showcase: "business" | "technology";
  // Где карточка сейчас: видна в ленте, убрана людьми, отклонена, склеена с повтором.
  place: "shown" | "removed" | "rejected" | "merged";
  merged_into: number | null;
};

// Столько номеров сервер берёт за раз; у правила отметок бывает больше.
const PART = 60;

export async function getCards(marks: number[], signals: number[]): Promise<{ marks: CardMark[]; cards: CardInfo[] }> {
  const parts = Array.from({ length: Math.max(1, Math.ceil(marks.length / PART)) }, (_, at) => marks.slice(at * PART, (at + 1) * PART));
  const found = await Promise.all(parts.map((part, at) => {
    const params = new URLSearchParams();
    if (part.length) params.set("marks", part.join(","));
    if (!at && signals.length) params.set("signals", signals.join(","));
    return apiFetch<{ marks: CardMark[]; cards: CardInfo[] }>(`/api/feedback-journal/cards?${params.toString()}`);
  }));
  return { marks: found.flatMap((one) => one.marks), cards: found.flatMap((one) => one.cards) };
}
