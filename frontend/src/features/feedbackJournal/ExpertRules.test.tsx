import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ExpertRulesOverview, JournalCheck, JournalEntry, JournalOverview, WeekSummary } from "../../api/feedbackJournal";
import { FeedbackJournalPage } from "./FeedbackJournalPage";

// Правила эксперта (#190, спека #187; ОС v2, недельный список), шов 3: вкладка «Обратная связь» на подставном API.
// Недельный список по агентам: у предложения вид, новый и прежний текст, на скольких карточках и отметках стоит, цитаты,
// итог автопроверки; только «Согласовать» и «Отклонить» (без «Изменить»), согласование с отдельным подтверждением,
// проверка заново; свёрнутые отклонённые кандидаты и разметок к следующему срезу. «История»: итог недели, отклонённые
// смыслы с «Вернуть в предложения», версии наборов правил с откатом.

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

const check: JournalCheck = {
  id: 5, status: "done", mode: "rule", rows: 42, toward: 6, away: 2, unchanged: 34, advice: "согласовать", note: null,
  advises_approval: true, little_data: false, no_count: false, baseline: { accepted: 40, computed: 2 }, search: null,
  finished_at: "2026-11-16T07:00:00+00:00",
  samples: [{ signal_id: 610, label: "Пилот робота на НПЗ", field: "technology_maturity", kind: "field",
    expected: "пилот/ОПИ", before: "внедрение", after: "пилот/ОПИ", direction: "toward" }],
};

const rule: JournalEntry = {
  key: "action:120", kind: "rule_proposal", id: 120, at: "2026-11-16T06:10:00+00:00", author: "Разбор ОС", role: null,
  signal_id: null, signal_title: null, showcase: null, agents: ["card"], status: "pending", quote: "PoC это не внедрение",
  event_ids: [21, 22],
  rule: { agent: "card", agent_label: "«Карточка»", step: "maturity", step_label: "стадия", category: null,
    category_label: null, topic: null, text: "«PoC» не промышленное внедрение." },
  proposed_rule: null, rule_kind: "new", replaced: [], check, confirm_reasons: [], version: null, can_rollback: false,
  can_recheck: true, can_decide: true, cards: 3, marks: 4, quotes: ["PoC это не внедрение"],
  basis: [{ id: 21, author: "expert@example.test", role: "admin", at: null, verdict: "watch_later", reason: null,
    comment: "PoC это не внедрение", corrected_title: null, corrected_thesis: null, duplicate_of_signal_id: null }],
  path: [{ label: "Предложено разбором ОС (срез №4)", at: "2026-11-16T06:10:00+00:00", author: null }],
};

const littleData: JournalEntry = {
  ...rule, key: "action:121", id: 121, confirm_reasons: ["мало данных: 12"],
  check: { ...check, id: 6, rows: 12, toward: 3, away: 0, unchanged: 9, little_data: true, advice: "мало данных: 12",
    advises_approval: false },
};

const applied: JournalEntry = {
  ...rule, key: "action:122", id: 122, status: "applied", version: 3, can_decide: false, can_recheck: false,
  can_rollback: true,
  path: [{ label: "Предложено разбором ОС (срез №3)", at: null, author: null },
    { label: "Согласовано", at: "2026-11-10T08:00:00+00:00", author: "expert@example.test" },
    { label: "Применено системой: версия 3 набора правил агента «Карточка»", at: null, author: null }],
};

const summary: JournalEntry = {
  ...rule, key: "action:123", id: 123, agents: ["summary"],
  rule: { ...rule.rule!, agent: "summary", agent_label: "«Суть и перевод»", step: "summary", step_label: "суть",
    text: "Суть начинай с заказчика работ." },
  check: { ...check, id: 7, no_count: true, rows: 1, toward: 0, away: 0, unchanged: 0,
    advice: "числа нет: сравните «было / стало» с текстом эксперта",
    samples: [{ signal_id: 611, label: "Контракт в Омане", field: "summary", expert: "Заказчик: оператор в Омане.",
      before: "Weatherford получила контракт.", after: "Оператор в Омане заказал бурение у Weatherford." }] },
};

const setCheck: JournalEntry = {
  key: "action:130", kind: "set_check", id: 130, at: "2026-12-07T06:30:00+00:00", author: "Автопроверка", role: null,
  signal_id: null, signal_title: null, showcase: null, agents: ["dedup"], status: "done", quote: null, event_ids: [],
  set_agent: "dedup", set_agent_label: "«Дедуп»", version: 2,
  check: { ...check, id: 8, mode: "set", rows: 4, toward: 1, away: 0, unchanged: 3, little_data: true,
    advice: "мало данных: 4", samples: [] },
  path: [{ label: "Проверка набора правил агента «Дедуп» (версия 2) против голой инструкции", at: null, author: null }],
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
  return { ...entry, can_decide: false, can_rollback: false, can_recheck: false };
}

// Предложения правил, проверки наборов и наборы правил агентов живут во вкладке «Изменение правил агентов» (ОС v2).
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
  it("показывает предложение правила, его основание и итог автопроверки; участнику без кнопок", async () => {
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
    const checked = within(row).getByLabelText("Автопроверка");
    expect(checked).toHaveTextContent("согласовать");
    expect(checked).toHaveTextContent("Строк эталона ОС: 42 · к эталону: 6 · от эталона: 2 · без изменений: 34");
    expect(checked).toHaveTextContent("из принятых решений 40, посчитан заново 2");
    const moved = within(row).getByRole("table", { name: "Решения, которые сдвинулись" });
    expect(within(moved).getByText("к эталону")).toBeInTheDocument();
    for (const name of ["Согласовать", "Изменить", "Отклонить", "Проверить снова"]) {
      expect(within(row).queryByRole("button", { name })).toBeNull();
    }
    expect(screen.queryByRole("button", { name: /Откатить/ })).toBeNull();
  });

  it("согласование с «мало данных» идёт через отдельное подтверждение", async () => {
    serve([littleData]);
    await renderJournal(true);
    const row = await screen.findByRole("article", { name: "Предложение правила №121" });

    fireEvent.click(within(row).getByRole("button", { name: "Согласовать" }));
    expect(within(row).getByRole("alert")).toHaveTextContent("Нужно отдельное подтверждение: мало данных: 12.");
    expect(posted("/api/feedback-journal/proposals/121/decision")).toEqual([]);
    fireEvent.click(within(row).getByRole("button", { name: "Подтверждаю, согласовать" }));

    await waitFor(() => expect(posted("/api/feedback-journal/proposals/121/decision")).toEqual([
      { decision: "approve", changes: [], confirm: true }]));
  });

  it("администратор согласует или отклоняет без «Изменить», проверяет заново и откатывает версию", async () => {
    serve([rule, applied]);
    await renderJournal(true);
    const pending = await screen.findByRole("article", { name: "Предложение правила №120" });

    expect(within(pending).queryByRole("button", { name: "Изменить" })).toBeNull();
    fireEvent.click(within(pending).getByRole("button", { name: "Согласовать" }));
    await waitFor(() => expect(posted("/api/feedback-journal/proposals/120/decision")).toEqual([
      { decision: "approve", changes: [] }]));
    fireEvent.click(within(pending).getByRole("button", { name: "Отклонить" }));
    await waitFor(() => expect(posted("/api/feedback-journal/proposals/120/decision")).toContainEqual(
      { decision: "dismiss", changes: [] }));

    fireEvent.click(within(pending).getByRole("button", { name: "Проверить снова" }));
    await waitFor(() => expect(posted("/api/feedback-journal/proposals/120/check")).toHaveLength(1));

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

  it("у «Сути и перевода» «было / стало» рядом с текстом эксперта, проверка набора: итог строкой", async () => {
    serve([summary, setCheck]);
    await renderJournal(false);

    const text = await screen.findByRole("article", { name: "Предложение правила №123" });
    const table = within(text).getByRole("table", { name: "Было и стало" });
    expect(table).toHaveTextContent("Заказчик: оператор в Омане.");
    expect(table).toHaveTextContent("Weatherford получила контракт.");
    expect(table).toHaveTextContent("Оператор в Омане заказал бурение у Weatherford.");
    expect(within(text).getByLabelText("Автопроверка")).not.toHaveTextContent("Строк эталона ОС");

    const set = screen.getByRole("article", { name: "Проверка набора правил №130" });
    expect(set).toHaveTextContent("весь набор правил агента «Дедуп» против голой инструкции");
    expect(within(set).getByLabelText("Автопроверка")).toHaveTextContent("мало данных: 4");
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
