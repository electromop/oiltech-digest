import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { EVENTS, event } from "./eventFixtures";
import { card, field, loaded, month, months, open, tab } from "./eventsTestScreen";
import { serve } from "./eventsTestServer";

// Что показано на экране «Конференции»: отборы, прошедшее рядом с будущим, переходы с клавиатуры, подписи.

afterEach(() => vi.unstubAllGlobals());

const region = () => screen.getByLabelText("Регион") as HTMLSelectElement;
const choose = (select: HTMLElement, value: string) => fireEvent.change(select, { target: { value } });

describe("отборы «Конференций»", () => {
  it("тема, которой в выбранном регионе нет, снимает регион, а не оставляет пустой список", async () => {
    serve();
    open();
    await loaded();
    choose(region(), "Москва");
    expect(months()).toEqual(["Апрель 2027", "Дата не объявлена"]);
    choose(screen.getByLabelText("Тема"), "Добыча");
    expect(screen.queryByText("По этим условиям мероприятий нет.")).not.toBeInTheDocument();
    expect(region()).toHaveValue("");
    expect(months()).toEqual(["Сентябрь 2027"]);
    // Снятый регион не возвращается сам, когда тему сбросили.
    choose(screen.getByLabelText("Тема"), "");
    expect(region()).toHaveValue("");
    expect(months()).toHaveLength(4);
  });

  it("сняли отметку с последнего мероприятия региона: «Мои» показывают остальные", async () => {
    serve({ events: EVENTS.map((e) => ({ ...e, planned: e.id === 2 || e.id === 4 })) });
    open();
    fireEvent.click(await screen.findByRole("tab", { name: "Мои 2" }));
    choose(region(), "Москва");
    fireEvent.click(within(card("Энергетическая неделя 2026")).getByRole("button", { name: "Убрать из «Моих»" }));
    expect(await screen.findByRole("tab", { name: "Мои 1" })).toBeInTheDocument();
    expect(region()).toHaveValue("");
    expect(months()).toEqual(["Март 2027"]);
  });

  it("«все мероприятия» ведут к полному списку, даже если выбран регион", async () => {
    serve();
    open();
    await loaded();
    choose(region(), "Москва");
    fireEvent.click(screen.getByRole("button", { name: "все 4 мероприятия" }));
    expect(region()).toHaveValue("");
    expect(months()).toHaveLength(4);
  });
});

describe("прошедшее рядом с будущим", () => {
  it("в «Моих» у будущего на карте город, а не «0 сигналов»", async () => {
    serve({ events: EVENTS.map((e) => ({ ...e, planned: e.id === 2 || e.id === 3 })) });
    open();
    fireEvent.click(await screen.findByRole("tab", { name: "Мои 2" }));
    fireEvent.focus(screen.getByRole("button", { name: /^Москва, 2 мероприятия/ }));
    const tip = within(screen.getByRole("tooltip"));
    expect(tip.getByText("12 сигналов")).toBeInTheDocument();
    expect(tip.getByText("Буровая неделя").nextElementSibling).toHaveTextContent("Москва");
  });

  it("мероприятие, которое началось в прошлом месяце и ещё идёт, остаётся на ленте", async () => {
    serve({ today: "2027-04-01" });
    open();
    await loaded();
    const ribbon = within(screen.getByRole("region", { name: "Лента года" }));
    expect(ribbon.getByRole("button", { name: /Южный форум/ })).toBeInTheDocument();
  });
});

describe("клавиатура и программа чтения с экрана", () => {
  it("переход к мероприятию ставит фокус на его строку", async () => {
    serve();
    open();
    await loaded();
    fireEvent.click(within(screen.getByRole("region", { name: "Лента года" })).getByRole("button", { name: /Южный форум/ }));
    await waitFor(() => expect(card("Южный форум 2027")).toHaveFocus());
  });

  it("по вкладкам ходят стрелками, Tab заходит в них один раз", async () => {
    serve();
    open();
    const first = await loaded();
    expect([first.tabIndex, tab(/^Прошли/).tabIndex]).toEqual([0, -1]);
    first.focus();
    fireEvent.keyDown(first, { key: "ArrowRight" });
    expect(tab(/^Прошли/)).toHaveAttribute("aria-selected", "true");
    expect(tab(/^Прошли/)).toHaveFocus();
    fireEvent.keyDown(tab(/^Прошли/), { key: "End" });
    expect(tab(/^Мои/)).toHaveFocus();
    fireEvent.keyDown(tab(/^Мои/), { key: "ArrowRight" });
    expect(tab(/^Впереди/)).toHaveFocus();
  });

  it("месяц это заголовок с кнопкой внутри, а не заголовок внутри кнопки", async () => {
    serve();
    open();
    await loaded();
    expect(screen.getByRole("heading", { level: 3, name: /^Март 2027/ })).toContainElement(month(/^Март 2027/));
  });
});

describe("слова на экране", () => {
  it("одна публикация вне лент названа в единственном числе", async () => {
    serve({ events: EVENTS.map((e) => (e.id === 2 ? { ...e, others: 1 } : e)) });
    open();
    fireEvent.click(await screen.findByRole("tab", { name: "Прошли 2" }));
    fireEvent.click(month(/^Октябрь 2026/));
    fireEvent.click(within(card("Энергетическая неделя 2026")).getByRole("button", { name: "12 сигналов" }));
    expect(await screen.findByText("Ещё 1 публикация называет мероприятие, в ленты она не вошла.")).toBeInTheDocument();
  });

  it("у российского мероприятия без города город не определён, а не «Россия»", async () => {
    serve({ events: [event(3, { name: "Буровая неделя 2027", city: null, point: null, organizer: null })] });
    open();
    await loaded();
    fireEvent.click(month(/^Апрель 2027/));
    expect(field(card("Буровая неделя 2027"), "Город")).toBe("не определён");
    fireEvent.click(within(card("Буровая неделя 2027")).getByRole("button", { name: "Записаться" }));
    const form = screen.getByRole("dialog", { name: "Запись на мероприятие" });
    expect(field(form, "Название")).toBe("Буровая неделя 2027");
    expect(field(form, "Организатор")).toBe("не определён");
  });
});
