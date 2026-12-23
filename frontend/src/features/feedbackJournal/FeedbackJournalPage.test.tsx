import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { JournalEntry, JournalOverview } from "../../api/feedbackJournal";
import { FeedbackJournalPage } from "./FeedbackJournalPage";

// Вкладка «Обратная связь» (#189; ОС v2), шов 3: экран на подставном API. Журнал из вкладок: «Применено
// автоматически» (что отметки администратора сделали с карточкой сразу, с отменой), «Изменение правил агентов» и
// «История». Строка начинается с заголовка карточки ссылкой в витрину, под ним мета, одна строка итога, подробности
// свёрнуты. Кнопки решений, отмены и настройки только у администратора.

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

const WEEK = { start: "2026-11-23", end: "2026-11-29" };

const removal: JournalEntry = {
  key: "action:31", kind: "immediate", tab: "applied", id: 31, at: "2026-11-24T09:00:00+00:00",
  author: "expert@example.test", role: "admin", role_label: "администратор", signal_id: 501,
  signal_title: "Контракт на бурение 40 скважин", showcase: "business", agents: ["otbor"], event_id: 11,
  verdict: "reject", status: "applied", status_label: "применено", result: "Убрано (шум)",
  changes: [{ change: 0, field: "removed", text: "Убрано (шум)", undone: false, undo_label: "Вернуть в витрину" }],
  refused: [], pending: [], undo: [{ change: 0, label: "Вернуть в витрину" }], action_id: 31, can_undo: true,
  details: { reason: "Рядовой контракт без новой ценности", comment: "Такие контракты не брать" }, path: [],
};

const glue: JournalEntry = {
  ...removal, key: "action:32", id: 32, signal_id: 502, signal_title: "Пилот роботизированной буровой",
  showcase: "technology", agents: ["dedup"], verdict: "merge_duplicate", result: "Склеено: №503 → №502",
  changes: [{ change: 0, field: "duplicate_of", text: "Склеено: №503 → №502", undone: false,
    undo_label: "Отменить склейку" }],
  undo: [{ change: 0, label: "Отменить склейку" }], details: {},
};

const fitted: JournalEntry = {
  ...removal, key: "action:33", id: 33, signal_id: 504, signal_title: "Сервисная компания взяла контракт",
  agents: ["summary"], verdict: "approved", result: "Заголовок подогнан",
  changes: [{ change: 0, field: "correction", text: "Заголовок подогнан", undone: false,
    undo_label: "Вернуть текст модели",
    layers: { title: { human: "Сервисная компания взяла крупный контракт на бурение", fitted: "Контракт на бурение",
      before: "Сервисная компания взяла контракт" } } }],
  undo: [{ change: 0, label: "Вернуть текст модели" }], details: {},
};

const waiting: JournalEntry = {
  ...removal, key: "action:34", id: 34, signal_id: 505, signal_title: "Карточка ждёт агента", verdict: "overrated",
  status: "pending", status_label: "ждёт агента", result: "Ждёт: пересчёт баллов «Карточкой»", changes: [],
  pending: [{ part: "scores", label: "пересчёт баллов «Карточкой»" }], undo: [], can_undo: false, details: {},
};

const refusedEntry: JournalEntry = {
  ...removal, key: "action:35", id: 35, signal_id: 506, signal_title: "Карточка выпуска", status: "refused",
  status_label: "не применено", result: "Не применено: Регион: карточка в выпуске закрытого месяца",
  changes: [], undo: [], can_undo: false,
  refused: [{ field: "region", label: "Регион", reason: "карточка в выпуске закрытого месяца" }], details: {},
};

const ruleApplied: JournalEntry = {
  key: "action:77", kind: "rule_proposal", id: 77, at: "2026-11-24T06:10:00+00:00", author: "Разбор ОС", role: null,
  signal_id: null, signal_title: null, showcase: null, agents: ["otbor"], status: "applied", status_label: "применено",
  result: "Подборки и страницы разделов: не брать",
  rule: { agent: "otbor", agent_label: "«Отбор»", step: "decision", step_label: "Решение", category: null,
    category_label: null, topic: null, text: "Подборки и страницы разделов: не брать" },
  rule_kind: "new", replaced: [], check: null, approval: null, version: 8, basis: [], path: [],
  can_decide: false, can_rollback: true,
  rollback: { agent_label: "«Отбор»", from_version: 8, to_version: 5,
    stops: [{ id: 17, text: "Рядовые работы: не брать" }, { id: 18, text: "Подборки: не брать" }] },
};

const oldProposal: JournalEntry = {
  key: "action:78", kind: "signal_proposal", id: 78, at: "2026-11-24T06:10:00+00:00", author: "Разбор ОС", role: null,
  signal_id: 602, signal_title: "Пилот на месторождении", showcase: "technology", agents: ["card"], status: "applied",
  status_label: "применено", result: "Стадия (зрелость): прототип → пилот/ОПИ", quote: "уже пилот у оператора",
  event_ids: [12],
  changes: [{ field: "technology_maturity", label: "Стадия (зрелость)", value: { technology_maturity: "пилот/ОПИ" },
    shown: "пилот/ОПИ", previous: "прототип", quote: "уже пилот у оператора", event_ids: [12] }],
  basis: [], can_undo: true, path: [],
};

const participantEdit: JournalEntry = {
  key: "action:41", kind: "participant_edit", tab: "proposed", id: 41, at: "2026-11-25T09:00:00+00:00",
  author: "colleague@example.test", role: "user", role_label: "участник", signal_id: 501,
  signal_title: "Контракт на бурение 40 скважин", showcase: "business", agents: ["otbor", "card", "summary"],
  event_id: 21, verdict: "reject", status: "pending", status_label: "ждёт администратора",
  result: "Убрать (шум); Регион: Россия → Европа и ещё 1",
  changes: [
    { field: "removed", label: "Убрать в «Убрано людьми»", text: "Убрать (шум)", admin_changed: false },
    { field: "region", label: "Регион", previous: "Россия", shown: "Европа", text: "Регион: Россия → Европа",
      admin_changed: true },
    { field: "summary", label: "Суть", previous: "Суть модели.", shown: "Суть в словах участника.",
      text: "Суть: Суть в словах участника.", admin_changed: false },
  ],
  refused: [], details: { reason: "Рядовой контракт", comment: "Таких много" }, path: [], can_decide: true,
};

const consumerRow: JournalEntry = {
  key: "reactions:502", kind: "consumer_reactions", tab: "consumer", id: 502, at: "2026-11-26T09:00:00+00:00",
  author: null, role: null, role_label: "сотрудник потребителя", signal_id: 502,
  signal_title: "Пилот роботизированной буровой", showcase: "technology", agents: [], status: "info",
  status_label: "к сведению", result: "Не про нефтесервис: 1 · Мало фактов: 1",
  reactions: [{ id: 7, role: "сотрудник потребителя", reaction: "Мало фактов", day: "2026-11-26", signal_id: 502 },
    { id: 8, role: "сотрудник потребителя", reaction: "Не про нефтесервис", day: "2026-11-26", signal_id: 502 }],
  path: [], can_decide: false,
};

const overview: JournalOverview = {
  slices: [], running: false, next_slice_at: "2026-11-30T09:00:00+03:00", month_spend_usd: 0.42, ceiling_usd: 50,
  warning: null, marks_warning: null, markups_waiting: 0, rule_list: null,
};

const fetchMock = vi.fn();
const toast = vi.fn();

type Tabs = Partial<Record<"applied" | "proposed" | "consumer" | "rules" | "history", JournalEntry[]>>;

function serveJournal(tabs: Tabs, extra: Partial<JournalOverview> = {}, rules = 0, proposed = 0) {
  fetchMock.mockImplementation((url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    if (url.startsWith("/api/feedback-journal/overview")) return Promise.resolve(json({ ...overview, ...extra }));
    if (url.startsWith("/api/feedback-journal/rules")) {
      return Promise.resolve(json({ agents: [], limit: 20, can_rollback: true }));
    }
    if (url.startsWith("/api/feedback-journal/week")) {
      return Promise.resolve(json({ week: null, slices: [], decisions: { approved: 0, dismissed: 0, carried: 0 },
        meanings: [] }));
    }
    if (url.includes("/undo")) {
      return Promise.resolve(json({ status: "undone", undone: 1, failed: null,
        consequence: "Карточки разделены, «Дедуп» запомнил, что это разные события" }));
    }
    if (method === "POST") return Promise.resolve(json({ status: "applied" }));
    const params = new URLSearchParams(url.split("?")[1]);
    const tab = (params.get("tab") ?? "applied") as keyof Tabs;
    return Promise.resolve(json({ entries: tabs[tab] ?? [], authors: ["expert@example.test"], counts: { rules, proposed },
      week: params.get("week") === "all" ? null : WEEK }));
  });
}

function renderJournal(isAdmin: boolean) {
  render(<FeedbackJournalPage onUnauthorized={() => undefined} showToast={toast} isAdmin={isAdmin} />);
}

function journalCalls(): Array<Record<string, string>> {
  return fetchMock.mock.calls.map(([url]) => String(url))
    .filter((url) => url.startsWith("/api/feedback-journal?"))
    .map((url) => Object.fromEntries(new URLSearchParams(url.split("?")[1])));
}

beforeEach(() => {
  vi.stubGlobal("fetch", fetchMock);
  window.history.replaceState(null, "", "/");
  toast.mockReset();
});

afterEach(() => {
  vi.unstubAllGlobals();
  fetchMock.mockReset();
});

describe("журнал ОС из вкладок (ОС v2)", () => {
  it("открывается вкладкой «Применено автоматически»: заголовок карточки ссылкой, мета, строка итога, подробности свёрнуты",
    async () => {
      serveJournal({ applied: [removal] });
      renderJournal(true);

      const tabs = screen.getByRole("tablist", { name: "Вкладки журнала ОС" });
      expect(within(tabs).getAllByRole("tab").map((tab) => tab.textContent)).toEqual([
        "Применено автоматически", "Предложено пользователями", "Предложено потребителями (RAG)",
        "Изменение правил агентов", "История"]);
      expect(within(tabs).getByRole("tab", { name: "Применено автоматически" })).toHaveAttribute("aria-selected", "true");
      const row = await screen.findByRole("article", { name: "Контракт на бурение 40 скважин" });
      expect(within(row).getByRole("heading", { level: 3 })).toHaveTextContent("Контракт на бурение 40 скважин");
      expect(within(row).getByRole("link", { name: "Контракт на бурение 40 скважин" }))
        .toHaveAttribute("href", "?screen=business-feed&q=%23501");
      expect(within(row).getByText(/администратор expert@example\.test · Бизнес-лента/)).toBeInTheDocument();
      expect(within(row).getByText("применено")).toBeInTheDocument();
      expect(within(row).getByLabelText("Итог")).toHaveTextContent("Низкая ценность / шум Убрано (шум)");
      const more = within(row).getByRole("button", { name: "Обоснование и рекомендации" });
      expect(more).toHaveAttribute("aria-expanded", "false");
      expect(within(row).getByLabelText("Превью")).toHaveTextContent("Рядовой контракт без новой ценности");
      fireEvent.click(more);
      expect(within(row).getByText("Такие контракты не брать")).toBeInTheDocument();
      expect(journalCalls()[0]).toMatchObject({ tab: "applied" });
    });

  it("кнопка отмены называет, что вернётся, шлёт номер изменения, а итог отмены называет последствие", async () => {
    serveJournal({ applied: [glue, fitted] });
    renderJournal(true);

    const row = await screen.findByRole("article", { name: "Пилот роботизированной буровой" });
    fireEvent.click(within(row).getByRole("button", { name: "Отменить склейку" }));

    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith("/api/feedback-journal/actions/32/undo",
      expect.objectContaining({ method: "POST", body: JSON.stringify({ change: 0 }) })));
    await waitFor(() => expect(toast).toHaveBeenCalledWith(
      "Отменено: Карточки разделены, «Дедуп» запомнил, что это разные события", "default"));
    const text = screen.getByRole("article", { name: "Сервисная компания взяла контракт" });
    fireEvent.click(within(text).getByRole("button", { name: "Обоснование и рекомендации" }));
    expect(within(text).getByLabelText("Заголовок: три слоя")).toHaveTextContent(
      "Текст человека: Сервисная компания взяла крупный контракт на бурение" +
      "Итог подгонки: Контракт на бурение" + "Текст до подгонки: Сервисная компания взяла контракт");
    expect(within(text).getByRole("button", { name: "Вернуть текст модели" })).toBeInTheDocument();
  });

  it("статус говорит, что произошло: ждёт агента, не применено с причиной; у участника кнопок нет", async () => {
    serveJournal({ applied: [waiting, refusedEntry].map((one) => ({ ...one, undo: [], can_undo: false })) });
    renderJournal(false);

    const pending = await screen.findByRole("article", { name: "Карточка ждёт агента" });
    expect(within(pending).getByText("ждёт агента")).toBeInTheDocument();
    expect(within(pending).getByLabelText("Итог")).toHaveTextContent("Ждёт: пересчёт баллов «Карточкой»");
    const refused = screen.getByRole("article", { name: "Карточка выпуска" });
    expect(within(refused).getByText("не применено")).toBeInTheDocument();
    expect(within(refused).getByText(/карточка в выпуске закрытого месяца/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Вернуть|Отменить/ })).toBeNull();
  });

  it("общие фильтры: неделя, витрина, агент, карточка; у вкладки вид правки и «показать отменённые»", async () => {
    serveJournal({ applied: [removal] });
    renderJournal(true);
    await screen.findByRole("article", { name: "Контракт на бурение 40 скважин" });

    fireEvent.change(screen.getByRole("combobox", { name: "Неделя" }), { target: { value: "all" } });
    fireEvent.change(screen.getByRole("combobox", { name: "Витрина" }), { target: { value: "business" } });
    fireEvent.change(screen.getByRole("combobox", { name: "Агент" }), { target: { value: "otbor" } });
    fireEvent.change(screen.getByRole("textbox", { name: "Карточка" }), { target: { value: "контракт" } });
    fireEvent.change(screen.getByRole("combobox", { name: "Вид правки" }), { target: { value: "removal" } });
    fireEvent.click(screen.getByRole("checkbox", { name: "Показать отменённые" }));

    await waitFor(() => expect(journalCalls().slice(-1)[0]).toMatchObject({
      tab: "applied", week: "all", showcase: "business", agent: "otbor", q: "контракт", edit: "removal",
      undone: "true" }));
  });

  it("пустой результат называет неделю и фильтры и даёт «Сбросить фильтры»", async () => {
    serveJournal({ applied: [] });
    renderJournal(true);
    fireEvent.change(await screen.findByRole("combobox", { name: "Витрина" }), { target: { value: "business" } });
    fireEvent.change(screen.getByRole("combobox", { name: "Агент" }), { target: { value: "scores" } });

    expect(await screen.findByText("За неделю с 23.11 по 29.11 по фильтрам «Бизнес-лента», «Баллы» ничего нет."))
      .toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Сбросить фильтры" }));

    await waitFor(() => expect(journalCalls().slice(-1)[0]).not.toHaveProperty("showcase"));
    expect(journalCalls().slice(-1)[0]).not.toHaveProperty("agent");
  });

  it("вкладка «Изменение правил агентов» с числом ждущих; откат требует подтверждения с версией и правилами", async () => {
    serveJournal({ rules: [ruleApplied] }, {}, 2);
    renderJournal(true);

    const tab = await screen.findByRole("tab", { name: "Изменение правил агентов 2" });
    fireEvent.click(tab);
    const row = await screen.findByRole("article", { name: "Предложение правила №77" });
    const rollback = within(row).getByRole("button", { name: "Откатить к версии 5" });
    expect(rollback).toHaveClass("dangerButton");
    fireEvent.click(rollback);

    const dialog = within(row).getByRole("alertdialog");
    expect(dialog).toHaveTextContent("Откатить «Отбор» к версии 5? Правила №17, №18 перестанут действовать для новых "
      + "решений, вернуть их можно только новым предложением.");
    expect(fetchMock).not.toHaveBeenCalledWith(expect.stringContaining("/rollback"), expect.anything());
    fireEvent.click(within(dialog).getByRole("button", { name: "Откатить к версии 5" }));

    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith("/api/feedback-journal/proposals/77/rollback",
      expect.objectContaining({ method: "POST", body: JSON.stringify({ confirm: true }) })));
    expect(journalCalls().slice(-1)[0]).toMatchObject({ tab: "rules" });
  });

  it("строка, открытая со значка карточки, отмечена словами и лежит во вкладке «Предложено пользователями»",
    async () => {
      window.history.replaceState(null, "", "/?screen=feedback-journal&tab=proposed&signal=501&action=41");
      serveJournal({ proposed: [participantEdit] }, {}, 0, 1);
      renderJournal(true);

      const row = await screen.findByRole("article", { name: "Контракт на бурение 40 скважин" });
      expect(screen.getByRole("tab", { name: "Предложено пользователями 1" })).toHaveAttribute("aria-selected", "true");
      expect(row).toHaveAttribute("aria-current", "true");
      expect(within(row).getByText("Открыто с карточки №501")).toBeInTheDocument();
      // Правка прошлых недель (ждёт 30 дней) видна: строку с карточки ищем по всем неделям.
      expect(journalCalls()[0]).toMatchObject({ tab: "proposed", q: "501", week: "all" });
    });

  it("прежнее предложение разбора ОС в «Истории» видно и отменяется, но больше не решается", async () => {
    serveJournal({ history: [oldProposal] });
    renderJournal(true);
    fireEvent.click(screen.getByRole("tab", { name: "История" }));

    const row = await screen.findByRole("article", { name: "Пилот на месторождении" });
    expect(within(row).getByText("применено")).toBeInTheDocument();
    expect(within(row).getByLabelText("Итог")).toHaveTextContent("Стадия (зрелость): прототип → пилот/ОПИ");
    for (const name of ["Согласовать", "Изменить", "Отклонить"]) {
      expect(within(row).queryByRole("button", { name })).toBeNull();
    }
    fireEvent.click(within(row).getByRole("button", { name: "Отменить" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith("/api/feedback-journal/actions/78/undo",
      expect.objectContaining({ method: "POST" })));
  });

  it("предупреждение предохранителя задач по отметкам видит администратор", async () => {
    serveJournal({ applied: [] }, { marks_warning: "Предохранитель задач по отметкам: за сутки 500 из 500." });
    renderJournal(true);

    expect(await screen.findByRole("alert")).toHaveTextContent("Предохранитель задач по отметкам");
  });
});

describe("правки участников и отклики потребителя (ОС v2)", () => {
  it("«Предложено пользователями»: кто и что предлагает рядом с картой, пометка «поле уже менял администратор», "
    + "«Принять» и «Отклонить» у администратора", async () => {
    serveJournal({ proposed: [participantEdit] }, {}, 0, 1);
    renderJournal(true);
    fireEvent.click(await screen.findByRole("tab", { name: "Предложено пользователями 1" }));

    const row = await screen.findByRole("article", { name: "Контракт на бурение 40 скважин" });
    expect(within(row).getByRole("link", { name: "Контракт на бурение 40 скважин" }))
      .toHaveAttribute("href", "?screen=business-feed&q=%23501");
    expect(within(row).getByText(/участник colleague@example\.test · Бизнес-лента · отметка №21/)).toBeInTheDocument();
    expect(within(row).getByText("ждёт администратора")).toBeInTheDocument();
    expect(within(row).getByLabelText("Итог")).toHaveTextContent("Убрать (шум); Регион: Россия → Европа и ещё 1");
    expect(within(row).getByText("Поле уже менял администратор: Регион")).toBeInTheDocument();
    fireEvent.click(within(row).getByRole("button", { name: "Обоснование и рекомендации" }));
    const summary = within(row).getByLabelText("Суть: сейчас и предлагает");
    expect(summary).toHaveTextContent("Сейчас: Суть модели.Предлагает: Суть в словах участника.");
    expect(within(row).getByText("Рядовой контракт")).toBeInTheDocument();
    expect(within(row).queryByRole("button", { name: "Изменить" })).toBeNull();

    fireEvent.click(within(row).getByRole("button", { name: "Принять" }));

    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith("/api/feedback-journal/proposals/41/decision",
      expect.objectContaining({ method: "POST", body: JSON.stringify({ decision: "approve" }) })));
    await waitFor(() => expect(toast).toHaveBeenCalledWith(
      "Принято: правка применена, изменения в «Применено автоматически»", "default"));
    expect(journalCalls().slice(-1)[0]).toMatchObject({ tab: "proposed" });
  });

  it("фильтры статуса и автора у правок участников; у участника кнопок решения нет", async () => {
    serveJournal({ proposed: [{ ...participantEdit, can_decide: false }] });
    renderJournal(false);
    fireEvent.click(await screen.findByRole("tab", { name: "Предложено пользователями" }));
    const row = await screen.findByRole("article", { name: "Контракт на бурение 40 скважин" });
    expect(within(row).queryByRole("button", { name: /Принять|Отклонить/ })).toBeNull();
    // Отклики потребителя участнику не показываются: вкладки нет.
    expect(screen.queryByRole("tab", { name: "Предложено потребителями (RAG)" })).toBeNull();

    fireEvent.change(screen.getByRole("combobox", { name: "Статус" }), { target: { value: "dismissed" } });
    fireEvent.change(screen.getByRole("combobox", { name: "Автор" }), { target: { value: "expert@example.test" } });

    await waitFor(() => expect(journalCalls().slice(-1)[0]).toMatchObject({
      tab: "proposed", status: "dismissed", author: "expert@example.test" }));
    const statuses = within(screen.getByRole("combobox", { name: "Статус" })).getAllByRole("option")
      .map((option) => option.textContent);
    expect(statuses).toEqual(["Все", "ждёт администратора", "принято", "отклонено", "устарело"]);
  });

  it("«Предложено потребителями (RAG)»: строка на карточку «к сведению» без кнопок, фильтр вида отклика", async () => {
    serveJournal({ consumer: [consumerRow] });
    renderJournal(true);
    fireEvent.click(await screen.findByRole("tab", { name: "Предложено потребителями (RAG)" }));

    const row = await screen.findByRole("article", { name: "Пилот роботизированной буровой" });
    expect(within(row).getByText("к сведению")).toBeInTheDocument();
    expect(within(row).getByLabelText("Итог")).toHaveTextContent("Не про нефтесервис: 1 · Мало фактов: 1");
    expect(within(row).queryAllByRole("button", { name: /Принять|Отклонить|Согласовать/ })).toEqual([]);
    expect(screen.getByText(/Отклики карточку не меняют/)).toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "Агент" })).toBeNull();
    fireEvent.click(within(row).getByRole("button", { name: "Обоснование и рекомендации" }));
    expect(within(row).getByLabelText("Отклики потребителя")).toHaveTextContent("Мало фактов");

    fireEvent.change(screen.getByRole("combobox", { name: "Вид отклика" }), { target: { value: "not_oilfield" } });

    await waitFor(() => expect(journalCalls().slice(-1)[0]).toMatchObject({ tab: "consumer", reaction: "not_oilfield" }));
  });

  it("принятая правка участника в «Применено автоматически» называет, чья она", async () => {
    serveJournal({ applied: [{ ...removal, accepted_from: { edit_id: 41, author: "colleague@example.test" } }] });
    renderJournal(true);

    const row = await screen.findByRole("article", { name: "Контракт на бурение 40 скважин" });
    expect(within(row).getByText("Принята правка участника colleague@example.test")).toBeInTheDocument();
  });
});
