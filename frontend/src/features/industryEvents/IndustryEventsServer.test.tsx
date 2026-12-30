import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { EVENTS, event, list } from "./eventFixtures";
import { card, loaded, month, open, tab } from "./eventsTestScreen";
import { json, serve, type Call } from "./eventsTestServer";

// Экран «Конференции» и ответы сервера: поздний ответ не затирает новое, отказ виден там, где человек, ввод не теряется.

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const LIST = "/api/industry-events";
const reads = (call: Call) => call.method === "GET" && call.path === LIST;

// Ответ, который тест отпускает сам.
function held() {
  let release: (response: Response | Error) => void = () => undefined;
  const answer = new Promise<Response>((resolve, reject) => {
    release = (response) => (response instanceof Error ? reject(response) : resolve(response));
  });
  return { answer, release: (response: Response | Error) => act(async () => { release(response); await Promise.resolve(); }) };
}

const type = (form: HTMLElement, label: string | RegExp, value: string) => (
  fireEvent.change(within(form).getByLabelText(label), { target: { value } }));

describe("поздний ответ сервера", () => {
  it("список, запрошенный до отметки, её не снимает", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const poll = held();
    let asked = 0;
    const events = [...EVENTS.map((e) => ({ ...e })), event(9, { name: "Форум 2026", starts_on: "2026-12-29", ends_on: "2026-12-30", linking: true })];
    serve({ events }, (call) => (reads(call) && (asked += 1) === 2 ? poll.answer : null));
    open();
    await loaded();
    fireEvent.click(month(/^Апрель 2027/));
    await vi.advanceTimersByTimeAsync(3100);
    expect(asked).toBe(2);
    fireEvent.click(within(card("Буровая неделя 2027")).getByRole("button", { name: "Записаться" }));
    fireEvent.click(screen.getByRole("checkbox", { name: /Я собираюсь/ }));
    expect(await screen.findByRole("tab", { name: "Мои 1" })).toBeInTheDocument();
    await poll.release(json(list({ events })));
    expect(tab(/^Мои 1/)).toBeInTheDocument();
    // Опрос на этом не встаёт: связь ещё ищется.
    await vi.advanceTimersByTimeAsync(3100);
    expect(asked).toBeGreaterThan(2);
  });

  it("первая загрузка оборвалась после удачного «Повторить»: раздел остаётся", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const slow = held();
    let asked = 0;
    serve({}, (call) => (reads(call) && (asked += 1) === 1 ? slow.answer : null));
    open();
    await vi.advanceTimersByTimeAsync(10_100);
    fireEvent.click(screen.getByRole("button", { name: "Повторить" }));
    await loaded();
    await slow.release(new TypeError("Failed to fetch"));
    expect(tab(/^Впереди 5/)).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("ответ по закрытой форме не закрывает новую, а отказ не пропадает", async () => {
    const saving = held();
    serve({ can_edit: true, countries: ["Россия"] }, (call) => (call.method === "PUT" ? saving.answer : null));
    const { toast } = open();
    await loaded();
    fireEvent.click(month(/^Апрель 2027/));
    fireEvent.click(screen.getByRole("button", { name: "Изменить Буровая неделя 2027" }));
    fireEvent.click(screen.getByRole("button", { name: "Сохранить" }));
    fireEvent.click(screen.getByRole("button", { name: "Отмена" }));
    fireEvent.click(screen.getByRole("button", { name: "Добавить" }));
    const form = screen.getByRole("dialog", { name: "Новое мероприятие" });
    type(form, "Название", "Зимний форум 2028");
    await saving.release(json({ detail: "Мероприятие «Буровая неделя 2027» уже есть в списке" }, 409));
    expect(screen.getByRole("dialog", { name: "Новое мероприятие" })).toBe(form);
    expect(within(form).getByLabelText("Название")).toHaveValue("Зимний форум 2028");
    expect(toast).toHaveBeenCalledWith("Мероприятие «Буровая неделя 2027» уже есть в списке", "error");
  });

  it("запись сохранилась, а список не перечитался: она всё равно на экране", async () => {
    let saved = false;
    serve({ can_edit: true, countries: ["Россия"], events: EVENTS.map((e) => ({ ...e, planned: e.id === 3, variants: [e.short] })) }, (call) => {
      if (call.method === "PUT") saved = true;
      return saved && reads(call) ? json({ detail: "Внутренняя ошибка" }, 500) : null;
    });
    const { toast } = open();
    await loaded();
    fireEvent.click(month(/^Апрель 2027/));
    fireEvent.click(screen.getByRole("button", { name: "Изменить Буровая неделя 2027" }));
    type(screen.getByRole("dialog"), "Площадка", "Зал 5");
    fireEvent.click(screen.getByRole("button", { name: "Сохранить" }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith("Мероприятие сохранено"));
    expect(within(card("Буровая неделя 2027")).getByText("Зал 5")).toBeInTheDocument();
    expect(tab(/^Мои 1/)).toBeInTheDocument();
  });
});

describe("открытый список сигналов", () => {
  async function openSignals() {
    fireEvent.click(await screen.findByRole("tab", { name: "Прошли 2" }));
    fireEvent.click(month(/^Октябрь 2026/));
    fireEvent.click(within(card("Энергетическая неделя 2026")).getByRole("button", { name: /сигнал/ }));
  }

  it("перечитывается, когда после правки сигналов стало больше", async () => {
    const server = serve({ can_edit: true, countries: ["Россия"], events: EVENTS.map((e) => ({ ...e, variants: [e.short] })) });
    open();
    await openSignals();
    await screen.findByRole("link", { name: "Открыть карточку №20540" });
    const asked = () => server.calls.filter((call) => call.path.endsWith("/signals")).length;
    expect(asked()).toBe(1);
    fireEvent.click(screen.getByRole("button", { name: "Изменить Энергетическая неделя 2026" }));
    server.after = (saved) => Object.assign(saved, { past: true, signals: 13, others: 5 });
    fireEvent.click(screen.getByRole("button", { name: "Сохранить" }));
    expect(await screen.findByRole("button", { name: "13 сигналов" })).toBeInTheDocument();
    await waitFor(() => expect(asked()).toBe(2));
    // Пока новый список едет, прежний остаётся на экране.
    expect(screen.getByRole("link", { name: "Открыть карточку №20540" })).toBeInTheDocument();
  });

  it("вход закончился: на экран входа, а не вечное «Повторить»", async () => {
    serve({}, (call) => (call.path.endsWith("/signals") ? json({ detail: "Not authenticated" }, 401) : null));
    const { signedOut } = open();
    await openSignals();
    await waitFor(() => expect(signedOut).toHaveBeenCalled());
  });
});

describe("отказ сервера", () => {
  it("нет связи: причина по-русски и в самом окне записи", async () => {
    serve({}, (call) => (call.method === "PUT" ? Promise.reject(new TypeError("Failed to fetch")) : null));
    open();
    await loaded();
    fireEvent.click(month(/^Апрель 2027/));
    fireEvent.click(within(card("Буровая неделя 2027")).getByRole("button", { name: "Записаться" }));
    fireEvent.click(screen.getByRole("checkbox", { name: /Я собираюсь/ }));
    expect(await within(screen.getByRole("dialog")).findByRole("alert")).toHaveTextContent("Нет связи с платформой, попробуйте ещё раз");
  });

  it("отметку из «Моих» снять не вышло: причина уведомлением", async () => {
    serve({ events: EVENTS.map((e) => ({ ...e, planned: e.id === 2 })) }, (call) => (call.method === "DELETE" ? json({ detail: "Сервер занят" }, 503) : null));
    const { toast } = open();
    fireEvent.click(await screen.findByRole("tab", { name: "Мои 1" }));
    fireEvent.click(within(card("Энергетическая неделя 2026")).getByRole("button", { name: "Убрать из «Моих»" }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith(expect.any(String), "error"));
    expect(tab(/^Мои 1/)).toBeInTheDocument();
  });
});

describe("форма администратора", () => {
  it.each([
    ["Известны", "Первый день", "2028-02-01", "Заполните первый и последний день"],
    ["Известен только месяц", null, "", "Выберите месяц"],
  ])("«%s» без дат не сохраняется молча как «дата не объявлена»", async (choice, label, value, reason) => {
    const server = serve({ can_edit: true, countries: ["Россия"] });
    open();
    fireEvent.click(await screen.findByRole("button", { name: "Добавить" }));
    const form = screen.getByRole("dialog", { name: "Новое мероприятие" });
    fireEvent.click(within(form).getByRole("radio", { name: choice }));
    if (label) type(form, label, value);
    fireEvent.click(within(form).getByRole("button", { name: "Добавить" }));
    expect(within(form).getByRole("alert")).toHaveTextContent(reason);
    expect(server.sent("POST")).toHaveLength(0);
  });

  it("примечание видят все, и форма об этом говорит", async () => {
    serve({ can_edit: true });
    open();
    fireEvent.click(await screen.findByRole("button", { name: "Добавить" }));
    expect(screen.getByLabelText("Примечание, его видят все")).toBeInTheDocument();
  });
});
