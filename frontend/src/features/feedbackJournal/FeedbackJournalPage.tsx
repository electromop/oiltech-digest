import { useCallback, useEffect, useMemo, useState } from "react";
import { ApiError } from "../../api/client";
import {
  closeTask,
  decideProposal,
  journalOverview,
  labelDiscrepancies,
  listExpertRules,
  listJournal,
  returnMeaning,
  rollbackAlarm,
  rollbackRule,
  undoAction,
  weekSummary,
  type DecisionResult,
  type ExpertRulesOverview,
  type JournalEntry,
  type JournalOverview,
  type JournalPage,
  type JournalTab,
  type ProposalDecision,
  type RuleDecisionExtra,
  type WeekSummary,
} from "../../api/feedbackJournal";
import { SkeletonList } from "../shared/Skeleton";
import { ExpertRulesPanel } from "./ExpertRulesPanel";
import { AGENT_LABELS, JournalEntryCard, SHOWCASE_LABELS, STATUS_LABELS } from "./JournalEntryCard";
import { byAgent, RULE_KIND_LABELS, WeekHistoryPanel, WeeklyListPanel } from "./RuleListPanels";

// Вкладка «Обратная связь» (#189; ОС v2): журнал ОС из вкладок. «Применено автоматически»: что отметки
// администратора и принятые правки участников сделали с карточкой сразу, с отменой; «Предложено пользователями»:
// правки участников, «Принять» и «Отклонить» у администратора; «Предложено потребителями (RAG)»: отрицательные отклики
// потребителя выпуска к сведению, только администратору; «Изменение правил агентов»: недельный список правил по агентам
// (только «Согласовать» и «Отклонить», допуск по итогу проверки набора агента), проверки наборов с выборкой потока и
// разметкой расхождений, тревоги сторожа решений с «Откатить», свёрнутые отклонённые кандидаты и разметок к следующему
// срезу;
// «История»: итог недели, решённые предложения правил, отклонённые смыслы с возвратом, версии наборов правил с откатом,
// отметки без действия, прежние предложения по карточке, задачи выборки. Настроек контура на экране нет (их меняет
// команда на сервере). Общие фильтры над вкладками: неделя (по умолчанию текущая), витрина, агент, карточка. Ссылка со
// значка карточки: ?screen=feedback-journal&tab=proposed&signal=<номер карточки>&action=<правка>.

type Props = {
  onUnauthorized: () => void;
  showToast: (text: string, tone?: "default" | "error") => void;
  isAdmin?: boolean;
};

// Фильтры вкладки сверх общих (неделя, витрина, карточка): агент, вид правки и «показать отменённые», статус, автор,
// вид отклика, вид предложения правила.
type TabFilter = "agent" | "edit" | "status" | "author" | "reaction" | "ruleKind" | "verdict";

// Итог проверки набора агента у предложения правила (сервер: feedback_journal.VERDICT_FILTER).
const VERDICT_LABELS: Record<string, string> = {
  better: "лучше",
  worse: "хуже",
  unseen: "эффект не виден",
  none: "нет проверки",
};

const TABS: Array<{ key: JournalTab; label: string; filters: TabFilter[]; adminOnly?: boolean }> = [
  { key: "applied", label: "Применено автоматически", filters: ["agent", "edit"] },
  { key: "proposed", label: "Предложено пользователями", filters: ["agent", "status", "author"] },
  { key: "consumer", label: "Предложено потребителями (RAG)", filters: ["reaction"], adminOnly: true },
  { key: "rules", label: "Изменение правил агентов", filters: ["agent", "status", "ruleKind", "verdict"] },
  { key: "history", label: "История", filters: ["agent", "status", "author"] },
];

function has(tab: JournalTab, filter: TabFilter): boolean {
  return TABS.some((one) => one.key === tab && one.filters.includes(filter));
}

// Статусы правки участника (сервер: participant_edits.STATUS_LABELS).
const EDIT_STATUS_LABELS: Record<string, string> = {
  pending: "ждёт администратора", approved: "принято", dismissed: "отклонено", stale: "устарело",
};
// Отрицательные отклики потребителя выпуска (сервер: exchange_reactions.NEGATIVE).
const REACTION_LABELS: Record<string, string> = {
  not_oilfield: "Не про нефтесервис", card_error: "Ошибка в карточке", not_new: "Не новое", few_facts: "Мало фактов",
};

// Вид правки у вкладки «Применено автоматически» (сервер: feedback_journal_applied.EDIT_KINDS).
const EDIT_LABELS: Record<string, string> = {
  removal: "Уборка", category: "Категория", merge: "Склейка", scores: "Баллы", text: "Текст", attributes: "Атрибуты",
  return: "Возврат",
};
const WEEKS_BACK = 8;

type Filters = {
  week: string;
  showcase: string;
  agent: string;
  q: string;
  edit: string;
  undone: boolean;
  status: string;
  author: string;
  reaction: string;
  ruleKind: string;
  verdict: string;
};

const EMPTY_FILTERS: Filters = { week: "", showcase: "", agent: "", q: "", edit: "", undone: false, status: "",
  author: "", reaction: "", ruleKind: "", verdict: "" };

function filtersFromUrl(): Filters {
  const params = new URLSearchParams(window.location.search);
  const signal = params.get("signal") ?? "";
  // Строка с карточки (прежнее предложение живёт 30 дней) может быть не этой недели: ищем по всем.
  return { ...EMPTY_FILTERS, q: signal, week: (signal || params.get("action")) ? "all" : "" };
}

function tabFromUrl(): JournalTab {
  const params = new URLSearchParams(window.location.search);
  const tab = params.get("tab");
  if (TABS.some((one) => one.key === tab)) return tab as JournalTab;
  // Значок карточки ведёт к ждущей правке участника: она лежит в «Предложено пользователями».
  return params.get("action") ? "proposed" : "applied";
}

function statusLabels(tab: JournalTab): Record<string, string> {
  return tab === "proposed" ? EDIT_STATUS_LABELS : STATUS_LABELS;
}

function actionFromUrl(): string | null {
  const action = new URLSearchParams(window.location.search).get("action");
  return action ? `action:${action}` : null;
}

// Недели для фильтра: текущая и прошлые, с понедельника по воскресенье по Москве; значение: понедельник ГГГГ-ММ-ДД.
function weekOptions(today = new Date()): Array<{ value: string; label: string }> {
  const moscow = new Date(today.toLocaleString("en-US", { timeZone: "Europe/Moscow" }));
  const monday = new Date(moscow);
  monday.setDate(moscow.getDate() - ((moscow.getDay() + 6) % 7));
  const short = (day: Date) => `${String(day.getDate()).padStart(2, "0")}.${String(day.getMonth() + 1).padStart(2, "0")}`;
  const iso = (day: Date) => `${day.getFullYear()}-${String(day.getMonth() + 1).padStart(2, "0")}-${String(day.getDate()).padStart(2, "0")}`;
  const options = [];
  for (let back = 0; back < WEEKS_BACK; back += 1) {
    const start = new Date(monday);
    start.setDate(monday.getDate() - 7 * back);
    const end = new Date(start);
    end.setDate(start.getDate() + 6);
    options.push({ value: back === 0 ? "" : iso(start), label: `${back === 0 ? "Текущая: " : ""}с ${short(start)} по ${short(end)}` });
  }
  return [...options, { value: "all", label: "Все недели" }];
}

function dayMonth(value: string): string {
  const [, month, day] = value.split("-");
  return `${day}.${month}`;
}

// Пустой результат называет неделю и фильтры: «За неделю с 23.11 по 29.11 по фильтрам «Бизнес-лента», «Баллы» ничего
// нет.»
function emptyText(page: JournalPage | null, filters: Filters, tab: JournalTab): string {
  const names = [
    filters.showcase ? SHOWCASE_LABELS[filters.showcase] : null,
    has(tab, "agent") && filters.agent ? AGENT_LABELS[filters.agent] : null,
    filters.q ? filters.q : null,
    has(tab, "edit") && filters.edit ? EDIT_LABELS[filters.edit] : null,
    has(tab, "status") && filters.status ? statusLabels(tab)[filters.status] : null,
    has(tab, "author") && filters.author ? filters.author : null,
    has(tab, "reaction") && filters.reaction ? REACTION_LABELS[filters.reaction] : null,
    has(tab, "ruleKind") && filters.ruleKind ? RULE_KIND_LABELS[filters.ruleKind] : null,
    has(tab, "verdict") && filters.verdict ? `итог: ${VERDICT_LABELS[filters.verdict]}` : null,
  ].filter(Boolean).map((name) => `«${String(name).replace(/^[«"]|[»"]$/g, "")}»`);
  const week = page?.week ? `За неделю с ${dayMonth(page.week.start)} по ${dayMonth(page.week.end)}` : "За все недели";
  return `${week}${names.length ? ` по фильтрам ${names.join(", ")}` : ""} ничего нет.`;
}

// Итог решения по правке участника: что стало с карточкой (сервер отвечает тем же, что отметка администратора).
function editToast(decision: ProposalDecision, result: DecisionResult): string {
  if (decision === "dismiss") return "Отклонено: правка остаётся в журнале, карточка без изменений";
  if (result.pending?.length) return "Принято: правка ушла агентам, итог появится в «Применено автоматически»";
  const landed = result.removed === true || Boolean(result.recategorized) || result.merged === true
    || Boolean(result.attributes);
  if (result.refused?.length && !landed) {
    return `Принято, не применено: ${result.refused[0].label}: ${result.refused[0].reason}`;
  }
  return "Принято: правка применена, изменения в «Применено автоматически»";
}

export function FeedbackJournalPage({ onUnauthorized, showToast, isAdmin = false }: Props) {
  const [tab, setTab] = useState<JournalTab>(tabFromUrl);
  const [filters, setFilters] = useState<Filters>(filtersFromUrl);
  // Слова карточки уходят в запрос не на каждую букву.
  const [query, setQuery] = useState(filters.q);
  const [page, setPage] = useState<JournalPage | null>(null);
  const [overview, setOverview] = useState<JournalOverview | null>(null);
  const [rules, setRules] = useState<ExpertRulesOverview | null>(null);
  const [summary, setSummary] = useState<WeekSummary | null>(null);
  const [closed, setClosed] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const highlighted = useMemo(actionFromUrl, []);
  const weeks = useMemo(() => weekOptions(), []);

  function handleError(error: unknown) {
    if (error instanceof ApiError && error.status === 401) {
      onUnauthorized();
      return;
    }
    showToast(error instanceof Error ? error.message : "Не удалось выполнить запрос", "error");
  }

  useEffect(() => {
    if (query === filters.q) return undefined;
    const timer = window.setTimeout(() => setFilters((current) => ({ ...current, q: query })), 300);
    return () => window.clearTimeout(timer);
  }, [query, filters.q]);

  // Перечитать вкладку и срез: при смене вкладки и фильтров и после действия; от обработчиков App не зависит, иначе
  // каждая перерисовка App (тост) перечитывала бы журнал.
  const reload = useCallback(async () => {
    try {
      const [loaded, state, agents, week] = await Promise.all([
        listJournal({
          tab, week: filters.week || undefined, showcase: filters.showcase || undefined,
          agent: has(tab, "agent") ? filters.agent || undefined : undefined, q: filters.q.trim() || undefined,
          edit: has(tab, "edit") ? filters.edit || undefined : undefined,
          undone: has(tab, "edit") && filters.undone,
          status: has(tab, "status") ? filters.status || undefined : undefined,
          author: has(tab, "author") ? filters.author || undefined : undefined,
          reaction: has(tab, "reaction") ? filters.reaction || undefined : undefined,
          rule_kind: has(tab, "ruleKind") ? filters.ruleKind || undefined : undefined,
          verdict: has(tab, "verdict") ? filters.verdict || undefined : undefined, limit: 200,
        }),
        journalOverview(),
        listExpertRules(),
        tab === "history" ? weekSummary(filters.week || undefined) : Promise.resolve(null),
      ]);
      setPage(loaded);
      setOverview(state);
      setRules(agents);
      setSummary(week);
      setClosed(null);
    } catch (error) {
      if (error instanceof ApiError && error.status === 403) setClosed(error.message);
      else handleError(error);
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab, filters]);

  useEffect(() => { void reload(); }, [reload]);

  useEffect(() => {
    if (highlighted && page) document.getElementById(`journal-${highlighted}`)?.scrollIntoView?.({ block: "center" });
  }, [highlighted, page]);

  async function act<T>(run: () => Promise<T>, done: string | ((result: T) => string)) {
    setBusy(true);
    try {
      const result = await run();
      showToast(typeof done === "string" ? done : done(result), "default");
      await reload();
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) {
        showToast(error.message, "error");
        await reload();
      } else {
        handleError(error);
      }
    } finally {
      setBusy(false);
    }
  }

  function decide(entry: JournalEntry, decision: ProposalDecision, changes: Array<{ field: string; value: string }> = [],
                  extra: RuleDecisionExtra = {}) {
    if (entry.kind === "participant_edit") {
      void act(() => decideProposal(entry.id, decision), (result) => editToast(decision, result));
      return;
    }
    const rule = entry.kind === "rule_proposal";
    const done = {
      approve: rule ? "Согласовано: система выпустила новую версию набора правил агента"
        : "Согласовано: система применила улучшение",
      modify: "Новая формулировка применена",
      dismiss: rule ? "Отклонено: смысл запомнен, агент ОС его больше не предложит"
        : "Предложение отклонено, остаётся в журнале",
    }[decision];
    void act(() => decideProposal(entry.id, decision, changes, extra), done);
  }

  function rollback(proposalId: number) {
    void act(() => rollbackRule(proposalId), "Откат: действует прежняя версия набора правил");
  }

  // Откат из строки: у тревоги сторожа своя точка (версия, о которой тревога), у предложения правила: по предложению.
  function rollbackEntry(entry: JournalEntry) {
    if (entry.kind === "watch_alarm") {
      void act(() => rollbackAlarm(entry.id), "Откат: действует прежняя версия набора правил");
      return;
    }
    rollback(entry.id);
  }

  function undo(entry: JournalEntry, change?: number) {
    const actionId = entry.kind === "mark" ? Number(entry.action_id) : entry.id;
    void act(() => undoAction(actionId, change),
      (result) => `Отменено: ${result.consequence || "карточка в прежнем состоянии"}`);
  }

  function patch(next: Partial<Filters>) {
    setFilters((current) => ({ ...current, ...next }));
  }

  function reset() {
    setQuery("");
    setFilters(EMPTY_FILTERS);
  }

  const authors = page?.authors ?? [];
  const entries = page?.entries ?? [];
  const tabs = TABS.filter((one) => !one.adminOnly || isAdmin);

  if (closed) {
    return (
      <section className="screenStack">
        <header className="screenHeader"><div><h1>Обратная связь</h1></div></header>
        <section className="panel"><div className="emptyState">{closed}</div></section>
      </section>
    );
  }

  return (
    <section className="screenStack">
      <header className="screenHeader">
        <div>
          <h1>Обратная связь</h1>
          <p>Журнал ОС обеих витрин: что отметки сделали с карточкой сразу, что предлагают участники и потребитель
            выпуска, что предлагают агентам и что было раньше.</p>
        </div>
      </header>

      <div className="viewTabs journalTabs" role="tablist" aria-label="Вкладки журнала ОС">
        {tabs.map((one) => {
          const count = page?.counts?.[one.key] ?? 0;
          return (
            <button key={one.key} type="button" role="tab" aria-selected={tab === one.key}
              className={tab === one.key ? "primaryButton" : "ghostButton"} onClick={() => setTab(one.key)}>
              {one.label}{count ? <span className="journalTabCount">{` ${count}`}</span> : null}
            </button>
          );
        })}
      </div>

      <section className="panel" aria-label="Журнал ОС">
        <div className="jobsFilters">
          <label className="field">
            <span>Неделя</span>
            <select value={filters.week} onChange={(event) => patch({ week: event.target.value })}>
              {weeks.map((week) => <option key={week.value || "current"} value={week.value}>{week.label}</option>)}
            </select>
          </label>
          <label className="field">
            <span>Витрина</span>
            <select value={filters.showcase} onChange={(event) => patch({ showcase: event.target.value })}>
              <option value="">Обе</option>
              <option value="business">{SHOWCASE_LABELS.business}</option>
              <option value="technology">{SHOWCASE_LABELS.technology}</option>
            </select>
          </label>
          {has(tab, "agent") ? (
            <label className="field">
              <span>Агент</span>
              <select value={filters.agent} onChange={(event) => patch({ agent: event.target.value })}>
                <option value="">Все</option>
                {Object.entries(AGENT_LABELS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
            </label>
          ) : null}
          <label className="field">
            <span>Карточка</span>
            <input value={query} placeholder="номер или слова заголовка" onChange={(event) => setQuery(event.target.value)} />
          </label>
          {has(tab, "edit") ? (
            <>
              <label className="field">
                <span>Вид правки</span>
                <select value={filters.edit} onChange={(event) => patch({ edit: event.target.value })}>
                  <option value="">Все</option>
                  {Object.entries(EDIT_LABELS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                </select>
              </label>
              <label className="checkboxRow journalUndoneToggle">
                <input type="checkbox" checked={filters.undone} onChange={(event) => patch({ undone: event.target.checked })} />
                <span>Показать отменённые</span>
              </label>
            </>
          ) : null}
          {has(tab, "status") ? (
            <label className="field">
              <span>Статус</span>
              <select value={filters.status} onChange={(event) => patch({ status: event.target.value })}>
                <option value="">Все</option>
                {Object.entries(statusLabels(tab)).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
            </label>
          ) : null}
          {has(tab, "reaction") ? (
            <label className="field">
              <span>Вид отклика</span>
              <select value={filters.reaction} onChange={(event) => patch({ reaction: event.target.value })}>
                <option value="">Все</option>
                {Object.entries(REACTION_LABELS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
            </label>
          ) : null}
          {has(tab, "ruleKind") ? (
            <label className="field">
              <span>Вид предложения</span>
              <select value={filters.ruleKind} onChange={(event) => patch({ ruleKind: event.target.value })}>
                <option value="">Все</option>
                {Object.entries(RULE_KIND_LABELS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
            </label>
          ) : null}
          {has(tab, "verdict") ? (
            <label className="field">
              <span>Итог проверки</span>
              <select value={filters.verdict} onChange={(event) => patch({ verdict: event.target.value })}>
                <option value="">Все</option>
                {Object.entries(VERDICT_LABELS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
            </label>
          ) : null}
          {has(tab, "author") ? (
            <label className="field">
              <span>Автор</span>
              <select value={filters.author} onChange={(event) => patch({ author: event.target.value })}>
                <option value="">Все</option>
                {authors.map((author) => <option key={author} value={author}>{author}</option>)}
              </select>
            </label>
          ) : null}
        </div>
        {tab === "applied" && overview?.marks_warning ? (
          <div className="documentAlert warn" role="alert">{overview.marks_warning}</div>
        ) : null}
        {tab === "consumer" ? (
          <p className="metaText">Отклики карточку не меняют: решите по ним своей отметкой на карточке.</p>
        ) : null}
        {page === null ? <SkeletonList rows={4} label="Загружаем журнал ОС" /> : null}
        {page !== null && entries.length === 0 ? (
          <div className="emptyState">
            <p>{emptyText(page, filters, tab)}</p>
            <button type="button" className="ghostButton compactButton" onClick={reset}>Сбросить фильтры</button>
          </div>
        ) : null}
        {(tab === "rules" ? byAgent(entries) : [{ label: "", entries }]).map((group) => (
          <section key={group.label || "all"} className="journalList"
            aria-label={group.label ? `Агент ${group.label}` : undefined}>
            {group.label ? <h3 className="journalLabel">{group.label}</h3> : null}
            {group.entries.map((entry) => (
              <JournalEntryCard key={entry.key} entry={entry} highlighted={entry.key === highlighted} busy={busy}
                onDecide={decide} onUndo={undo}
                onClose={(one) => void act(() => closeTask(one.id), "Задача выборки закрыта")}
                onRollback={rollbackEntry}
                onLabel={(checkId, labels) => void act(() => labelDiscrepancies(checkId, labels),
                  "Разметка сохранена: итог проверки пересчитан")} />
            ))}
          </section>
        ))}
      </section>

      {tab === "rules" ? <WeeklyListPanel overview={overview} /> : null}

      {tab === "history" ? (
        <>
          <WeekHistoryPanel summary={summary} isAdmin={isAdmin} busy={busy}
            onReturn={(meaningId) => void act(() => returnMeaning(meaningId),
              "Возвращено в предложения: ждёт решения во вкладке «Изменение правил агентов»")} />
          <ExpertRulesPanel rules={rules} busy={busy} onRollback={rollback} />
        </>
      ) : null}
    </section>
  );
}
