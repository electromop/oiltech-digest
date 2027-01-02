import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent, { type UserEvent } from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../../app/App";
import { ADMIN, COMMON, screenWidth, type Route } from "../../app/appTestServer";
import { setCabinetToken } from "../../api/client";
import { installTelegram, uninstallTelegram, type FakeTelegram } from "../../telegram/fakeTelegram";
import { baseSignal } from "../signals/radarTestSupport";
import { summaryThemes } from "../signals/showcaseTestServer";
import { ALL, CLOSE, DECIDE, gate, ISSUE, later, MATERIAL, openList, prepareNotices, serveNotices, SOURCES, titles } from "./noticesTestScreen";

// Колокольчик в кабинете: телефонная раскладка в браузере и в Telegram. Приложение целиком с подставным сервером.

const tab = async (name: string) => within(await screen.findByRole("navigation", { name: "Разделы кабинета" })).getByRole("button", { name });
const list = () => screen.findByRole("dialog", { name: "Уведомления" });
const closed = () => waitFor(() => expect(screen.queryByRole("dialog", { name: "Уведомления" })).toBeNull());
const row = (title: string) => within(screen.getByText(title).closest("li")!);

beforeEach(() => {
  prepareNotices();
  screenWidth(true);
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  uninstallTelegram();
  setCabinetToken(null);
  window.history.replaceState(null, "", "/");
});

async function follow(user: UserEvent, title: string, button: string) {
  await openList(user);
  await list();
  await user.click(row(title).getByRole("button", { name: button }));
  await closed();
  later(520);
}

describe("кабинет в браузере телефона", () => {
  it("колокольчик стоит на каждой вкладке", async () => {
    serveNotices(ALL);
    render(<App />);
    const user = userEvent.setup();
    for (const name of ["Лента", "Материалы", "Профиль", "Выпуски", "Решения"]) {
      await user.click(await tab(name));
      expect(await screen.findByRole("button", { name: "Уведомления, ждут внимания 5" })).toBeInTheDocument();
    }
  });

  it("список во весь экран, закрывают «Назад» и Esc, фокус возвращается на колокольчик", async () => {
    serveNotices(ALL);
    render(<App />);
    const user = userEvent.setup();
    await openList(user);
    expect(await list()).toHaveAttribute("aria-modal", "true");
    expect(titles()).toHaveLength(5);
    await user.click(within(await list()).getByRole("button", { name: "Назад" }));
    await closed();
    expect(await screen.findByRole("button", { name: "Уведомления, ждут внимания 2" })).toHaveFocus();
    await openList(user);
    await user.keyboard("{Escape}");
    await closed();
  });

  it("Tab ходит по кнопкам списка и не уходит на страницу под ним", async () => {
    serveNotices([ISSUE]);
    render(<App />);
    const user = userEvent.setup();
    await openList(user);
    const panel = await list();
    const names = [];
    for (let step = 0; step < 5; step += 1) {
      await user.tab();
      expect(panel).toContainElement(document.activeElement as HTMLElement);
      names.push(document.activeElement?.getAttribute("aria-label") ?? document.activeElement?.textContent);
    }
    expect(names).toEqual(["Очистить список", `Убрать уведомление «${ISSUE.title}»`, "Открыть выпуск", "Назад", "Очистить список"]);
  });

  it("двойное нажатие на колокольчик список не закрывает и не стирает", async () => {
    const { calls } = serveNotices(ALL);
    render(<App />);
    const user = userEvent.setup();
    const button = await screen.findByRole("button", { name: /^Уведомления, / });
    await user.click(button);
    // Второе касание приходит туда, где стоял колокольчик: там уже «Очистить список».
    await user.click(within(await list()).getByRole("button", { name: "Очистить список" }));
    expect(titles()).toHaveLength(5);
    expect(calls.filter((one) => one.method === "POST" && one.url.pathname.startsWith("/api/notifications"))).toEqual([]);
  });

  it("у источников вместо кнопки подсказка: раздел открывается на компьютере", async () => {
    serveNotices([SOURCES]);
    render(<App />);
    await openList(userEvent.setup());
    await list();
    expect(row(SOURCES.title).getByText("Всего с тревогой 12. Раздел «Источники» открывается на компьютере.")).toBeInTheDocument();
    expect(row(SOURCES.title).queryByRole("button", { name: "Открыть источники" })).toBeNull();
  });

  it("каждая кнопка открывает свою вкладку сразу в нужном месте", async () => {
    serveNotices(ALL);
    render(<App />);
    const user = userEvent.setup();
    await follow(user, ISSUE.title, "Открыть выпуск");
    expect(await tab("Выпуски")).toHaveAttribute("aria-current", "page");
    expect(await screen.findByText("Ноябрь 2026")).toBeInTheDocument();
    await follow(user, DECIDE.title, "Решить");
    expect(await tab("Решения")).toHaveAttribute("aria-current", "page");
    await follow(user, MATERIAL.title, "Открыть материал");
    expect(await screen.findByRole("heading", { name: "Испытание насоса на промысле" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Все материалы" })).toBeInTheDocument();
    await follow(user, CLOSE.title, "Открыть ленту");
    expect(await tab("Лента")).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("button", { name: "Технологический радар" })).toHaveAttribute("aria-pressed", "true");
    await waitFor(() => expect(screen.getByLabelText("Месяц")).toHaveValue("2026-12"));
  });

  it("место из уведомления живёт, пока человек не ушёл сам", async () => {
    serveNotices(ALL);
    render(<App />);
    const user = userEvent.setup();
    await follow(user, CLOSE.title, "Открыть ленту");
    await waitFor(() => expect(screen.getByLabelText("Месяц")).toHaveValue("2026-12"));
    await user.click(await tab("Выпуски"));
    await user.click(await tab("Лента"));
    await waitFor(() => expect(screen.getByLabelText("Месяц")).toHaveValue("2027-01"));
    // Сменил ленту, не уходя с вкладки: тоже ушёл.
    await follow(user, CLOSE.title, "Открыть ленту");
    await waitFor(() => expect(screen.getByLabelText("Месяц")).toHaveValue("2026-12"));
    await user.click(screen.getByRole("button", { name: "Бизнес-лента" }));
    await waitFor(() => expect(screen.getByLabelText("Месяц")).toHaveValue("2027-01"));
    await user.click(screen.getByRole("button", { name: "Технологический радар" }));
    await waitFor(() => expect(screen.getByLabelText("Месяц")).toHaveValue("2027-01"));
    await user.click(screen.getByRole("button", { name: "Бизнес-лента" }));
    await user.click(await tab("Выпуски"));
    await user.click(await tab("Лента"));
    expect(screen.getByRole("button", { name: "Бизнес-лента" })).toHaveAttribute("aria-pressed", "true");
    await follow(user, MATERIAL.title, "Открыть материал");
    await screen.findByRole("heading", { name: "Испытание насоса на промысле" });
    await user.click(await tab("Лента"));
    await user.click(await tab("Материалы"));
    expect(await screen.findByRole("list", { name: "Материалы" })).toBeInTheDocument();
  });

  it("колокольчик не запущен: на вкладках его нет", async () => {
    serveNotices(ALL, { user: { ...ADMIN, notifications: false } });
    render(<App />);
    await tab("Лента");
    expect(screen.queryByRole("button", { name: /^Уведомления, / })).toBeNull();
  });
});

describe("кабинет в Telegram", () => {
  let telegram: FakeTelegram;
  beforeEach(() => { telegram = installTelegram(); });

  function enter(start: string | null = null, routes: Record<string, Route> = {}) {
    const user = { ...ADMIN, notifications: true };
    serveNotices(ALL, { user, routes: { "/api/auth/telegram": () => ({ ok: true, user, token: "cab-token", expires_in: 43200, start_param: start }), ...routes } });
    render(<App />);
    return userEvent.setup();
  }

  it("список закрывает «Назад» Telegram, своей кнопки у него нет", async () => {
    const user = enter();
    await openList(user);
    expect(within(await list()).queryByRole("button", { name: "Назад" })).toBeNull();
    expect(telegram.back.visible).toBe(true);
    act(() => telegram.back.click());
    await closed();
    expect(telegram.back.visible).toBe(false);
  });

  it("материал догрузился под открытым списком: «Назад» и фокус остаются у списка", async () => {
    const loaded = gate();
    const user = enter(null, { "/api/materials/mine": (url) => loaded.wait.then(() => COMMON["/api/materials/mine"](url)) });
    await follow(user, MATERIAL.title, "Открыть материал");
    await openList(user);
    await act(async () => loaded.open());
    const material = await screen.findByRole("heading", { name: "Испытание насоса на промысле" });
    expect((await list()).contains(document.activeElement)).toBe(true);
    act(() => telegram.back.click());
    await closed();
    expect(material).toBeInTheDocument();
    act(() => telegram.back.click());
    expect(await screen.findByRole("list", { name: "Материалы" })).toBeInTheDocument();
  });

  it("карточка из ссылки догрузилась при открытом списке: она сверху, «Назад» закрывает её, потом список, лента прокручивается", async () => {
    const loaded = gate();
    const card = { ...baseSignal, id: 101, title_ru: "Карточка из канала" };
    const user = enter("s101", {
      "/api/signals/summary": (url) => ({ ...(COMMON["/api/signals/summary"](url) as object), total: 1, matching: 1, themes: summaryThemes([card]) }),
      "/api/signals": () => loaded.wait.then(() => [card]),
    });
    await openList(user);
    await act(async () => loaded.open());
    const shown = () => screen.queryByRole("dialog", { name: "Карточка из канала" });
    await waitFor(() => expect(shown()).not.toBeNull());
    expect(shown()!.contains(document.activeElement)).toBe(true);
    act(() => telegram.back.click());
    await waitFor(() => expect(shown()).toBeNull());
    const notices = await list();
    await waitFor(() => expect(notices.contains(document.activeElement)).toBe(true));
    expect(document.body.style.overflow).toBe("hidden");
    act(() => telegram.back.click());
    await closed();
    expect(document.body.style.overflow).toBe("");
  });

  it("«Настройки» в меню Telegram закрывают список: человек видит, куда попал", async () => {
    const user = enter();
    await openList(user);
    act(() => telegram.settings.click());
    await closed();
    expect(await tab("Профиль")).toHaveAttribute("aria-current", "page");
    await openList(user);
    act(() => telegram.settings.click());
    await closed();
  });

  it("страницу перезагрузили после перехода: раздел открывается тот же, по адресу", async () => {
    window.history.replaceState(null, "", "/?screen=signal-radar&month=2026-12#tgWebAppData=launch");
    enter();
    expect(await screen.findByRole("button", { name: "Технологический радар" })).toHaveAttribute("aria-pressed", "true");
    await waitFor(() => expect(screen.getByLabelText("Месяц")).toHaveValue("2026-12"));
  });

  it("переход из уведомления не стирает данные запуска Telegram: они лежат в адресе после решётки", async () => {
    window.history.replaceState(null, "", "/#tgWebAppData=launch");
    const user = enter();
    await follow(user, CLOSE.title, "Открыть ленту");
    await waitFor(() => expect(screen.getByLabelText("Месяц")).toHaveValue("2026-12"));
    expect(window.location.search + window.location.hash).toBe("?screen=signal-radar&month=2026-12#tgWebAppData=launch");
  });

  it("список поверх открытого материала: «Назад» закрывает только список, потом материал", async () => {
    const user = enter();
    await follow(user, MATERIAL.title, "Открыть материал");
    await screen.findByRole("heading", { name: "Испытание насоса на промысле" });
    expect(telegram.back.visible).toBe(true);
    await openList(user);
    await list();
    act(() => telegram.back.click());
    await closed();
    expect(screen.getByRole("heading", { name: "Испытание насоса на промысле" })).toBeInTheDocument();
    expect(telegram.back.visible).toBe(true);
    act(() => telegram.back.click());
    expect(await screen.findByRole("list", { name: "Материалы" })).toBeInTheDocument();
    expect(telegram.back.visible).toBe(false);
  });
});
