import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../app/App";
import { setCabinetToken } from "../api/client";
import { installTelegram, uninstallTelegram, type FakeTelegram } from "../telegram/fakeTelegram";

// Кабинет целиком, как его открывает Telegram: вход по подписи, связка учётки, четыре вкладки внизу, тема Telegram,
// токен кабинета в заголовке каждого запроса; в браузере телефона та же раскладка с входом по куке.

type Route = (url: string, init?: RequestInit) => unknown;

const USER = { id: 7, email: "member@example.test", role: "user", display_name: "Анна", theme: "system",
  session_kind: "cabinet", bot_username: "oiltech_test_bot", feedback_tab: false, hypothesis_enabled: false };
const SUMMARY = { total: 0, new_7d: 0, in_digest: 0, with_feedback: 0, merged: 0, matching: 0, themes: [], unrated: 0,
  months: [], month: "2026-12" };

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

function serve(routes: Record<string, Route>) {
  const calls: Array<{ url: string; init?: RequestInit }> = [];
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    calls.push({ url, init });
    const method = (init?.method || "GET").toUpperCase();
    const key = Object.keys(routes).find((pattern) => `${method} ${url}`.startsWith(pattern));
    if (!key) return json({ detail: `нет ответа для ${method} ${url}` }, 404);
    const body = routes[key](url, init);
    return body instanceof Response ? body : json(body);
  });
  vi.stubGlobal("fetch", fetchMock);
  return calls;
}

const BASE: Record<string, Route> = {
  "GET /api/auth/options": () => ({ self_registration: true }),
  "GET /api/signals/summary": () => SUMMARY,
  "GET /api/signals/dictionaries": () => ({}),
  "GET /api/signals": () => [],
  "POST /api/interest/events": () => ({ ok: true, written: 1 }),
  "GET /api/cabinet/issues": () => ({ ok: true, issues: [{ month: "2026-10", label: "Октябрь 2026", materials: 17 }] }),
  "POST /api/downloads": () => ({ ok: true, url: "/api/downloads/tok", file_name: "oiltech-digest-2026-10.pdf", expires_in: 300 }),
  "GET /api/materials/mine": () => ({ ok: true, materials: [], total: 0, verdicts: [] }),
  "GET /api/profile": () => ({ ok: true, societies: [{ id: 1, name: "Общество Север" }], profile: {
    id: 7, email: "member@example.test", role: "user", display_name: "Анна", society_id: null, society: null,
    theme: "system", telegram_linked: true, telegram_username: "anna", telegram_linked_at: null } }),
};

function bearer(calls: Array<{ url: string; init?: RequestInit }>, path: string) {
  const matching = calls.filter((item) => item.url.startsWith(path));
  const call = matching[matching.length - 1];
  return new Headers(call?.init?.headers).get("Authorization");
}

describe("кабинет в Telegram", () => {
  let telegram: FakeTelegram;
  beforeEach(() => {
    telegram = installTelegram();
    document.documentElement.removeAttribute("data-theme");
  });
  afterEach(() => {
    uninstallTelegram();
    setCabinetToken(null);
    vi.unstubAllGlobals();
  });

  it("связанный номер входит по подписи без пароля, токен кабинета идёт в заголовке", async () => {
    const calls = serve({ ...BASE, "POST /api/auth/telegram": () => ({ ok: true, user: USER, token: "cab-token",
      expires_in: 43200, start_param: null }) });
    render(<App />);
    const tabs = await screen.findByRole("navigation", { name: "Разделы кабинета" });
    expect(within(tabs).getAllByRole("button").map((button) => button.textContent)).toEqual(
      ["Лента", "Материалы", "Моё", "Выпуски"]);
    const login = calls.find((item) => item.url === "/api/auth/telegram");
    expect(JSON.parse(String(login?.init?.body))).toEqual({ init_data: telegram.app.initData });
    await waitFor(() => expect(bearer(calls, "/api/signals/summary")).toBe("Bearer cab-token"));
    expect(new Headers(calls[calls.length - 1]?.init?.headers).get("X-Oiltech-Place")).toBe("cabinet");
    // «Открыл кабинет» уходит сразу при входе: очередь уже включена, токен и место в заголовках.
    await waitFor(() => expect(calls.some((item) => item.url === "/api/interest/events")).toBe(true));
    const opened = calls.find((item) => item.url === "/api/interest/events");
    expect(JSON.parse(String(opened?.init?.body))).toEqual({ events: [{ kind: "open_cabinet" }] });
    expect(new Headers(opened?.init?.headers).get("Authorization")).toBe("Bearer cab-token");
    expect(new Headers(opened?.init?.headers).get("X-Oiltech-Place")).toBe("cabinet");
    expect(telegram.app.ready).toHaveBeenCalled();
    expect(telegram.app.disableVerticalSwipes).toHaveBeenCalled();
    // Разделов для компьютера в телефонной раскладке нет.
    expect(screen.queryByText("Источники")).toBeNull();
  });

  it("несвязанный номер: экран связки, вход почтой и паролем один раз, затем кабинет", async () => {
    const calls = serve({
      ...BASE,
      "POST /api/auth/telegram/link": () => ({ ok: true, user: USER, token: "linked-token", expires_in: 43200 }),
      "POST /api/auth/telegram": () => ({ ok: false, link_required: true, detail: "Свяжите Telegram с учёткой платформы." }),
    });
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Кабинет в Telegram" })).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Эл. почта"), { target: { value: "member@example.test" } });
    fireEvent.change(screen.getByLabelText("Пароль"), { target: { value: "Kx7#pLm2qRt9" } });
    fireEvent.click(screen.getByRole("button", { name: "Войти и связать" }));
    expect(await screen.findByRole("navigation", { name: "Разделы кабинета" })).toBeInTheDocument();
    const link = calls.find((item) => item.url === "/api/auth/telegram/link");
    expect(JSON.parse(String(link?.init?.body))).toMatchObject({ init_data: telegram.app.initData,
      email: "member@example.test" });
    await waitFor(() => expect(bearer(calls, "/api/signals/summary")).toBe("Bearer linked-token"));
  });

  it("учётке без допуска связка просит код допуска", async () => {
    serve({
      ...BASE,
      "POST /api/auth/telegram/link": () => ({ ok: false, admission_required: true, detail: "Нужен код допуска." }),
      "POST /api/auth/telegram/admit": () => ({ ok: true, user: USER, token: "admitted", expires_in: 43200 }),
      "POST /api/auth/telegram": () => ({ ok: false, link_required: true, detail: "Свяжите Telegram." }),
    });
    render(<App />);
    fireEvent.change(await screen.findByLabelText("Эл. почта"), { target: { value: "member@example.test" } });
    fireEvent.change(screen.getByLabelText("Пароль"), { target: { value: "Kx7#pLm2qRt9" } });
    fireEvent.click(screen.getByRole("button", { name: "Войти и связать" }));
    fireEvent.change(await screen.findByLabelText("Код допуска"), { target: { value: "12345678" } });
    fireEvent.click(screen.getByRole("button", { name: "Подтвердить и связать" }));
    expect(await screen.findByRole("navigation", { name: "Разделы кабинета" })).toBeInTheDocument();
  });

  it("вкладки меняются касанием с откликом, «Настройки» Telegram ведут в «Моё»", async () => {
    serve({ ...BASE, "POST /api/auth/telegram": () => ({ ok: true, user: USER, token: "t", expires_in: 43200 }) });
    render(<App />);
    const tabs = await screen.findByRole("navigation", { name: "Разделы кабинета" });
    fireEvent.click(within(tabs).getByRole("button", { name: "Выпуски" }));
    expect(within(tabs).getByRole("button", { name: "Выпуски" })).toHaveAttribute("aria-current", "page");
    expect(await screen.findByText("Октябрь 2026")).toBeInTheDocument();
    expect(telegram.app.HapticFeedback?.selectionChanged).toHaveBeenCalled();
    telegram.settings.click();
    expect(await screen.findByRole("heading", { name: "Моё" })).toBeInTheDocument();
  });

  it("выпуск скачивается системным окном Telegram по одноразовой ссылке", async () => {
    serve({ ...BASE, "POST /api/auth/telegram": () => ({ ok: true, user: USER, token: "t", expires_in: 43200,
      start_param: "issues" }) });
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Скачать PDF выпуска: Октябрь 2026" }));
    await waitFor(() => expect(telegram.app.downloadFile).toHaveBeenCalledWith(
      { url: `${window.location.origin}/api/downloads/tok`, file_name: "oiltech-digest-2026-10.pdf" }, expect.any(Function)));
  });

  it("тема по Telegram: тёмная тема Telegram ставит тёмную, смена темы перекрашивает и шапку Telegram", async () => {
    telegram.app.colorScheme = "dark";
    // Таблиц стилей в тестовой среде нет: роли цвета задаём на корне, как их дала бы тема.
    const root = document.documentElement.style;
    root.setProperty("--ot-shell-bg", "#0b1a2b");
    root.setProperty("--ot-background", "#0f1720");
    root.setProperty("--ot-layer-01", "#18222e");
    serve({ ...BASE, "POST /api/auth/telegram": () => ({ ok: true, user: USER, token: "t", expires_in: 43200 }) });
    render(<App />);
    await screen.findByRole("navigation", { name: "Разделы кабинета" });
    expect(document.documentElement.dataset.theme).toBe("dark");
    telegram.app.colorScheme = "light";
    telegram.emit("themeChanged");
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(document.documentElement.classList.contains("theme-swap")).toBe(true);
    expect(telegram.app.setHeaderColor).toHaveBeenCalledWith("#0b1a2b");
    expect(telegram.app.setBackgroundColor).toHaveBeenCalledWith("#0f1720");
    expect(telegram.app.setBottomBarColor).toHaveBeenCalledWith("#18222e");
    for (const name of ["--ot-shell-bg", "--ot-background", "--ot-layer-01"]) root.removeProperty(name);
  });
});

describe("кабинет в браузере телефона", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    uninstallTelegram();
  });

  it("на узком экране та же раскладка из четырёх вкладок, вход по куке", async () => {
    vi.stubGlobal("matchMedia", (query: string) => ({
      matches: query.includes("max-width"), media: query, addEventListener: () => undefined,
      removeEventListener: () => undefined,
    }));
    const calls = serve({ ...BASE, "GET /api/auth/me": () => ({ ok: true, user: { ...USER, session_kind: "site" } }) });
    render(<App />);
    expect(await screen.findByRole("navigation", { name: "Разделы кабинета" })).toBeInTheDocument();
    expect(calls.some((item) => item.url === "/api/auth/telegram")).toBe(false);
    await waitFor(() => expect(bearer(calls, "/api/signals/summary")).toBeNull());
  });
});
