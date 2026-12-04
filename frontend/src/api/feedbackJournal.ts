import { apiFetch } from "./client";

// Журнал ОС: вкладка «Обратная связь» из вкладок: «Применено автоматически», «Предложено
// пользователями» (правки участников), «Предложено потребителями (RAG)» (отрицательные отклики потребителя выпуска,
// только администратору), «Изменение правил агентов», «История». Решения, отмена и настройки только у администратора
// (сервер отвечает остальным 403).

// refused: у строки «Применено автоматически» ничего не легло, только отказы с причиной; info: отклики потребителя «к
// сведению».
export type JournalStatus = "done" | "pending" | "approved" | "modified" | "dismissed" | "applied" | "undone" | "stale"
  | "refused" | "info";
export type JournalTab = "applied" | "proposed" | "consumer" | "rules" | "history";
// immediate: явное действие администратора без отметки (кнопка «Вернуть» в «Отклонённых»). rule_proposal: предложение
// правила эксперта агенту, set_check: ежемесячная проверка всего набора правил агента, list_check: проверка набора
// агента при сборке недельного списка, watch_alarm: тревога сторожа решений агента. participant_edit: правка участника,
// ждёт «Принять» или «Отклонить» администратора; consumer_reactions: отклики потребителя по карточке.
export type JournalKind = "mark" | "signal_proposal" | "sample_task" | "immediate" | "rule_proposal" | "set_check"
  | "list_check" | "watch_alarm" | "participant_edit" | "consumer_reactions";

export type JournalStep = { label: string; at: string | null; author: string | null };

// Изменение в строке журнала. У предложения разбора ОС: поле, что было и что станет, цитата, отметки основания. У
// строки «Применено автоматически» (ОС v2): номер изменения в строке (по нему отмена), текст «поле: было → стало»,
// отменено ли, подпись кнопки отмены, откуда значение (поле формы или рекомендации), три слоя подогнанного текста.
export type JournalChange = {
  field: string;
  label?: string;
  value?: unknown;
  shown?: string;
  previous?: string | null;
  quote?: string | null;
  event_ids?: number[];
  change?: number;
  text?: string;
  undone?: boolean;
  undo_label?: string;
  source?: "form" | "agent" | string;
  layers?: Record<string, { human: string; fitted: string; before: string }>;
  // Правка участника: поле уже менял администратор после отметки участника.
  admin_changed?: boolean;
};

// Что не применено и почему; что ждёт модели.
export type JournalRefusal = { field: string; label: string; reason: string };
export type JournalPending = { part: string; label: string };
// Откат действующей версии набора правил: какие версии снимутся (из тревоги сторожа: всё согласованное подряд из того
// же недельного списка), к какой версии, какие правила перестанут действовать и какие снова будут действовать.
export type RollbackPreview = {
  agent_label: string;
  from_version: number;
  to_version: number;
  versions?: number[];
  stops: Array<{ id: number; text: string }>;
  returns?: Array<{ id: number; text: string }>;
};

// Отклик потребителя выпуска в основании предложения (#200): без автора, роль, подпись кнопки, день.
export type JournalReaction = { id: number; role: string; reaction: string; day: string; signal_id: number };

export type JournalBasis = {
  id: number;
  author: string | null;
  role: string | null;
  at: string | null;
  verdict: string | null;
  reason: string | null;
  comment: string | null;
  corrected_title: string | null;
  corrected_thesis: string | null;
  duplicate_of_signal_id: number | null;
};

export type JournalPublication = {
  signal_id: number;
  title: string | null;
  url: string | null;
  theme: string | null;
  reason: string | null;
  origin: string | null;
};

// Правило эксперта (#190): агент и шаг, при нужде категория, у поиска тема; текст правила.
export type JournalRule = {
  agent: string;
  agent_label: string;
  step: string;
  step_label: string;
  category: string | null;
  category_label: string | null;
  topic: string | null;
  text: string;
};

// Строка автопроверки, которая сдвинулась (или «было / стало» у «Сути и перевода», найдено ли у поиска).
export type JournalCheckSample = {
  signal_id: number;
  label: string | null;
  field?: string | null;
  kind?: string | null;
  expected?: unknown;
  expert?: string | null;
  before?: unknown;
  after?: unknown;
  direction?: "toward" | "away" | null;
  with?: boolean;
  without?: boolean;
};

// Расхождение выборки потока: решение агента сейчас и с новым набором словами (его размечает администратор).
export type FlowDiscrepancy = { key: string; signal_id: number; label: string; before: string; after: string };

// Выборка потока: решения агента за неделю с новым набором; у «Сути и перевода» тексты «было / стало» без числа.
// pct: доля решений всего потока недели, которые поменяются (у выборки «поровну по группам» группа весит своим
// размером), sample_pct: доля в самой выборке.
export type JournalFlow = {
  total?: number;
  changed?: number;
  pct?: number;
  sample_pct?: number;
  errors: number;
  moves?: Array<{ before: string; after: string; count: number }>;
  discrepancies?: FlowDiscrepancy[];
  examples?: FlowDiscrepancy[];
  no_count?: boolean;
  texts?: Array<{ signal_id: number; label: string | null; field: string | null; before: string; after: string }>;
};

export type CheckVerdict = "better" | "worse" | "unseen";
// Ответ администратора на расхождение выборки потока: верно новое решение, верно прежнее, оба неверны (не сдвиг).
export type DiscrepancyAnswer = "new" | "old" | "neither";

// Итог проверки набора правил агента: сдвиги к эталону и от него, итог по тесту Макнемара («лучше», «хуже», «эффект
// не виден») и вероятность такого перевеса случайно; выборка потока; разметка расхождений администратором.
export type JournalCheck = {
  id: number;
  status: "queued" | "done" | "postponed" | "failed";
  mode: "rule" | "set" | "list";
  rows: number;
  toward: number;
  away: number;
  unchanged: number;
  verdict: CheckVerdict | null;
  verdict_label: string | null;
  // Вероятность получить случайно больший перевес (p_side: к эталону или от него); уровень итога и порог сдвигов.
  p: number | null;
  p_side?: "toward" | "away" | null;
  level_pct?: number;
  min_shifts?: number;
  // Сдвиги в тесте вместе с разметкой расхождений потока; сбои прогонов эталона.
  toward_total?: number;
  away_total?: number;
  labeled?: Record<DiscrepancyAnswer, number>;
  errors?: number;
  note: string | null;
  no_count: boolean;
  baseline: { accepted: number; computed: number } | null;
  samples: JournalCheckSample[];
  flow: JournalFlow | null;
  // Разметка расхождений: ключ → ответ; сколько ещё ждут разметки; сколько раз разметку меняли.
  labels: Record<string, DiscrepancyAnswer>;
  labels_needed: number;
  relabeled?: number;
  search: Record<string, { found: number; error: string | null }> | null;
  finished_at: string | null;
};

// Можно ли согласовать предложение по итогу проверки набора его агента; hint: почему нельзя или что нужно.
export type RuleApproval = {
  verdict: CheckVerdict | null;
  allowed: boolean;
  needs_reason: boolean;
  labels_needed: number;
  hint: string | null;
};

// Доля решений агента, которая сдвинулась после новой версии набора (тревога сторожа).
export type WatchShift = {
  key: string;
  label: string;
  before: number;
  after: number;
  before_count: number;
  after_count: number;
  unit: string;
};

export type JournalEntry = {
  key: string;
  kind: JournalKind;
  id: number;
  at: string | null;
  author: string | null;
  role: string | null;
  signal_id: number | null;
  signal_title: string | null;
  showcase: string | null;
  agents: string[];
  status: JournalStatus;
  // Путь действия: только где шагов больше двух (иначе его заменяет строка итога).
  path: JournalStep[];
  // ОС v2: вкладка строки, роль словами, статус словами по тому, что произошло, одна строка итога.
  tab?: JournalTab;
  role_label?: string;
  status_label?: string;
  result?: string;
  // «Применено автоматически»: отметка, что не применено, что ждёт модели, кнопки отмены, тексты отметки.
  event_id?: number | null;
  refused?: JournalRefusal[];
  pending?: JournalPending[];
  undo?: Array<{ change: number; label: string }>;
  // Строка «сразу» принятой правки участника: чья правка.
  accepted_from?: { edit_id: number; author: string | null } | null;
  details?: {
    reason?: string | null;
    comment?: string | null;
    corrected_title?: string | null;
    corrected_thesis?: string | null;
    duplicate_of_signal_id?: number | null;
    attributes_json?: Record<string, string> | null;
  };
  rollback?: RollbackPreview | null;
  // Отметка.
  verdict?: string | null;
  reason?: string | null;
  comment?: string | null;
  corrected_title?: string | null;
  corrected_thesis?: string | null;
  duplicate_of_signal_id?: number | null;
  applied?: boolean;
  system?: string[];
  awaits_slice?: boolean;
  action_id?: number | null;
  can_undo?: boolean;
  proposals?: Array<{ id: number; status: string }>;
  // Предложение разбора ОС.
  quote?: string | null;
  event_ids?: number[];
  changes?: JournalChange[];
  // «Изменить»: что предлагал разбор ОС, когда на карточку легла формулировка администратора (changes).
  proposed_changes?: JournalChange[] | null;
  basis?: JournalBasis[];
  reactions?: JournalReaction[];
  can_decide?: boolean;
  // Задача выборки.
  publications?: JournalPublication[];
  month?: string | null;
  can_close?: boolean;
  // Предложение правила эксперта (#190) и проверка набора правил.
  rule?: JournalRule | null;
  proposed_rule?: JournalRule | null;
  rule_kind?: RuleKind;
  // Недельный список правил (ОС v2): на скольких карточках и отметках стоит, цитаты, у «снять» противоречащие отметки,
  // какое предложение прошлого списка продолжает, сколько номеров отметок не из разметок этой ошибки отброшено.
  cards?: number;
  marks?: number;
  dropped_marks?: number;
  quotes?: string[];
  against?: number[];
  carries?: number[];
  list_slice?: number | null;
  replaced?: Array<JournalRule & { id: number }>;
  check?: JournalCheck | null;
  // Допуск согласования по итогу проверки набора агента (у ждущего решения предложения).
  approval?: RuleApproval | null;
  version?: number | null;
  can_rollback?: boolean;
  seed?: string | null;
  set_agent?: string;
  set_agent_label?: string;
  // Проверка набора списка: какие предложения она мерила; разметить расхождения потока может администратор.
  checked_proposals?: number[];
  can_label?: boolean;
  // Тревога сторожа: какие доли сдвинулись и сколько решений в окнах до версии и на ней.
  shifts?: WatchShift[];
  windows?: { before: number; after: number; days?: number | null };
};

export type JournalFilters = {
  tab?: JournalTab;
  status?: string;
  showcase?: string;
  agent?: string;
  author?: string;
  signal_id?: number;
  kind?: string;
  // Неделя: любой её день ГГГГ-ММ-ДД или all; пусто: текущая (по Москве).
  week?: string;
  // Карточка номером или словами заголовка.
  q?: string;
  // Вид правки и «показать отменённые» у вкладки «Применено автоматически».
  edit?: string;
  undone?: boolean;
  // Вид отклика у вкладки «Предложено потребителями (RAG)».
  reaction?: string;
  // Вид предложения у вкладки «Изменение правил агентов».
  rule_kind?: string;
  verdict?: string;
  limit?: number;
};

// Вид предложения правила: добавить, уточнить, свести, снять (сервер: feedback_weekly_prompt.KINDS).
export type RuleKind = "new" | "refine" | "merge" | "remove";

export type JournalPage = {
  entries: JournalEntry[];
  authors: string[];
  // Число ждущих решения на вкладках.
  counts?: Partial<Record<JournalTab, number>>;
  week?: { start: string; end: string } | null;
};

export type JournalSlice = {
  id: number;
  trigger: string;
  status: string;
  window_from: string;
  window_to: string;
  signals: number;
  proposals: number;
  note: string | null;
  author: string | null;
  created_at: string;
  finished_at: string | null;
};

// Кандидат, которого недельное сведение не взяло в список: отклонил агент ОС или код, с причиной.
export type RuleCandidate = {
  agent: string;
  agent_label: string;
  step: string;
  step_label: string;
  text: string;
  reason: string;
  source: "agent" | "code";
  signals: number[];
};

export type RuleList = {
  slice_id: number;
  at: string | null;
  rejected: RuleCandidate[];
  markups: number;
  new_markups: number;
  carried: number;
};

export type JournalOverview = {
  slices: JournalSlice[];
  running: boolean;
  next_slice_at: string;
  month_spend_usd: number;
  ceiling_usd: number;
  warning: string | null;
  // Предохранитель задач по отметкам за сутки (ОС v2): части отметок ждут.
  marks_warning?: string | null;
  // Последний недельный список правил с отклонёнными кандидатами и разметок к следующему срезу.
  rule_list?: RuleList | null;
  markups_waiting?: number;
};

// Отклонённый смысл правила: агент ОС его больше не предлагает, пока его не вернут в предложения.
export type RejectedMeaning = {
  id: number;
  rule: JournalRule;
  rule_kind: RuleKind;
  author: string | null;
  at: string;
  proposal_id: number | null;
  signals: number;
  marks: number;
  quote: string | null;
  returned_at: string | null;
  returned_by: string | null;
  returned_proposal_id: number | null;
  can_return: boolean;
};

// «История» по неделе: срезы недели, решения по предложениям правил, отклонённые смыслы.
export type WeekSummary = {
  week: { start: string; end: string } | null;
  slices: Array<{ id: number; status: string; markups: number; proposals: number; rejected: number;
    note: string | null; at: string }>;
  decisions: { approved: number; dismissed: number; carried: number };
  meanings: RejectedMeaning[];
};

export function listJournal(filters: JournalFilters = {}) {
  const params = new URLSearchParams();
  for (const key of ["tab", "status", "showcase", "agent", "author", "kind", "week", "q", "edit", "reaction",
    "rule_kind", "verdict"] as const) {
    const value = filters[key];
    if (value) params.set(key, value);
  }
  if (filters.signal_id) params.set("signal_id", String(filters.signal_id));
  if (filters.undone) params.set("undone", "true");
  params.set("limit", String(filters.limit ?? 100));
  return apiFetch<JournalPage>(`/api/feedback-journal?${params.toString()}`);
}

export function journalOverview() {
  return apiFetch<JournalOverview>("/api/feedback-journal/overview");
}

export function weekSummary(week?: string) {
  const params = new URLSearchParams();
  if (week) params.set("week", week);
  return apiFetch<WeekSummary>(`/api/feedback-journal/week?${params.toString()}`);
}

export function returnMeaning(meaningId: number) {
  return apiFetch<{ proposal_id: number }>(`/api/feedback-journal/meanings/${meaningId}/return`, { method: "POST" });
}

export type ProposalDecision = "approve" | "modify" | "dismiss";

// Решение по предложению. У предложения правила только «Согласовать» и «Отклонить»; reason: причина согласования
// словами, когда проверка набора агента «эффект не виден».
export type RuleDecisionExtra = { reason?: string };

// Итог решения. У принятой правки участника (ОС v2) ещё то, что сделала с карточкой отметка администратора: что
// легло (removed, recategorized, merged, attributes), что ждёт модели и что не применено.
export type DecisionResult = {
  status: JournalStatus;
  version?: number;
  refused?: Array<{ label: string; reason: string }>;
  pending?: string[];
  removed?: boolean;
  recategorized?: string;
  merged?: boolean;
  attributes?: number;
};

export function decideProposal(proposalId: number, decision: ProposalDecision,
                               changes: Array<{ field: string; value: string }> = [], extra: RuleDecisionExtra = {}) {
  return apiFetch<DecisionResult>(
    `/api/feedback-journal/proposals/${proposalId}/decision`,
    { method: "POST", body: JSON.stringify({ decision, changes, ...extra }) },
  );
}

// Откат только с подтверждением: экран сначала называет версию и правила, которые перестанут действовать.
export function rollbackRule(proposalId: number) {
  return apiFetch<{ status: JournalStatus; from_version: number; to_version: number }>(
    `/api/feedback-journal/proposals/${proposalId}/rollback`, { method: "POST", body: JSON.stringify({ confirm: true }) });
}

// Откат версии из тревоги сторожа: тоже только с подтверждением.
export function rollbackAlarm(alarmId: number) {
  return apiFetch<{ status: JournalStatus; from_version: number; to_version: number }>(
    `/api/feedback-journal/alarms/${alarmId}/rollback`, { method: "POST", body: JSON.stringify({ confirm: true }) });
}

// Разметка расхождений выборки потока («новое решение верно?»): ответы идут в тест, итог пересчитывает код.
export function labelDiscrepancies(checkId: number, labels: Array<{ key: string; answer: DiscrepancyAnswer }>) {
  return apiFetch<{ check_id: number; verdict: CheckVerdict }>(`/api/feedback-journal/checks/${checkId}/labels`,
    { method: "POST", body: JSON.stringify({ labels }) });
}

// Правила эксперта по агентам (#190): действующая версия набора, её правила и прежние версии.
export type ExpertRuleView = JournalRule & { id: number; approved_by: string | null; approved_at: string };
export type ExpertRuleSetVersion = {
  version: number;
  rules: number;
  current: boolean;
  previous_version: number;
  author: string | null;
  at: string;
  action_id: number | null;
};
export type ExpertRulesAgent = {
  agent: string;
  label: string;
  steps: Array<{ step: string; label: string }>;
  version: number;
  action_id: number | null;
  rules: ExpertRuleView[];
  history: ExpertRuleSetVersion[];
  rollback?: RollbackPreview | null;
};
export type ExpertRulesOverview = { agents: ExpertRulesAgent[]; limit: number; can_rollback: boolean };

export function listExpertRules() {
  return apiFetch<ExpertRulesOverview>("/api/feedback-journal/rules");
}

// Отмена строки целиком или одного изменения (change: его номер в строке); итог называет последствие.
export function undoAction(actionId: number, change?: number) {
  return apiFetch<{ status: JournalStatus; failed: string | null; consequence?: string }>(
    `/api/feedback-journal/actions/${actionId}/undo`,
    { method: "POST", ...(change === undefined ? {} : { body: JSON.stringify({ change }) }) });
}

export function closeTask(actionId: number) {
  return apiFetch<{ status: JournalStatus }>(`/api/feedback-journal/tasks/${actionId}/close`, { method: "POST" });
}
