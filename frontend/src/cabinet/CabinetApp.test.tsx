import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../app/App";
import { setCabinetToken } from "../api/client";
import { installTelegram, uninstallTelegram, type FakeTelegram } from "../telegram/fakeTelegram";

// Кабинет целиком, как его открывает Telegram: вход по подписи, связка учётки, четыре вкладки внизу, тема Telegram,
// токен кабинета в заголовке каждого запроса; в браузере телефона та же раскладка с входом по куке.

type Route = (url: string, init?: RequestInit) => unknown;

// Пояс учётки совпадает с поясом машины: кабинет не сохраняет его, и запросы тестов про другое не путаются.
const USER = { id: 7, email: "member@example.test", role: "user", display_name: "Анна", theme: "system",
  session_kind: "cabinet", bot_username: "oiltech_test_bot", feedback_tab: false, hypothesis_enabled: false,
  timezone: new Intl.DateTimeFormat().resolvedOptions().timeZone };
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
    theme: "system", timezone: "Europe/Moscow", telegram_linked: true, telegram_username: "anna",
    telegram_linked_at: null } }),
};

// Часовой пояс устройства в тесте: Intl отдаёт пояс машины, поэтому он подменяется.
function deviceZone(zone: string) {
  const real = new Intl.DateTimeFormat().resolvedOptions();
  return vi.spyOn(Intl.DateTimeFormat.prototype, "resolvedOptions").mockReturnValue({ ...real, timeZone: zone });
}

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
      ["Лента", "Материалы", "Профиль", "Выпуски"]);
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

  it("часовой пояс устройства уходит в учётку, если он другой: по нему тихие часы бота", async () => {
    const zone = deviceZone("Asia/Novosibirsk");
    const calls = serve({ ...BASE, "POST /api/auth/telegram": () => ({ ok: true, user: { ...USER, timezone: "Europe/Moscow" },
      token: "cab-token", expires_in: 43200, start_param: null }),
    "PUT /api/profile": (_url, init) => ({ ok: true, profile: { id: 7, email: "member@example.test", role: "user",
      display_name: "Анна", society_id: null, society: null, theme: "system", telegram_linked: true,
      telegram_username: "anna", telegram_linked_at: null, ...JSON.parse(String(init?.body)) } }) });
    render(<App />);
    await waitFor(() => expect(calls.filter((item) => item.url === "/api/profile" && item.init?.method === "PUT"))
      .toHaveLength(1));
    const put = calls.find((item) => item.url === "/api/profile" && item.init?.method === "PUT");
    expect(JSON.parse(String(put?.init?.body))).toEqual({ timezone: "Asia/Novosibirsk" });
    expect(bearer(calls, "/api/profile")).toBe("Bearer cab-token");
    zone.mockRestore();
  });

  it("пояс устройства тот же, что в учётке: в учётку ничего не уходит", async () => {
    const zone = deviceZone("Europe/Moscow");
    const calls = serve({ ...BASE, "POST /api/auth/telegram": () => ({ ok: true, user: { ...USER, timezone: "Europe/Moscow" },
      token: "cab-token", expires_in: 43200, start_param: null }) });
    render(<App />);
    await screen.findByRole("navigation", { name: "Разделы кабинета" });
    await waitFor(() => expect(calls.some((item) => item.url.startsWith("/api/signals/summary"))).toBe(true));
    expect(calls.some((item) => item.url === "/api/profile" && item.init?.method === "PUT")).toBe(false);
    zone.mockRestore();
  });

  it("несвязанный номер: отказ с путём через сайт, пароля в Telegram нет; код из «Профиля» называет учётку, связывает «Связать»", async () => {
    const calls = serve({
      ...BASE,
      "POST /api/auth/telegram/link": (_url, init) => (JSON.parse(String(init?.body)).confirm
        ? { ok: true, user: USER, token: "linked-token", expires_in: 43200 }
        : { ok: false, link_required: true, detail: "Проверьте, что это ваша учётка.", code: "ABCD-EFGH",
          confirm: { account: "Анна (m***@example.test)", telegram: "Анна (@anna)", materials: 2 } }),
      "POST /api/auth/telegram": () => ({ ok: false, link_required: true,
        detail: "Кабинет в Telegram открыт только участникам платформы." }),
    });
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Кабинет в Telegram" })).toBeInTheDocument();
    expect(screen.getByText("Кабинет в Telegram открыт только участникам платформы.")).toBeInTheDocument();
    expect(screen.queryByLabelText("Пароль")).toBeNull();
    expect(screen.queryByLabelText("Эл. почта")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Открыть платформу" }));
    expect(telegram.app.openLink).toHaveBeenCalledWith(`${window.location.origin}/?screen=mine`);
    const submit = screen.getByRole("button", { name: "Связать" });
    expect(submit).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Код из «Профиля»"), { target: { value: "abcd-efgh" } });
    fireEvent.click(submit);
    const question = await screen.findByRole("heading", { name: "Связать Telegram с учёткой?" });
    expect(question).toHaveFocus();
    expect(screen.getByText("Анна (m***@example.test)")).toBeInTheDocument();
    expect(screen.getByText(/перейдут к этой учётке/)).toBeInTheDocument();
    const preview = calls.filter((item) => item.url === "/api/auth/telegram/link");
    expect(JSON.parse(String(preview[0]?.init?.body))).toEqual({ init_data: telegram.app.initData, code: "ABCDEFGH",
      confirm: false });
    fireEvent.click(screen.getByRole("button", { name: "Связать" }));
    expect(await screen.findByRole("navigation", { name: "Разделы кабинета" })).toBeInTheDocument();
    const links = calls.filter((item) => item.url === "/api/auth/telegram/link");
    expect(JSON.parse(String(links[1]?.init?.body))).toEqual({ init_data: telegram.app.initData, code: "ABCDEFGH",
      confirm: true });
    await waitFor(() => expect(bearer(calls, "/api/signals/summary")).toBe("Bearer linked-token"));
  });

  it("ссылка с кодом не связывает сама: сначала вопрос; «Не связывать» оставляет отказ и путь через сайт", async () => {
    const calls = serve({
      ...BASE,
      "POST /api/auth/telegram": () => ({ ok: false, link_required: true, detail: "Проверьте, что это ваша учётка.",
        code: "ABCD-EFGH", confirm: { account: "Чужой (x***@example.test)", telegram: "Анна (@anna)", materials: 0 } }),
    });
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Связать Telegram с учёткой?" })).toBeInTheDocument();
    expect(screen.getByText("Чужой (x***@example.test)")).toBeInTheDocument();
    expect(screen.queryByText(/перейдут к этой учётке/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Не связывать" }));
    expect(await screen.findByText("Кабинет в Telegram открыт только участникам платформы.")).toBeInTheDocument();
    expect(screen.getByLabelText("Код из «Профиля»")).toBeInTheDocument();
    expect(calls.some((item) => item.url === "/api/auth/telegram/link")).toBe(false);
  });

  it("общество не выбрано: после входа один раз окно «Выберите общество», выбор сохраняется", async () => {
    window.localStorage.clear();
    const calls = serve({ ...BASE,
      "POST /api/auth/telegram": () => ({ ok: true, user: USER, token: "t", expires_in: 43200 }),
      "PUT /api/profile": () => ({ ok: true, profile: { id: 7, email: "member@example.test", role: "user",
        display_name: "Анна", society_id: 1, society: "Общество Север", theme: "system" } }) });
    render(<App />);
    const dialog = await screen.findByRole("dialog", { name: "Выберите общество" });
    fireEvent.change(within(dialog).getByLabelText("Общество"), { target: { value: "1" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Сохранить" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Выберите общество" })).toBeNull());
    const saved = calls.find((item) => item.url === "/api/profile" && item.init?.method === "PUT");
    expect(JSON.parse(String(saved?.init?.body))).toEqual({ society_id: 1 });
  });

  it("кабинет открыт ссылкой на карточку: окно общества её не перебивает", async () => {
    window.localStorage.clear();
    serve({ ...BASE, "POST /api/auth/telegram": () => ({ ok: true, user: USER, token: "t", expires_in: 43200,
      start_param: "s15" }) });
    render(<App />);
    expect(await screen.findByRole("navigation", { name: "Разделы кабинета" })).toBeInTheDocument();
    await new Promise((resolve) => window.setTimeout(resolve, 50));
    expect(screen.queryByRole("dialog", { name: "Выберите общество" })).toBeNull();
  });

  it("«Позже» больше не спрашивает об обществе на этом устройстве", async () => {
    window.localStorage.clear();
    serve({ ...BASE, "POST /api/auth/telegram": () => ({ ok: true, user: USER, token: "t", expires_in: 43200 }) });
    const first = render(<App />);
    const dialog = await screen.findByRole("dialog", { name: "Выберите общество" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Позже" }));
    first.unmount();
    render(<App />);
    expect(await screen.findByRole("navigation", { name: "Разделы кабинета" })).toBeInTheDocument();
    await new Promise((resolve) => window.setTimeout(resolve, 50));
    expect(screen.queryByRole("dialog", { name: "Выберите общество" })).toBeNull();
  });

  it("токен кабинета истёк: пачка ответов 401 даёт один повторный вход по подписи", async () => {
    let logins = 0;
    const expired = () => logins < 2;
    const refused = () => json({ detail: "Not authenticated" }, 401);
    const calls = serve({ ...BASE,
      "POST /api/auth/telegram": () => {
        logins += 1;
        return { ok: true, user: { ...USER, society_id: 1 }, token: `t${logins}`, expires_in: 43200 };
      },
      "GET /api/signals/summary": () => (expired() ? refused() : SUMMARY),
      "GET /api/signals/dictionaries": () => (expired() ? refused() : {}),
      "GET /api/signals": () => (expired() ? refused() : []),
    });
    render(<App />);
    await waitFor(() => expect(bearer(calls, "/api/signals/summary")).toBe("Bearer t2"));
    expect(calls.filter((item) => item.url === "/api/auth/telegram")).toHaveLength(2);
  });

  it("подпись не принята: кабинет просит открыть его заново, без кода и без входа сайта", async () => {
    serve({ ...BASE, "POST /api/auth/telegram": () => json({ detail: "Вход из Telegram не подтверждён." }, 401) });
    render(<App />);
    expect(await screen.findByText("Вход из Telegram не подтверждён.")).toBeInTheDocument();
    expect(screen.queryByLabelText("Код из «Профиля»")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Закрыть кабинет" }));
    expect(telegram.app.close).toHaveBeenCalled();
  });

  it("устаревшую подпись кабинет не шлёт (время подписи строкой, как его отдаёт библиотека Telegram)", async () => {
    uninstallTelegram();
    telegram = installTelegram({ initDataUnsafe: { user: { id: 4242 },
      auth_date: String(Math.floor(Date.now() / 1000) - 7200) } });
    const calls = serve({ ...BASE });
    render(<App />);
    expect(await screen.findByRole("button", { name: "Закрыть кабинет" })).toBeInTheDocument();
    expect(calls.some((item) => item.url === "/api/auth/telegram")).toBe(false);
  });

  it("вкладки меняются касанием с откликом, «Настройки» Telegram ведут в «Профиль»", async () => {
    serve({ ...BASE, "POST /api/auth/telegram": () => ({ ok: true, user: USER, token: "t", expires_in: 43200 }) });
    render(<App />);
    const tabs = await screen.findByRole("navigation", { name: "Разделы кабинета" });
    fireEvent.click(within(tabs).getByRole("button", { name: "Выпуски" }));
    expect(within(tabs).getByRole("button", { name: "Выпуски" })).toHaveAttribute("aria-current", "page");
    expect(await screen.findByText("Октябрь 2026")).toBeInTheDocument();
    expect(telegram.app.HapticFeedback?.selectionChanged).toHaveBeenCalled();
    telegram.settings.click();
    expect(await screen.findByRole("heading", { name: "Профиль" })).toBeInTheDocument();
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

  it("ссылка с чужими данными запуска в адресе не делает обычный браузер кабинетом Telegram", async () => {
    // Библиотека Telegram в обычном браузере разобрала бы данные из адреса, но моста приложения Telegram нет.
    installTelegram({ platform: "android" });
    delete window.TelegramWebviewProxy;
    const calls = serve({ ...BASE, "GET /api/auth/me": () => json({ detail: "Не авторизован" }, 401),
      "GET /api/auth/options": () => ({ self_registration: true }) });
    render(<App />);
    expect(await screen.findByLabelText("Эл. почта")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Кабинет в Telegram" })).toBeNull();
    expect(calls.some((item) => item.url === "/api/auth/telegram")).toBe(false);
  });

  it("адрес раздела «Профиль» открывает вкладку «Профиль» (ссылка «Открыть платформу» из Telegram)", async () => {
    vi.stubGlobal("matchMedia", (query: string) => ({
      matches: query.includes("max-width"), media: query, addEventListener: () => undefined,
      removeEventListener: () => undefined,
    }));
    window.history.replaceState(null, "", "/?screen=mine");
    serve({ ...BASE, "GET /api/auth/me": () => ({ ok: true, user: { ...USER, session_kind: "site" } }) });
    render(<App />);
    const tabs = await screen.findByRole("navigation", { name: "Разделы кабинета" });
    expect(within(tabs).getByRole("button", { name: "Профиль" })).toHaveAttribute("aria-current", "page");
    window.history.replaceState(null, "", "/");
  });

  it("администратору внизу ещё «Решения»: адрес «Обратной связи» открывает их, участнику вкладки нет", async () => {
    vi.stubGlobal("matchMedia", (query: string) => ({
      matches: query.includes("max-width"), media: query, addEventListener: () => undefined,
      removeEventListener: () => undefined,
    }));
    window.history.replaceState(null, "", "/?screen=feedback-journal");
    const waiting = { now: "2026-12-28T09:00:00+00:00", next_slice_at: "2027-01-04T06:00:00+00:00", warnings: [],
      counts: { waiting: 0, applied: 0, rules: 0 }, checks: {}, decisions: [] };
    const routes = (role: string) => ({ ...BASE, "GET /api/auth/me": () => ({ ok: true, user: { ...USER, role, session_kind: "site" } }),
      "GET /api/feedback-journal/waiting": () => waiting });
    serve(routes("admin"));
    const admin = render(<App />);
    let tabs = await screen.findByRole("navigation", { name: "Разделы кабинета" });
    expect(within(tabs).getByRole("button", { name: "Решения" })).toHaveAttribute("aria-current", "page");
    expect(await screen.findByRole("heading", { name: "Решать нечего" })).toBeInTheDocument();
    admin.unmount();

    serve(routes("user"));
    render(<App />);
    tabs = await screen.findByRole("navigation", { name: "Разделы кабинета" });
    expect(within(tabs).getAllByRole("button").map((one) => one.textContent)).toEqual(["Лента", "Материалы", "Профиль", "Выпуски"]);
    expect(within(tabs).getByRole("button", { name: "Лента" })).toHaveAttribute("aria-current", "page");
    window.history.replaceState(null, "", "/");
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
