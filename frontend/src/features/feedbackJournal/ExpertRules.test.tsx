import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ExpertRulesOverview, JournalCheck, JournalEntry, JournalOverview, WeekSummary } from "../../api/feedbackJournal";
import { FeedbackJournalPage } from "./FeedbackJournalPage";

// Правила эксперта: вкладка «Обратная связь» на подставном API. Недельный список по
// агентам: у группы агента проверка его набора (итог по тесту Макнемара с числами, выборка потока, разметка расхождений)
// и тревоги сторожа решений с «Откатить»; у предложения вид, новый и прежний текст, на скольких карточках и отметках
// стоит, цитаты; только «Согласовать» и «Отклонить»: при «хуже» согласовать нельзя, при «эффект не виден» с причиной
// словами; свёрнутые отклонённые кандидаты и разметок к следующему срезу. «История»: итог недели, отклонённые смыслы с
// «Вернуть в предложения», версии наборов правил с откатом.

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

const WORSE = "Набор правил агента на эталоне хуже: отклоните лишнее, через неделю набор проверится заново";
const REASON = "Эффект не виден: согласовать можно, написав причину словами";

const check: JournalCheck = {
  id: 5, status: "done", mode: "list", rows: 42, toward: 6, away: 1, unchanged: 35, verdict: "better",
  verdict_label: "лучше", p: 0.0625, p_side: "toward", level_pct: 10, min_shifts: 4, toward_total: 6, away_total: 1,
  labeled: { new: 0, old: 0, neither: 0 }, errors: 0, note: null, no_count: false,
  baseline: { accepted: 40, computed: 2 },
  search: null, finished_at: "2026-11-16T07:00:00+00:00", labels: {}, labels_needed: 0,
  samples: [{ signal_id: 610, label: "Пилот робота на НПЗ", field: "technology_maturity", kind: "field",
    expected: "пилот/ОПИ", before: "внедрение", after: "пилот/ОПИ", direction: "toward" }],
  flow: { total: 100, changed: 7, pct: 7, sample_pct: 7, errors: 0,
    moves: [{ before: "брать, технология", after: "не брать", count: 7 }],
    discrepancies: [{ key: "flow:701", signal_id: 701, label: "Пилот Сервис-Альфа по ГРП", before: "брать, технология",
      after: "не брать" }],
    examples: [{ key: "flow:701", signal_id: 701, label: "Пилот Сервис-Альфа по ГРП", before: "брать, технология",
      after: "не брать" }] },
};

const rule: JournalEntry = {
  key: "action:120", kind: "rule_proposal", id: 120, at: "2026-11-16T06:10:00+00:00", author: "Недельное сведение",
  role: null, signal_id: null, signal_title: null, showcase: null, agents: ["card"], status: "pending",
  quote: "PoC это не внедрение", event_ids: [21, 22],
  rule: { agent: "card", agent_label: "«Карточка»", step: "maturity", step_label: "стадия", category: null,
    category_label: null, topic: null, text: "«PoC» не промышленное внедрение." },
  proposed_rule: null, rule_kind: "new", replaced: [], version: null, can_rollback: false, can_decide: true, cards: 3,
  marks: 4, quotes: ["PoC это не внедрение"],
  approval: { verdict: "better", allowed: true, needs_reason: false, labels_needed: 0, hint: null },
  basis: [{ id: 21, author: "expert@example.test", role: "admin", at: null, verdict: "watch_later", reason: null,
    comment: "PoC это не внедрение", corrected_title: null, corrected_thesis: null, duplicate_of_signal_id: null }],
  path: [{ label: "Предложено недельным сведением (срез №4)", at: "2026-11-16T06:10:00+00:00", author: null }],
};

const listCheck: JournalEntry = {
  key: "action:125", kind: "list_check", id: 125, at: "2026-11-16T06:11:00+00:00", author: "Автопроверка", role: null,
  signal_id: null, signal_title: null, showcase: null, agents: ["card"], status: "done", quote: null, event_ids: [],
  set_agent: "card", set_agent_label: "«Карточка»", version: 2, checked_proposals: [120], check,
  path: [],
};

const worse: JournalEntry = {
  ...rule, key: "action:121", id: 121,
  approval: { verdict: "worse", allowed: false, needs_reason: false, labels_needed: 0, hint: WORSE },
};

const unseen: JournalEntry = {
  ...rule, key: "action:126", id: 126,
  approval: { verdict: "unseen", allowed: true, needs_reason: true, labels_needed: 0, hint: REASON },
};

const applied: JournalEntry = {
  ...rule, key: "action:122", id: 122, status: "applied", version: 3, can_decide: false, can_rollback: true,
  approval: null,
  path: [{ label: "Предложено недельным сведением (срез №3)", at: null, author: null },
    { label: "Согласовано", at: "2026-11-10T08:00:00+00:00", author: "expert@example.test" },
    { label: "Применено системой: версия 3 набора правил агента «Карточка»", at: null, author: null }],
};

const summaryCheck: JournalEntry = {
  ...listCheck, key: "action:127", id: 127, agents: ["summary"], set_agent: "summary",
  set_agent_label: "«Суть и перевод»", checked_proposals: [123],
  check: { ...check, id: 7, no_count: true, rows: 1, toward: 0, away: 0, unchanged: 0, verdict: "unseen",
    verdict_label: "эффект не виден", p: null,
    samples: [{ signal_id: 611, label: "Контракт в Омане", field: "summary", expert: "Заказчик: оператор в Омане.",
      before: "Нордвелл получила контракт.", after: "Оператор в Омане заказал бурение у Нордвелл." }],
    flow: { no_count: true, errors: 0, texts: [{ signal_id: 612, label: "Пилот в Кувейте", field: "summary",
      before: "Пилот прошёл успешно.", after: "Оператор в Кувейте завершил пилот." }] } },
};

const setCheck: JournalEntry = {
  key: "action:130", kind: "set_check", id: 130, at: "2026-12-07T06:30:00+00:00", author: "Автопроверка", role: null,
  signal_id: null, signal_title: null, showcase: null, agents: ["dedup"], status: "done", quote: null, event_ids: [],
  set_agent: "dedup", set_agent_label: "«Дедуп»", version: 2,
  check: { ...check, id: 8, mode: "set", rows: 4, toward: 1, away: 0, unchanged: 3, verdict: "unseen",
    verdict_label: "эффект не виден", p: null, samples: [], flow: null },
  path: [{ label: "Проверка набора правил агента «Дедуп» (версия 2) против голой инструкции", at: null, author: null }],
};

const alarm: JournalEntry = {
  key: "action:140", kind: "watch_alarm", id: 140, at: "2026-12-03T06:00:00+00:00", author: "Сторож решений",
  role: null, signal_id: null, signal_title: null, showcase: null, agents: ["otbor"], status: "pending", quote: null,
  event_ids: [], set_agent: "otbor", set_agent_label: "«Отбор»", version: 6,
  shifts: [{ key: "technology", label: "принято «технология»", before: 12.5, after: 3.1, before_count: 50,
    after_count: 6, unit: "%" }],
  windows: { before: 400, after: 190, days: 14 }, result: "Версия 6: принято «технология»: 12,5% → 3,1%",
  status_label: "ждёт решения", can_rollback: true,
  rollback: { agent_label: "«Отбор»", from_version: 6, to_version: 4, versions: [6, 5],
    stops: [{ id: 31, text: "Рядовые этапы не брать." }, { id: 32, text: "Подборки и дайджесты не брать." }],
    returns: [{ id: 30, text: "Подборки новостей не брать." }] },
  path: [],
};

const rules: ExpertRulesOverview = {
  limit: 20, can_rollback: true,
  agents: [
    { agent: "card", label: "«Карточка»", steps: [], version: 3, action_id: 122,
      rules: [{ id: 9, agent: "card", agent_label: "«Карточка»", step: "maturity", step_label: "стадия", category: null,
        category_label: null, topic: null, text: "«PoC» не промышленное внедрение.", approved_by: "expert@example.test",
        approved_at: "2026-11-10T08:00:00+00:00" }],
      history: [{ version: 3, rules: 1, current: true, previous_version: 2, author: "expert@example.test",
        at: "2026-11-10T08:00:00+00:00", action_id: 122 }] },
    { agent: "dedup", label: "«Дедуп»", steps: [], version: 0, action_id: null, rules: [], history: [] },
  ],
};

const removal: JournalEntry = {
  ...rule, key: "action:124", id: 124, agents: ["otbor"], rule_kind: "remove", cards: 3, marks: 3, against: [31, 32, 33],
  quotes: ["Ремонт скважин нужен в выпуске"],
  rule: { ...rule.rule!, agent: "otbor", agent_label: "«Отбор»", step: "decision", step_label: "решение и причина",
    text: "Контракты на ремонт скважин не брать." },
};

const overview: JournalOverview = {
  slices: [], running: false, next_slice_at: "2026-11-23T09:00:00+03:00", month_spend_usd: 1.2, ceiling_usd: 80,
  warning: null, markups_waiting: 7,
  rule_list: { slice_id: 6, at: "2026-11-16T06:10:00+00:00", markups: 12, new_markups: 5, carried: 2,
    rejected: [{ agent: "otbor", agent_label: "«Отбор»", step: "category", step_label: "категория",
      text: "Сделки операторов в бизнес.", reason: "мало оснований", source: "agent", signals: [601] }] },
};

const week: WeekSummary = {
  week: { start: "2026-11-16", end: "2026-11-22" },
  slices: [{ id: 6, status: "done", markups: 12, proposals: 3, rejected: 1, note: null, at: "2026-11-16T06:00:00+00:00" }],
  decisions: { approved: 2, dismissed: 1, carried: 2 },
  meanings: [{ id: 3, rule: { agent: "otbor", agent_label: "«Отбор»", step: "decision", step_label: "решение и причина",
    category: null, category_label: null, topic: null, text: "Подборки новостей не брать." }, rule_kind: "new",
  author: "expert@example.test", at: "2026-11-17T08:00:00+00:00", proposal_id: 99, signals: 3, marks: 3, quote: null,
  returned_at: null, returned_by: null, returned_proposal_id: null, can_return: true }],
};

const fetchMock = vi.fn();

function serve(entries: JournalEntry[], extraRules: Partial<ExpertRulesOverview> = {}) {
  fetchMock.mockImplementation((url: string, init?: RequestInit) => {
    if (url.startsWith("/api/feedback-journal/overview")) return Promise.resolve(json(overview));
    if (url.startsWith("/api/feedback-journal/rules")) return Promise.resolve(json({ ...rules, ...extraRules }));
    if (url.startsWith("/api/feedback-journal/week")) return Promise.resolve(json(week));
    if ((init?.method ?? "GET") === "POST") return Promise.resolve(json({ status: "applied", version: 4 }));
    return Promise.resolve(json({ entries, authors: [] }));
  });
}

function asParticipant(entry: JournalEntry): JournalEntry {
  return { ...entry, can_decide: false, can_rollback: false };
}

// Предложения правил, проверки наборов, тревоги сторожа и наборы правил агентов живут во вкладке «Изменение правил
// агентов».
async function renderJournal(isAdmin: boolean, tab: RegExp = /Изменение правил агентов/) {
  render(<FeedbackJournalPage onUnauthorized={() => undefined} showToast={() => undefined} isAdmin={isAdmin} />);
  fireEvent.click(await screen.findByRole("tab", { name: tab }));
}

function posted(url: string) {
  return fetchMock.mock.calls.filter(([called, init]) => called === url && init?.method === "POST")
    .map(([, init]) => JSON.parse(String(init?.body ?? "{}")));
}

beforeEach(() => {
  vi.stubGlobal("fetch", fetchMock);
  window.history.replaceState(null, "", "/");
});

afterEach(() => {
  vi.unstubAllGlobals();
  fetchMock.mockReset();
});

describe("правила эксперта на вкладке «Обратная связь»", () => {
  it("показывает предложение правила и его основание; участнику без кнопок", async () => {
    serve([asParticipant(rule)], { can_rollback: false });
    await renderJournal(false);

    const row = await screen.findByRole("article", { name: "Предложение правила №120" });
    expect(within(row).getByLabelText("Правило")).toHaveTextContent(
      "Добавить правило для агента «Карточка»: стадия · на 3 карточках, 4 отметках");
    expect(within(row).getByLabelText("Цитаты отметок")).toHaveTextContent("«PoC это не внедрение»");
    expect(within(row).getByText("«PoC» не промышленное внедрение.")).toBeInTheDocument();
    // Основание (отметки людей) свёрнуто под «Обоснование и рекомендации» (ОС v2, разбор строки журнала).
    expect(within(row).queryByLabelText("Основание")).toBeNull();
    fireEvent.click(within(row).getByRole("button", { name: "Обоснование и рекомендации" }));
    expect(within(row).getByLabelText("Основание")).toHaveTextContent("expert@example.test");
    for (const name of ["Согласовать", "Изменить", "Отклонить", "Проверить снова"]) {
      expect(within(row).queryByRole("button", { name })).toBeNull();
    }
    expect(screen.queryByRole("button", { name: /Откатить/ })).toBeNull();
  });

  it("номера отметок не из разметок этой ошибки сведение отбросило, и предложение говорит сколько", async () => {
    serve([{ ...rule, dropped_marks: 2 }]);
    await renderJournal(true);

    const row = await screen.findByRole("article", { name: "Предложение правила №120" });
    expect(within(row).getByLabelText("Правило")).toHaveTextContent(
      "на 3 карточках, 4 отметках; номеров отметок не из разметок этой ошибки отброшено: 2");
  });

  it("у группы агента проверка его набора: итог по Макнемару с числами и выборка потока", async () => {
    serve([listCheck, rule]);
    await renderJournal(true);

    const card = await screen.findByRole("region", { name: "Агент «Карточка»" });
    const set = within(card).getByRole("article", { name: "Проверка набора: недельный список №125" });
    const checked = within(set).getByLabelText("Автопроверка");
    expect(within(checked).getByText("лучше")).toBeInTheDocument();
    expect(checked).toHaveTextContent("к эталону: 6 · от эталона: 1 · без изменений: 35 · строк эталона ОС: 42");
    expect(checked).toHaveTextContent(
      "Перевес к эталону: случайно такой получается с вероятностью 6,3% (итог «лучше» или «хуже» при 10% и меньше)");
    expect(checked).toHaveTextContent("из принятых решений 40, посчитан заново 2");
    const flow = within(set).getByLabelText("Выборка потока");
    expect(flow).toHaveTextContent("Поменяется 7 из 100 решений агента за неделю (7%)");
    expect(flow).toHaveTextContent("брать, технология → не брать: 7");
    expect(within(flow).getByRole("list", { name: "Было и стало в потоке" })).toHaveTextContent(
      "№701 Пилот Сервис-Альфа по ГРП: брать, технология → не брать");
    expect(within(card).getByRole("article", { name: "Предложение правила №120" })).toBeInTheDocument();
  });

  it("при «хуже» «Согласовать» недоступно и подсказка называет, что делать", async () => {
    serve([worse]);
    await renderJournal(true);
    const row = await screen.findByRole("article", { name: "Предложение правила №121" });

    expect(within(row).getByRole("button", { name: "Согласовать" })).toBeDisabled();
    expect(within(row).getByRole("note")).toHaveTextContent(WORSE);
    fireEvent.click(within(row).getByRole("button", { name: "Отклонить" }));
    await waitFor(() => expect(posted("/api/feedback-journal/proposals/121/decision")).toEqual([
      { decision: "dismiss", changes: [] }]));
  });

  it("при «эффект не виден» согласование просит причину словами", async () => {
    serve([unseen]);
    await renderJournal(true);
    const row = await screen.findByRole("article", { name: "Предложение правила №126" });

    expect(within(row).getByRole("note")).toHaveTextContent(REASON);
    fireEvent.click(within(row).getByRole("button", { name: "Согласовать" }));
    expect(posted("/api/feedback-journal/proposals/126/decision")).toEqual([]);
    const send = within(row).getByRole("button", { name: "Согласовать с причиной" });
    expect(send).toBeDisabled();
    fireEvent.change(within(row).getByRole("textbox", { name: "Причина согласования" }),
      { target: { value: "Правило из выпуска эксперта" } });
    fireEvent.click(send);
    await waitFor(() => expect(posted("/api/feedback-journal/proposals/126/decision")).toEqual([
      { decision: "approve", changes: [], reason: "Правило из выпуска эксперта" }]));
  });

  it("большой сдвиг потока: администратор сначала размечает расхождения в три ответа, ответы уходят в тест", async () => {
    const waiting: JournalEntry = { ...listCheck, can_label: true, check: { ...check, verdict: "unseen",
      verdict_label: "эффект не виден", toward: 2, away: 1, toward_total: 2, away_total: 1, p: 0.5, p_side: "toward",
      labels_needed: 1 } };
    const blocked: JournalEntry = { ...rule, approval: { verdict: "unseen", allowed: false, needs_reason: false,
      labels_needed: 1, hint: "Сдвиг потока 7% больше 5%: сначала разметьте расхождения, осталось 1 из 1" } };
    serve([waiting, blocked]);
    await renderJournal(true);

    const set = await screen.findByRole("article", { name: "Проверка набора: недельный список №125" });
    expect(within(set).getByLabelText("Автопроверка")).toHaveTextContent(
      "Перевес к эталону: случайно такой получается с вероятностью 50%");
    const labels = within(set).getByRole("group", { name: "Разметка расхождений" });
    const one = within(labels).getByRole("radiogroup", { name: "№701 Пилот Сервис-Альфа по ГРП" });
    expect(one).toHaveTextContent("№701 Пилот Сервис-Альфа по ГРП: брать, технология → не брать");
    expect(within(one).getAllByRole("radio").map((radio) => radio.closest("label")?.textContent)).toEqual([
      "Верно новое", "Верно прежнее", "Оба неверны"]);
    const save = within(labels).getByRole("button", { name: "Сохранить разметку" });
    expect(save).toBeDisabled();
    fireEvent.click(within(one).getByRole("radio", { name: "Оба неверны" }));
    fireEvent.click(save);
    await waitFor(() => expect(posted("/api/feedback-journal/checks/5/labels")).toEqual([
      { labels: [{ key: "flow:701", answer: "neither" }] }]));
    const row = screen.getByRole("article", { name: "Предложение правила №120" });
    expect(within(row).getByRole("button", { name: "Согласовать" })).toBeDisabled();
  });

  it("тревога сторожа: доли до и после, «Откатить» снимает весь список только после подтверждения", async () => {
    serve([alarm]);
    await renderJournal(true);

    const otbor = await screen.findByRole("region", { name: "Агент «Отбор»" });
    const row = within(otbor).getByRole("article", { name: "Тревога сторожа №140" });
    expect(row).toHaveTextContent("Версия 6: принято «технология»: 12,5% → 3,1%");
    expect(row).toHaveTextContent("Решений за 14 дней до версии: 400, на версии: 190");
    fireEvent.click(within(row).getByRole("button", { name: "Откатить к версии 4" }));
    expect(posted("/api/feedback-journal/alarms/140/rollback")).toHaveLength(0);
    const dialog = within(row).getByRole("alertdialog");
    expect(dialog).toHaveTextContent("Снимутся версии 6, 5: всё согласованное подряд из того же недельного списка.");
    expect(within(dialog).getByRole("list", { name: "Перестанут действовать" })).toHaveTextContent(
      "№31: Рядовые этапы не брать.№32: Подборки и дайджесты не брать.");
    expect(within(dialog).getByRole("list", { name: "Снова будут действовать" })).toHaveTextContent(
      "№30: Подборки новостей не брать.");
    fireEvent.click(within(dialog).getByRole("button", { name: "Откатить к версии 4" }));
    await waitFor(() => expect(posted("/api/feedback-journal/alarms/140/rollback")).toEqual([{ confirm: true }]));
  });

  it("администратор согласует при «лучше» без причины и откатывает версию с подтверждением", async () => {
    serve([rule, applied]);
    await renderJournal(true);
    const pending = await screen.findByRole("article", { name: "Предложение правила №120" });

    expect(within(pending).queryByRole("button", { name: "Изменить" })).toBeNull();
    expect(within(pending).queryByRole("button", { name: "Проверить снова" })).toBeNull();
    fireEvent.click(within(pending).getByRole("button", { name: "Согласовать" }));
    await waitFor(() => expect(posted("/api/feedback-journal/proposals/120/decision")).toEqual([
      { decision: "approve", changes: [] }]));

    const done = screen.getByRole("article", { name: "Предложение правила №122" });
    fireEvent.click(within(done).getByRole("button", { name: "Откатить к версии 2" }));
    expect(posted("/api/feedback-journal/proposals/122/rollback")).toHaveLength(0);
    fireEvent.click(within(within(done).getByRole("alertdialog")).getByRole("button", { name: "Откатить к версии 2" }));
    await waitFor(() => expect(posted("/api/feedback-journal/proposals/122/rollback")).toEqual([{ confirm: true }]));
  });

  it("недельный список по агентам, фильтр вида предложения, «снять» с противоречащими отметками, свёрнутые "
    + "отклонённые кандидаты и разметок к следующему срезу", async () => {
    serve([rule, removal]);
    await renderJournal(true);

    const card = await screen.findByRole("region", { name: "Агент «Карточка»" });
    expect(within(card).getByRole("article", { name: "Предложение правила №120" })).toBeInTheDocument();
    const otbor = screen.getByRole("region", { name: "Агент «Отбор»" });
    const removed = within(otbor).getByRole("article", { name: "Предложение правила №124" });
    expect(within(removed).getByLabelText("Правило")).toHaveTextContent("Снять правило для агента «Отбор»");
    expect(within(removed).getByLabelText("Правило")).toHaveTextContent("Перестанет действовать:");
    expect(within(removed).getByLabelText("Правило")).toHaveTextContent("Противоречат отметки: №31, №32, №33");

    const list = screen.getByRole("region", { name: "Недельный список" });
    expect(list).toHaveTextContent("Разметок к нему: 7");
    expect(list).toHaveTextContent("Список среза №6");
    expect(within(list).queryByLabelText("Отклонённые кандидаты")).not.toBeVisible();
    fireEvent.click(within(list).getByText("Не вошло в список: 1"));
    expect(within(list).getByLabelText("Отклонённые кандидаты")).toHaveTextContent(
      "Сделки операторов в бизнес. · отклонил агент ОС: мало оснований");
    expect(screen.queryByRole("button", { name: "Собрать сейчас" })).toBeNull();

    fireEvent.change(screen.getByRole("combobox", { name: "Вид предложения" }), { target: { value: "remove" } });
    await waitFor(() => expect(fetchMock.mock.calls.some(([url]) => String(url).includes("rule_kind=remove")))
      .toBe(true));
    // Итог проверки набора агента: «нет проверки» тоже вариант.
    const verdict = screen.getByRole("combobox", { name: "Итог проверки" });
    expect(within(verdict).getAllByRole("option").map((option) => option.textContent)).toEqual([
      "Все", "лучше", "хуже", "эффект не виден", "нет проверки"]);
    fireEvent.change(verdict, { target: { value: "worse" } });
    await waitFor(() => expect(fetchMock.mock.calls.some(([url]) => String(url).includes("verdict=worse")))
      .toBe(true));
  });

  it("проверка без замера не выполнена; выборка «поровну по группам» показывает и долю по всему потоку", async () => {
    const failed: JournalEntry = { ...listCheck, check: { ...check, status: "failed", verdict: null,
      verdict_label: null, note: "прогоны не ответили на 3 из 3 строк: замера нет" } };
    const weighted: JournalEntry = { ...listCheck, key: "action:128", id: 128, check: { ...check, id: 9,
      flow: { ...check.flow!, total: 100, changed: 2, sample_pct: 2, pct: 6.8 } } };
    serve([failed, weighted]);
    await renderJournal(true);

    const broken = await screen.findByRole("article", { name: "Проверка набора: недельный список №125" });
    expect(within(broken).getByLabelText("Автопроверка")).toHaveTextContent(
      "Проверка набора не выполнена. Причина: прогоны не ответили на 3 из 3 строк: замера нет.");
    const flow = within(screen.getByRole("article", { name: "Проверка набора: недельный список №128" }))
      .getByLabelText("Выборка потока");
    expect(flow).toHaveTextContent("Поменяется 2 из 100 решений выборки за неделю (2%), по всему потоку недели около 6,8%");
  });

  it("«История»: итог недели, отклонённые смыслы с «Вернуть в предложения», настроек контура нет", async () => {
    serve([]);
    await renderJournal(true, /История/);

    const panel = await screen.findByRole("region", { name: "Итог недели" });
    expect(panel).toHaveTextContent("Согласовано: 2 · отклонено: 1 · перенесено в следующий список: 2");
    expect(panel).toHaveTextContent("Срез №6");
    const meanings = within(panel).getByLabelText("Отклонённые смыслы");
    expect(meanings).toHaveTextContent("«Отбор» · решение и причина: Подборки новостей не брать.");
    fireEvent.click(within(meanings).getByRole("button", { name: "Вернуть в предложения" }));
    await waitFor(() => expect(posted("/api/feedback-journal/meanings/3/return")).toHaveLength(1));
    expect(screen.queryByRole("region", { name: "Настройки контура ОС" })).toBeNull();
    expect(fetchMock.mock.calls.some(([url]) => String(url).includes("/settings"))).toBe(false);
  });

  it("у «Сути и перевода» «было / стало» без числа, ежемесячная проверка набора: итог словами", async () => {
    serve([summaryCheck, setCheck]);
    await renderJournal(false);

    const text = await screen.findByRole("article", { name: "Проверка набора: недельный список №127" });
    const table = within(text).getByRole("table", { name: "Было и стало" });
    expect(table).toHaveTextContent("Заказчик: оператор в Омане.");
    expect(table).toHaveTextContent("Оператор в Омане заказал бурение у Нордвелл.");
    expect(within(text).getByLabelText("Автопроверка")).not.toHaveTextContent("строк эталона ОС");
    expect(within(text).getByLabelText("Выборка потока")).toHaveTextContent("Оператор в Кувейте завершил пилот.");

    const set = screen.getByRole("article", { name: "Проверка набора: раз в месяц №130" });
    expect(set).toHaveTextContent("весь набор правил агента «Дедуп» против голой инструкции");
    expect(within(within(set).getByLabelText("Автопроверка")).getByText("эффект не виден")).toBeInTheDocument();
  });

  it("набор правил агентов в «Истории» виден всем, откатить его к прежней версии может администратор", async () => {
    serve([]);
    await renderJournal(true, /История/);

    const panel = await screen.findByRole("region", { name: "Правила эксперта" });
    const card = within(panel).getByRole("region", { name: "Правила: «Карточка»" });
    expect(card).toHaveTextContent("«Карточка»: версия 3, правил 1");
    expect(card).toHaveTextContent("стадия: «PoC» не промышленное внедрение.");
    expect(panel).toHaveTextContent("Правил нет: «Дедуп».");
    fireEvent.click(within(card).getByRole("button", { name: "Откатить к версии 2" }));
    const dialog = within(card).getByRole("alertdialog");
    expect(dialog).toHaveTextContent("Откатить «Карточка» к версии 2?");
    fireEvent.click(within(dialog).getByRole("button", { name: "Откатить к версии 2" }));
    await waitFor(() => expect(posted("/api/feedback-journal/proposals/122/rollback")).toEqual([{ confirm: true }]));
  });
});
