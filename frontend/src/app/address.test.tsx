import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";
import { COMMON, screenWidth, serveApp } from "./appTestServer";

// Адрес страницы открывает раздел сразу в нужном месте: витрину за месяц, «Источники» с фильтром сторожа, закрытый выпуск,
// материал по номеру. Чужое значение раздел пропускает и открывается как обычно.

function open(address: string) {
  window.history.replaceState(null, "", address);
  render(<App />);
}

beforeEach(() => {
  window.scrollTo = vi.fn() as never;
  Element.prototype.scrollIntoView = vi.fn();
  Object.defineProperty(window.URL, "createObjectURL", { configurable: true, value: () => "blob:test" });
  Object.defineProperty(window.URL, "revokeObjectURL", { configurable: true, value: () => undefined });
});
afterEach(() => {
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
});

describe("адрес раздела на сайте", () => {
  beforeEach(() => screenWidth(false));

  it("витрина открывается за месяц из адреса", async () => {
    const calls = serveApp();
    open("/?screen=signal-radar&month=2026-12");
    expect(await screen.findByRole("heading", { name: "Технологический радар" })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByLabelText("Месяц")).toHaveValue("2026-12"));
    const asked = () => calls.filter((one) => one.url.pathname === "/api/signals/summary").map((one) => one.url.searchParams.get("month"));
    await waitFor(() => expect(new Set(asked())).toEqual(new Set(["2026-12"])));
  });

  it("месяц, которого не бывает, не действует: витрина за текущий", async () => {
    const calls = serveApp();
    open("/?screen=business-feed&month=2026-13");
    await waitFor(() => expect(screen.getByLabelText("Месяц")).toHaveValue("2027-01"));
    expect(calls.some((one) => one.url.searchParams.get("month") === "2026-13")).toBe(false);
  });

  it("«Источники» открываются с фильтром «Тревога сторожа»", async () => {
    serveApp();
    open("/?screen=sources&problem=watch");
    expect(await screen.findByText("Обзор промысла")).toBeInTheDocument();
    expect(screen.getByLabelText("Проблема")).toHaveDisplayValue("Тревога сторожа");
    expect(screen.queryByText("Вестник бурения")).toBeNull();
  });

  it("незнакомый фильтр не действует: каталог целиком", async () => {
    serveApp();
    open("/?screen=sources&problem=nope");
    expect(await screen.findByText("Вестник бурения")).toBeInTheDocument();
    expect(screen.getByLabelText("Проблема")).toHaveDisplayValue("Все проблемы");
  });

  it("«Дайджест» открывает выпуск закрытого месяца", async () => {
    serveApp();
    open("/?screen=digest&month=2026-11");
    expect(await screen.findByText(/Выпуск за ноябрь 2026 в архиве/)).toBeInTheDocument();
  });

  it("пока сервер не назвал открытые месяцы, выпуск из адреса не выдаёт себя за сборку", async () => {
    let answer: () => void = () => undefined;
    const known = new Promise<void>((done) => { answer = done; });
    serveApp({ "/api/feed-window": (url) => known.then(() => COMMON["/api/feed-window"](url)) });
    open("/?screen=digest&month=2026-11");
    expect(await screen.findByText(/Прошлый выпуск за ноябрь 2026/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Сохранить черновик" })).toBeNull();
    await act(async () => answer());
    expect(await screen.findByText(/Выпуск за ноябрь 2026 в архиве/)).toBeInTheDocument();
  });

  it("месяц чужого раздела витрина не берёт: без своего имени в адресе она за текущий", async () => {
    serveApp();
    open("/?month=2026-11");
    await waitFor(() => expect(screen.getByLabelText("Месяц")).toHaveValue("2027-01"));
  });

  it("телефон повернули: сайт открывается тем разделом, который в адресе, и обратно", async () => {
    const turn = screenWidth(true);
    serveApp();
    open("/");
    expect(await screen.findByRole("navigation", { name: "Разделы кабинета" })).toBeInTheDocument();
    window.history.replaceState(null, "", "/?screen=digest&month=2026-11");
    act(() => turn(false));
    expect(await screen.findByText(/Выпуск за ноябрь 2026 в архиве/)).toBeInTheDocument();
    act(() => turn(true));
    const tabs = within(await screen.findByRole("navigation", { name: "Разделы кабинета" }));
    expect(tabs.getByRole("button", { name: "Выпуски" })).toHaveAttribute("aria-current", "page");
  });

  it("открытый месяц в адресе «Дайджеста»: выпуск, который собирается, а не архив", async () => {
    serveApp();
    open("/?screen=digest&month=2026-12");
    await waitFor(() => expect(screen.getByRole("button", { name: "Сборка выпуска" })).toHaveAttribute("aria-pressed", "true"));
    expect(await screen.findByText(/Выпуск за декабрь 2026/)).toBeInTheDocument();
    expect(screen.queryByText("← Все выпуски")).toBeNull();
  });

  it("«Материалы» открывают материал по номеру, а не верхний", async () => {
    serveApp();
    open("/?screen=colleague-materials&material=12");
    const reading = await screen.findByRole("region", { name: "Выбранный материал" });
    expect(within(reading).getByRole("heading", { name: "Испытание насоса на промысле" })).toBeInTheDocument();
  });
});

describe("адрес раздела в телефонной раскладке", () => {
  beforeEach(() => screenWidth(true));
  const tab = async (name: string) => within(await screen.findByRole("navigation", { name: "Разделы кабинета" })).getByRole("button", { name });

  it("радар за месяц открывает вкладку «Лента» на радаре", async () => {
    serveApp();
    open("/?screen=signal-radar&month=2026-12");
    expect(await tab("Лента")).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("button", { name: "Технологический радар" })).toHaveAttribute("aria-pressed", "true");
    await waitFor(() => expect(screen.getByLabelText("Месяц")).toHaveValue("2026-12"));
  });

  it("бизнес-лента за месяц открывает вкладку «Лента» на бизнес-ленте", async () => {
    serveApp();
    open("/?screen=business-feed&month=2026-12");
    expect(await tab("Лента")).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("button", { name: "Бизнес-лента" })).toHaveAttribute("aria-pressed", "true");
    await waitFor(() => expect(screen.getByLabelText("Месяц")).toHaveValue("2026-12"));
  });

  it("выпуск закрытого месяца открывает вкладку «Выпуски»", async () => {
    serveApp();
    open("/?screen=digest&month=2026-11");
    expect(await tab("Выпуски")).toHaveAttribute("aria-current", "page");
    expect(await screen.findByText("Ноябрь 2026")).toBeInTheDocument();
  });

  it("материал по номеру открывается своим экраном, «Все материалы» ведут к его строке", async () => {
    serveApp();
    open("/?screen=colleague-materials&material=12");
    expect(await tab("Материалы")).toHaveAttribute("aria-current", "page");
    expect(await screen.findByRole("heading", { name: "Испытание насоса на промысле" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Все материалы" }));
    const rows = within(await screen.findByRole("list", { name: "Материалы" }));
    expect(rows.getByRole("button", { name: /Испытание насоса на промысле/ })).toHaveFocus();
  });

  it("имя, которого в разделах нет, открывает «Ленту», даже если оно из самого языка", async () => {
    serveApp();
    open("/?screen=constructor");
    expect(await tab("Лента")).toHaveAttribute("aria-current", "page");
  });
});
