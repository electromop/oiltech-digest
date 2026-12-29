import type { AlarmDecision, Check, Decision, OutcomeId, RuleDecision, Waiting, WatchShift } from "../../api/feedbackJournal";
import type { Tone } from "./Chip";
import type { IconName } from "./icons";
import { count, percent, plural } from "./wording";

// Ленты раздела «Ждут решения» и слова о решениях: чем лента закончилась, что показала проверка, что поменяется.

export const AGENTS: Record<string, { name: string; job: string; icon: IconName }> = {
  otbor: { name: "«Отбор»", job: "решает, брать ли новость", icon: "funnel" },
  summary: { name: "«Суть и перевод»", job: "пишет заголовок и суть", icon: "languages" },
  card: { name: "«Карточка»", job: "ставит тему, дату и участников", icon: "card" },
  scores: { name: "«Баллы»", job: "оценивает карточки", icon: "gauge" },
  dedup: { name: "«Дедуп»", job: "сводит повторы новостей", icon: "combine" },
  search: { name: "«Поиск радара»", job: "ищет новости по темам", icon: "radar" },
};
export const agentOf = (key: string | null | undefined) => AGENTS[key ?? ""] ?? { name: key ?? "Агент", job: "", icon: "bot" as const };

// Что можно сделать с правилами ленты: проверка у них одна на агента, поэтому и состояние общее.
type LaneState = "ready" | "reason" | "labels" | "blocked" | "waiting";
export type Lane = {
  key: string;
  // Об этом же агенте ждёт предупреждение сторожа: новое решение по его правилам закроет предупреждение.
  watched: boolean;
  kind: Decision["kind"];
  title: string;
  note: string;
  icon: IconName;
  // У лент без проверки (предупреждения, правки, отклики) состояния нет.
  state: LaneState | null;
  check: Check | null;
  decisions: Decision[];
};

export const STATE: Record<LaneState, { tone: Tone; icon: IconName; label: string }> = {
  ready: { tone: "ok", icon: "check", label: "Можно согласовать" },
  reason: { tone: "warn", icon: "pen", label: "Нужна причина" },
  labels: { tone: "info", icon: "list", label: "Сначала разметка" },
  blocked: { tone: "bad", icon: "stop", label: "Согласовать нельзя" },
  waiting: { tone: "muted", icon: "clock", label: "Ждёт проверки" },
};

const OTHERS: Record<Exclude<Decision["kind"], "rule">, Pick<Lane, "title" | "note" | "icon">> = {
  alarm: { title: "Агент решает иначе", note: "после новых правил", icon: "alert" },
  edit: { title: "Правки участников", note: "изменят карточку, если принять", icon: "user" },
  sample: { title: "Выборка на просмотр", note: "не отклонил ли «Отбор» лишнее", icon: "eye" },
  reaction: { title: "Отклики потребителя", note: "что ответили на выпуск", icon: "message" },
};
// Сначала то, что можно согласовать сразу; то, что ждёт проверки, после остальных правил.
const ORDER = ["ready", "reason", "labels", "blocked", "waiting", "alarm", "edit", "sample", "reaction"];

// Решение это правило, предупреждение и правка; выборка и отклики к сведению и в число решений не входят.
export const isDecision = (one: Decision) => one.kind !== "sample" && one.kind !== "reaction";

function stateOf(rules: RuleDecision[]): LaneState {
  const approval = rules.find((one) => one.approval)?.approval;
  if (!approval) return "ready";
  if (!approval.verdict) return "waiting";
  if (approval.labels_needed) return "labels";
  if (!approval.allowed) return "blocked";
  return approval.needs_reason ? "reason" : "ready";
}

// Агенты, о сдвиге которых ждёт решения предупреждение.
export const watchedAgents = (decisions: Decision[]) =>
  new Set(decisions.flatMap((one) => (one.kind === "alarm" && !one.outcome ? [one.agent] : [])));

export function buildLanes({ decisions, checks, edits_later: later }: Pick<Waiting, "decisions" | "checks" | "edits_later">): Lane[] {
  const lanes = new Map<string, Lane>();
  const watched = watchedAgents(decisions);
  for (const one of decisions) {
    const key = one.kind === "rule" ? `rule:${one.agent}:${one.check_id ?? "none"}` : one.kind;
    let lane = lanes.get(key);
    if (!lane) {
      const agent = one.kind === "rule" ? agentOf(one.agent) : null;
      lane = { key, kind: one.kind, state: null, check: null, decisions: [], watched: one.kind === "rule" && watched.has(one.agent),
        ...(agent ? { title: agent.name, note: agent.job, icon: agent.icon } : OTHERS[one.kind as keyof typeof OTHERS]) };
      if (one.kind === "rule") lane.check = checks[String(one.check_id)] ?? null;
      if (one.kind === "edit" && later) lane.note = `ещё ${count(later, "правка", "правки", "правок")} следом за этими`;
      lanes.set(key, lane);
    }
    lane.decisions.push(one);
  }
  // Решённая целиком уходит вниз.
  const rank = (lane: Lane) => (lane.decisions.some((one) => !one.outcome) ? ORDER.indexOf(lane.state ?? lane.kind) : ORDER.length);
  for (const lane of lanes.values()) if (lane.kind === "rule") lane.state = stateOf(lane.decisions as RuleDecision[]);
  return [...lanes.values()].sort((a, b) => rank(a) - rank(b));
}

// --- Проверка --------------------------------------------------------------------------------------------------------

export function labelled(check: Check | null) {
  const shown = check?.flow?.discrepancies ?? [];
  return { total: shown.length, done: shown.filter((one) => check?.answers[one.key]).length };
}

export type Verdict = { tone: Tone; icon: IconName; label: string; text: string };

// Итог проверки словами. Проверка меряет все новые правила агента вместе, поэтому и сказано так.
export function verdict(lane: Lane): Verdict {
  const { check } = lane;
  if (!check?.verdict) return { tone: "muted", icon: "clock", ...noCheck(check) };
  if (check.no_count) {
    return { tone: "info", icon: "pen", label: "Решать по текстам",
      text: "Качество текста числом не измерить. Сравните, как агент писал и как напишет." };
  }
  const { toward_total: toward, away_total: away } = check;
  const { total, done } = labelled(check);
  if (lane.state === "labels") {
    const changed = check.flow?.changed ?? 0;
    return { tone: "info", icon: "list", label: "Сначала разметка",
      text: `За неделю ${plural(changed, "поменялось бы", "поменялись бы", "поменялись бы")} `
        + `${count(changed, "решение", "решения", "решений")} из ${check.flow?.total}, а оценок эксперта для вывода мало. `
        + `Посмотрите ${count(total, "карточку", "карточки", "карточек")}, и проверка пересчитается.` };
  }
  // Разметка входит в счёт, когда ответ есть на все карточки.
  const rows = check.rows + (total && done === total ? total : 0);
  const became = plural(toward, "стал", "стали", "стали");
  if (check.verdict !== "unseen") {
    const rules = lane.decisions.length;
    const who = rules > 1 ? `Со всеми ${rules} ${plural(rules, "новым правилом", "новыми правилами", "новыми правилами")} сразу` : "С этим правилом";
    const text = `${who} ближе к эксперту ${became} ${count(toward, "ответ", "ответа", "ответов")} из ${rows}, дальше ${away}.`;
    if (check.verdict === "better") return { tone: "ok", icon: "check", label: "Проверка за", text };
    return { tone: "bad", icon: "stop", label: "Проверка против",
      text: rules > 1 ? `${text} Отклоните лишние, остальные подождут следующего разбора.` : text };
  }
  if (toward + away >= 4) {
    return { tone: "warn", icon: "alert", label: "Проверка не дала ответа",
      text: `Ближе к эксперту ${became} ${count(toward, "ответ", "ответа", "ответов")} из ${rows}, дальше ${away}. Такой перевес бывает и случайно.` };
  }
  return { tone: "warn", icon: "alert", label: "Проверка не дала ответа",
    text: rows ? `Ближе к эксперту ${became} ${count(toward, "ответ", "ответа", "ответов")} из ${rows}, дальше ${away}. Для вывода этого мало.`
      : "Оценок эксперта по этому шагу нет, сравнить не с чем." };
}

function noCheck(check: Check | null): Pick<Verdict, "label" | "text"> {
  if (check?.status === "queued") {
    return { label: "Проверка идёт", text: "Агент отвечает на прошлые карточки с новым правилом. Согласовать можно будет после проверки." };
  }
  if (check?.status === "postponed") {
    return { label: "Проверка отложена", text: "Месячный лимит расходов на проверки исчерпан. Она пойдёт сама в начале следующего месяца." };
  }
  return { label: check ? "Проверка не выполнена" : "Проверки ещё нет",
    text: "Следующий еженедельный разбор проверит правило, если появятся новые отметки с той же ошибкой. Без них оно уйдёт в историю." };
}

// --- Правило ---------------------------------------------------------------------------------------------------------

export const RULE_KIND: Record<RuleDecision["rule_kind"], string> = {
  new: "Новое правило", refine: "Уточнить правило", merge: "Свести правила в одно", remove: "Снять правило",
};

const CARD_FIELD: Record<string, string> = {
  theme: "тему", event_date: "дату события", participants: "компании и страны", event_type: "тип события",
  region: "регион", technology_class: "класс технологии", maturity: "стадию",
};
const SHOWCASE = { business: "бизнес-лента", technology: "технологический радар" };
const OF_SHOWCASE = { business: " бизнес-ленты", technology: " технологического радара" };

export const where = (one: RuleDecision) => (one.rule.category ? SHOWCASE[one.rule.category] : "обе ленты");

// Что начнёт делать агент и чего согласование не тронет.
export function effect({ rule, rule_kind: kind }: RuleDecision): string {
  const lane = rule.category ? OF_SHOWCASE[rule.category] : "";
  if (kind === "remove") return `Агент ${agentOf(rule.agent).name} перестанет применять правило к новым карточкам. Прежние не изменятся.`;
  switch (rule.agent) {
    case "otbor": {
      const what = { business: "новые бизнес-новости", technology: "новые новости о технологиях" };
      return `Агент «Отбор» начнёт так отбирать ${rule.category ? what[rule.category] : "новые новости"}. Отобранное раньше не изменится.`;
    }
    case "summary":
      return `Агент «Суть и перевод» начнёт так писать ${rule.step === "title" ? "новые заголовки" : "новую суть"}${lane}. Готовые тексты не изменятся.`;
    case "card":
      return `Агент «Карточка» начнёт так ставить ${CARD_FIELD[rule.step] ?? "поля"} новым карточкам${lane}. Прежние не изменятся.`;
    case "scores":
      return `Агент «Баллы» начнёт так оценивать новые карточки${lane}. Прежние баллы не изменятся.`;
    case "dedup":
      return "Агент «Дедуп» начнёт так сводить новые повторы. Уже склеенное не изменится.";
    default:
      return `Поиск радара начнёт искать и по этим словам в теме «${rule.topic ?? ""}».`;
  }
}

export function weekEffect(check: Check | null): string | null {
  const flow = check?.flow;
  if (!flow || flow.no_count || flow.total === undefined) return null;
  const changed = flow.changed ?? 0;
  if (!changed) return `Не поменялось бы ни одно решение из ${flow.total}.`;
  const main = `${plural(changed, "Поменялось бы", "Поменялись бы", "Поменялись бы")} ${count(changed, "решение", "решения", "решений")} из ${flow.total}`;
  return flow.sample_pct !== undefined && flow.pct !== undefined && Math.abs(flow.sample_pct - flow.pct) >= 1
    ? `${main} проверенных, по всей неделе около ${percent(flow.pct)}.` : `${main}.`;
}

export const together = (lane: Lane) => (lane.decisions.length > 1
  ? `Это если согласовать все ${count(lane.decisions.length, "новое правило", "новых правила", "новых правил")} агента.` : null);

// --- Предупреждение сторожа ------------------------------------------------------------------------------------------

export const strongest = (one: AlarmDecision): WatchShift[] =>
  [...one.shifts].sort((a, b) => Math.abs(b.after - b.before) - Math.abs(a.after - a.before));

function alarmTitle(one: AlarmDecision): string {
  const { name } = agentOf(one.agent);
  const [main] = strongest(one);
  if (!main) return `${name} решает иначе`;
  if (one.shifts.length > 3) return `${name} иначе ставит темы и типы событий`;
  const often = main.after > main.before ? "чаще" : "реже";
  switch (one.agent) {
    case "otbor":
      return `${name} ${often} берёт ${main.key === "business" ? "бизнес-новости" : main.key === "technology" ? "технологии" : "новости «другое»"}`;
    case "dedup":
      return `${name} ${often} считает новости одним событием`;
    case "search":
      return `${name} находит ${main.after > main.before ? "больше" : "меньше"} новостей за прогон`;
    default:
      return `${name} ${often} ставит ${main.label.match(/«[^»]+»/)?.[0] ?? main.label}`;
  }
}

// --- Решение ---------------------------------------------------------------------------------------------------------

export function titleOf(one: Decision): string {
  switch (one.kind) {
    case "rule": return one.rule.name || one.rule.text;
    case "alarm": return alarmTitle(one);
    case "sample": return "Посмотрите, нет ли среди них нужной";
    default: return one.signal_title ?? `Карточка №${one.signal_id}`;
  }
}

// Чем кончилось: строка итога, коротко для списка, подпись кнопки «взять назад».
type Words = { done: string; short: string; undo: string };
const OUTCOME: Record<OutcomeId, Words> = {
  approve: { done: "Правило согласовано и уже действует", short: "Согласовано", undo: "Отменить" },
  dismiss: { done: "Правило отклонено, агент его больше не предложит", short: "Отклонено", undo: "Вернуть" },
  removed: { done: "Правило согласовали, а потом убрали", short: "Согласовано, потом убрано", undo: "" },
  keep: { done: "Правила оставлены, предупреждение закрыто", short: "Правила оставлены", undo: "" },
  rollback: { done: "Правила откачены, действуют прежние", short: "Откачено", undo: "" },
  accept: { done: "Правка принята, карточка изменилась", short: "Принято", undo: "Отменить" },
  reject: { done: "Правка отклонена, карточка прежняя", short: "Отклонено", undo: "Вернуть" },
  seen: { done: "Просмотрено", short: "Просмотрено", undo: "" },
};
// «Снять правило»: согласие его убирает, отказ оставляет.
const REMOVAL: Partial<Record<OutcomeId, Words>> = {
  approve: { done: "Правило снято, агент его больше не применяет", short: "Снято", undo: "Отменить" },
  dismiss: { done: "Правило осталось, снять его больше не предложат", short: "Оставлено", undo: "Вернуть" },
};
export function outcomeOf(one: Decision): Words {
  const { id } = one.outcome!;
  if (one.kind === "rule" && one.rule_kind === "remove") return REMOVAL[id] ?? OUTCOME[id];
  // Принятая правка могла лечь не вся: что вышло, говорит сервер.
  return one.kind === "edit" ? { ...OUTCOME[id], done: one.result, short: one.result } : OUTCOME[id];
}
export const GOOD = new Set<OutcomeId>(["approve", "keep", "accept", "seen"]);
