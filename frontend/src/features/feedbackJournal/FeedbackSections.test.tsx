import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Applied, AppliedRow, CardChange } from "../../api/feedbackJournal";
import { alarm, feedbackServer, json, libraryRule } from "./feedbackTestServer";
import { FeedbackJournalPage } from "./FeedbackJournalPage";

const toast = vi.fn();

async function open(server: ReturnType<typeof feedbackServer>, section: string) {
  window.history.replaceState(null, "", "/?screen=feedback-journal");
  vi.stubGlobal("fetch", server.fetchMock);
  vi.stubGlobal("scrollBy", vi.fn());
  render(<FeedbackJournalPage onUnauthorized={() => undefined} showToast={toast} />);
  fireEvent.click(await screen.findByRole("tab", { name: new RegExp(section) }));
}

const asked = (server: ReturnType<typeof feedbackServer>, path: string) =>
  server.fetchMock.mock.calls.map(([url]) => String(url)).filter((url) => url.startsWith(`/api/feedback-journal/${path}`));

beforeEach(() => toast.mockReset());
afterEach(() => vi.unstubAllGlobals());

const change = (fields: Partial<CardChange>): CardChange => ({ change: 0, group: "field", label: "Регион", before: "Россия", after: "Европа",
  note: null, texts: [], quote: null, undone: false, can_undo: true, can_redo: false, ...fields });
const row = (id: number, title: string, fields: Partial<AppliedRow>): AppliedRow => ({ id, at: "2026-12-22T09:00:00+00:00", signal_id: 500 + id,
  signal_title: title, showcase: "business", participant: false, mark: 11, reason: null, comment: null, changes: [], refused: [], pending: [], ...fields });
const applied: Applied = {
  week: "2026-12-21", weeks: [{ start: "2026-12-21", changes: 4 }, { start: "2026-11-30", changes: 2 }],
  rows: [
    row(1, "Контракт на бурение", { changes: [change({ group: "text", label: "Заголовок", before: null, after: null,
      texts: [{ label: "Заголовок", before: "Компания взяла контракт", after: "Компания взяла контракт на 40 скважин" }] })] }),
    row(2, "Работы в Норвегии", { participant: true, reason: "Работы идут в Норвегии.", changes: [change({})] }),
    row(3, "Семинар по бурению", { reason: "Реклама семинара.",
      changes: [change({ group: "removed", label: "Убрано из лент", before: null, after: null, note: "шум" })] }),
    row(4, "Пилот буровой", { showcase: "technology",
      refused: [{ field: "title", label: "Заголовок", reason: "числа 55 нет ни в публикации, ни в тексте эксперта" }] }),
  ],
};

describe("«Уже применено»", () => {
  it("показывает было и стало с выделенными словами, первым то, что не применилось", async () => {
    await open(feedbackServer({ applied }), "Уже применено");

    const groups = await screen.findAllByRole("region", { name: /Не применилось|Заголовки и суть|Поля карточки|Убрано из лент/ });
    expect(groups.map((one) => one.getAttribute("aria-label"))).toEqual(["Не применилось", "Заголовки и суть", "Поля карточки", "Убрано из лент"]);
    expect(groups[0]).toHaveTextContent("Заголовок остался прежним. Числа 55 нет ни в публикации, ни в тексте эксперта");
    expect(within(groups[1]).getByText("на 40 скважин", { selector: "ins" })).toBeInTheDocument();
    expect(groups[2]).toHaveTextContent("РоссияЕвропа");
    expect(groups[2]).toHaveTextContent("№502, 22 декабря, правка участника");
    expect(groups[3]).toHaveTextContent("Реклама семинара.");
    expect(screen.getByRole("region", { name: "Статистика раздела" })).toHaveTextContent("Неделя 21-27 декабря");
  });

  it("отменённое изменение можно применить снова", async () => {
    const server = feedbackServer({ applied });
    await open(server, "Уже применено");
    const fields = await screen.findByRole("region", { name: "Поля карточки" });
    const undone = change({ undone: true, can_undo: false, can_redo: true });
    server.state.applied = { ...applied, rows: applied.rows.map((one) => (one.id === 2 ? { ...one, changes: [undone] } : one)) };

    fireEvent.click(within(fields).getByRole("button", { name: "Вернуть прежнее" }));

    fireEvent.click(await within(fields).findByRole("button", { name: "Применить снова" }));
    await waitFor(() => expect(server.posts).toEqual([{ path: "actions/2/undo", body: { change: 0 } }, { path: "actions/2/redo", body: { change: 0 } }]));
  });

  it("быстрая смена недели: ответ на прежнюю пришёл позже и новую не перезаписывает", async () => {
    const server = feedbackServer({ applied });
    await open(server, "Уже применено");
    const weeks = await screen.findByRole("combobox", { name: "Неделя" });
    const serve = server.fetchMock.getMockImplementation()!;
    let answer: (response: Response) => void = () => undefined;
    // Ответ на 30 ноября держим, на 21 декабря отдаём сразу.
    server.fetchMock.mockImplementation((input, init) => (String(input).includes("week=2026-11-30")
      ? new Promise<Response>((resolve) => { answer = resolve; }) : serve(input, init)));
    fireEvent.change(weeks, { target: { value: "2026-11-30" } });
    await waitFor(() => expect(asked(server, "applied")).toContain("/api/feedback-journal/applied?week=2026-11-30"));
    fireEvent.change(weeks, { target: { value: "2026-12-21" } });
    await waitFor(() => expect(asked(server, "applied")).toContain("/api/feedback-journal/applied?week=2026-12-21"));

    const stale = row(9, "Чужая неделя", { changes: [change({})] });
    await act(async () => { answer(json({ ...applied, week: "2026-11-30", rows: [stale] })); });

    expect(screen.queryByText("Чужая неделя")).not.toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Статистика раздела" })).toHaveTextContent("Неделя 21-27 декабря");
  });

  it("поиск очистили: снова неделя, а пока ответа нет, на экране найденное под своими словами", async () => {
    const server = feedbackServer({ applied });
    await open(server, "Уже применено");
    const search = await screen.findByRole("textbox", { name: "Найти карточку" });
    fireEvent.change(search, { target: { value: "скважин" } });
    const panel = screen.getByRole("region", { name: "Статистика раздела" });
    await waitFor(() => expect(panel).toHaveTextContent("Нашлось по словам «скважин»"));

    fireEvent.click(screen.getByRole("button", { name: "Очистить поиск" }));

    expect(search).toHaveValue("");
    await waitFor(() => expect(panel).toHaveTextContent("Неделя 21-27 декабря"));
  });

  it("связь пропала: строки прежние под прежним заголовком, «Повторить» загружает то, что просили", async () => {
    const server = feedbackServer({ applied });
    await open(server, "Уже применено");
    const weeks = await screen.findByRole("combobox", { name: "Неделя" });
    server.lose();
    fireEvent.change(weeks, { target: { value: "2026-11-30" } });

    const notice = await screen.findByRole("alert");
    expect(notice).toHaveTextContent("Не удалось обновить изменения, на экране прежние.");
    expect(screen.getByRole("region", { name: "Статистика раздела" })).toHaveTextContent("Неделя 21-27 декабря");
    server.restore();
    server.state.applied = { ...applied, week: "2026-11-30" };
    fireEvent.click(within(notice).getByRole("button", { name: "Повторить" }));

    await waitFor(() => expect(screen.getByRole("region", { name: "Статистика раздела" })).toHaveTextContent("Неделя 30 ноября - 6 декабря"));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("«Показать все» раскрывает группу и ставит фокус на первое новое", async () => {
    const many = Array.from({ length: 10 }, (_, index) => row(20 + index, `Регион ${index}`, { changes: [change({})] }));
    await open(feedbackServer({ applied: { ...applied, rows: many } }), "Уже применено");

    fireEvent.click(await screen.findByRole("button", { name: "Показать все 10" }));

    await waitFor(() => expect(screen.getByRole("button", { name: "№528" })).toHaveFocus());
  });

  it("ищет по всем неделям на сервере, а неделю выбирают из тех, где что-то менялось", async () => {
    const server = feedbackServer({ applied });
    await open(server, "Уже применено");
    fireEvent.change(await screen.findByRole("combobox", { name: "Неделя" }), { target: { value: "2026-11-30" } });
    await waitFor(() => expect(asked(server, "applied")).toContain("/api/feedback-journal/applied?week=2026-11-30"));

    fireEvent.change(screen.getByRole("textbox", { name: "Найти карточку" }), { target: { value: "скважин" } });

    await waitFor(() => expect(asked(server, "applied")).toContain(`/api/feedback-journal/applied?q=${encodeURIComponent("скважин")}`));
    expect(await screen.findByText("Поиск идёт по всем неделям.")).toBeInTheDocument();
  });
});

describe("«История правил»", () => {
  const rules = [
    libraryRule(1, "Рядовые контракты"),
    libraryRule(2, "Подборки новостей", { status: "replaced", until: "2026-12-14T09:00:00+00:00", can_remove: false, can_restore: true,
      displaces: [{ rule_id: 1, name: "Рядовые контракты", text: "Рядовые контракты: не брать." }] }),
    libraryRule(3, "Обзор рынка", { agent: "card", step_label: "тема", status: "rejected", until: "2026-12-14T09:00:00+00:00", rule_id: null,
      can_remove: false, can_offer: true }),
  ];

  it("находит правило по словам и убирает его, строка остаётся на месте", async () => {
    const server = feedbackServer({ library: rules });
    await open(server, "История правил");
    const search = await screen.findByRole("textbox", { name: "Найти правило" });
    await waitFor(() => expect(search).toHaveFocus());
    fireEvent.change(search, { target: { value: "рядовые" } });
    expect(screen.getByRole("status")).toHaveTextContent("Нашлось 1 правило");
    server.state.library = [...rules.slice(1), { ...rules[0], status: "removed", until: "2026-12-28T09:00:00+00:00", can_remove: false, can_restore: true }];

    fireEvent.click(screen.getByRole("button", { name: /^Убрать правило «Рядовые контракты»/ }));

    expect(await screen.findByRole("button", { name: /^Вернуть правило «Рядовые контракты»/ })).toBeInTheDocument();
    expect(server.posts).toEqual([{ path: "library/1/remove", body: {} }]);
    expect(toast).toHaveBeenCalledWith("Правило убрано, агент «Отбор» его больше не применяет");
  });

  it("перед возвратом называет правило, которое уступит место", async () => {
    const server = feedbackServer({ library: rules });
    await open(server, "История правил");
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);

    fireEvent.click(await screen.findByRole("button", { name: /^Вернуть правило «Подборки новостей»/ }));

    await waitFor(() => expect(server.posts).toEqual([{ path: "library/2/restore", body: { instead_of: [1] } }]));
    expect(confirm.mock.calls[0][0]).toContain("Вместо него сейчас действует «Рядовые контракты»");
  });

  it("уступают место два правила и возвращаются два: вопрос называет всех", async () => {
    const short = (rule_id: number, name: string) => ({ rule_id, name, text: `${name}.` });
    const server = feedbackServer({ library: [libraryRule(5, "Сведённое правило", { status: "replaced", can_remove: false, can_restore: true,
      displaces: [short(1, "Первое"), short(2, "Второе")], returns_with: [short(3, "Третье"), short(4, "Четвёртое")] })] });
    await open(server, "История правил");
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);

    fireEvent.click(await screen.findByRole("button", { name: /^Вернуть правило «Сведённое правило»/ }));

    await waitFor(() => expect(server.posts).toEqual([{ path: "library/5/restore", body: { instead_of: [1, 2] } }]));
    expect(confirm.mock.calls[0][0]).toContain("Вместо него сейчас действуют «Первое», «Второе», эти правила перестанут действовать. "
      + "Вместе с прежним вернутся «Третье», «Четвёртое».");
  });

  it("отклонённое возвращает в предложения и оставляет строку под рукой", async () => {
    const server = feedbackServer({ library: rules });
    await open(server, "История правил");
    const button = await screen.findByRole("button", { name: /^В предложения правило «Обзор рынка»/ });
    server.state.library = rules.slice(0, 2);
    button.focus();

    fireEvent.click(button);

    // Проверка будет, только если ошибка повторится: обещать её заранее нельзя.
    expect(await screen.findByText("Снова в предложениях")).toBeInTheDocument();
    expect(screen.getByText("проверим, если будут новые отметки с той же ошибкой")).toBeInTheDocument();
    expect(server.posts).toEqual([{ path: "library/proposals/103/offer", body: {} }]);
    expect(screen.getByRole("heading", { name: "Обзор рынка" })).toBeInTheDocument();
    expect(button).toHaveFocus();
    fireEvent.click(button);
    expect(server.posts).toHaveLength(1);
  });

  it("отметок у правила больше, чем сервер отдаёт за раз: панель собирает их частями", async () => {
    const marks = Array.from({ length: 70 }, (_, index) => 100 + index);
    const server = feedbackServer({ library: [libraryRule(1, "Рядовые контракты", { event_ids: marks })] });
    await open(server, "История правил");

    fireEvent.click(await screen.findByRole("button", { name: "Откуда правило, 70 отметок" }));

    const panel = await screen.findByRole("dialog", { name: "Карточка 590" });
    expect(panel).toHaveTextContent("1 из 70");
    const parts = asked(server, "cards").map((url) => decodeURIComponent(url).split("marks=")[1].split(",").length);
    expect(parts).toEqual([60, 10]);
  });

  it("убирая правило, говорит, что ждущее предупреждение об этом агенте закроется", async () => {
    await open(feedbackServer({ library: rules, decisions: [alarm(9)] }), "История правил");

    fireEvent.click(await screen.findByRole("button", { name: /^Убрать правило «Рядовые контракты»/ }));

    await waitFor(() => expect(toast).toHaveBeenCalledWith(
      "Правило убрано, агент «Отбор» его больше не применяет. Предупреждение о его сдвиге закрыто"));
  });

  it("поздний ответ прежнего раздела не попадает в открытый", async () => {
    const server = feedbackServer({ applied, library: rules });
    let release: (value: Response) => void = () => undefined;
    const real = server.fetchMock.getMockImplementation()!;
    server.fetchMock.mockImplementation((input, init) => (String(input).includes("/applied")
      ? new Promise<Response>((resolve) => { release = resolve; }) : real(input, init)));
    await open(server, "Уже применено");
    fireEvent.click(screen.getByRole("tab", { name: /История правил/ }));
    await screen.findByText("Рядовые контракты");

    release(json(applied));
    await new Promise((resolve) => setTimeout(resolve, 20));

    expect(screen.getByText("Рядовые контракты")).toBeInTheDocument();
    expect(screen.queryByText("Работы в Норвегии")).not.toBeInTheDocument();
  });
});
