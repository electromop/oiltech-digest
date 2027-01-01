import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { MacArticle, MacOverview, MacSite } from "../../api/macCollector";
import { MacCollectorPanel, macSiteResult, macState } from "./MacCollectorPanel";

const site = (changes: Partial<MacSite> = {}): MacSite => ({
  host: "journal.example", feeds: 11, added: 0, trouble: null, seen: true, ...changes,
});

const article = (changes: Partial<MacArticle> = {}): MacArticle => ({
  title: "Оператор закончил первую автономную скважину", url: "https://journal.example/first", source: "Журнал, бурение",
  published_at: "2026-12-28T00:00:00+00:00", collected_at: "2026-12-30T17:01:00+00:00", state: "feed", ...changes,
});

const overview = (changes: Partial<MacOverview> = {}): MacOverview => ({
  key: { paused_at: null, last_seen_at: "2026-12-30T17:20:00+00:00" },
  last: { started_at: "2026-12-30T17:00:00+00:00", running: false, added: 3 },
  sites: [site({ added: 3 }), site({ host: "company.example", feeds: 1, trouble: "сайт отказал, код 403" })],
  articles: [article(), article({ title: "Ещё не решено", url: "https://journal.example/second", state: "waiting" })],
  stale: false,
  ...changes,
});

const calls: [string, string][] = [];
let current: MacOverview;
let refusal = 0;

beforeEach(() => {
  calls.length = 0;
  current = overview();
  refusal = 0;
  vi.stubGlobal("fetch", vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const [url, method] = [String(input), init?.method ?? "GET"];
    calls.push([method, url]);
    if (refusal) return Promise.resolve(new Response(JSON.stringify({ detail: "нельзя" }), { status: refusal }));
    if (url.endsWith("/key") && method === "POST") return Promise.resolve(new Response(JSON.stringify({ key: "mac_secret" })));
    if (url.endsWith("/overview")) return Promise.resolve(new Response(JSON.stringify(current)));
    return Promise.resolve(new Response(JSON.stringify({ ok: true })));
  }));
});

afterEach(() => vi.unstubAllGlobals());

function renderPanel() {
  const onError = vi.fn();
  const view = render(<MacCollectorPanel onError={onError} showToast={() => {}} />);
  return { user: userEvent.setup(), onError, ...view };
}

describe("блок «Сбор с Mac»", () => {
  it("говорит в одной строке, что принёс последний сбор и какой сайт не открылся", async () => {
    renderPanel();
    expect(await screen.findByText(/^Последний сбор .*, 3 новые статьи, сбой на company\.example$/)).toBeVisible();
    expect(screen.getByText("сайт отказал, код 403")).toBeInTheDocument();
  });

  it("показывает сами статьи: куда ведут, откуда, когда вышли и что с ними на платформе", async () => {
    renderPanel();
    const link = await screen.findByRole("link", { name: "Оператор закончил первую автономную скважину", hidden: true });
    expect(link).toHaveAttribute("href", "https://journal.example/first");
    const cells = [...link.closest("tr")!.cells].map((cell) => cell.textContent);
    expect(cells).toEqual(["Оператор закончил первую автономную скважину", "Журнал, бурение", "28.12.2026", "в ленте"]);
    expect(screen.getByText("на отборе")).toBeInTheDocument();
  });

  it("без статей таблицы нет", async () => {
    current = overview({ articles: [] });
    renderPanel();
    await screen.findByText("Сбор с Mac");
    expect(screen.queryByRole("table", { hidden: true })).toBeNull();
  });

  it("когда открылись все сайты, пишет, что сбор работает", () => {
    const state = macState(overview({ sites: [site({ added: 3 }), site({ host: "company.example" })] }));
    expect(state).toEqual({ text: expect.stringMatching(/^Работает, последний сбор .*, 3 новые статьи$/), tone: "quiet" });
  });

  it.each([
    [{ key: null }, "Ключ программе не выдан", "warn"],
    [{ last: null }, "Программа ещё ни разу не собирала", "warn"],
    [{ key: { ...overview().key!, paused_at: "2026-12-30T17:00:00+00:00" } }, "Выключен", "warn"],
    [{ stale: true }, "Больше трёх дней без новостей", "bad"],
  ])("о беде говорит прямо: %#", (changes, text, tone) => {
    const state = macState(overview(changes as Partial<MacOverview>));
    expect(state.tone).toBe(tone);
    expect(state.text).toContain(text);
  });

  it("идущий сбор не выдаёт за законченный", () => {
    const going = (added: number) => macState(overview({ last: { ...overview().last!, running: true, added } })).text;
    expect([going(0), going(2)]).toEqual(["Идёт сбор, нового пока нет", "Идёт сбор, 2 новые статьи"]);
  });

  it("перечисляет не открывшиеся сайты по-русски", () => {
    const closed = ["a.example", "b.example", "c.example"].map((host) => site({ host, trouble: "сайт не открылся" }));
    expect(macState(overview({ sites: closed })).text).toMatch(/сбой на a\.example, b\.example и c\.example$/);
  });

  it("называет исход каждого сайта словами", () => {
    expect(macSiteResult(site({ added: 1 }))).toEqual({ text: "1 новая статья", tone: "fresh" });
    expect(macSiteResult(site())).toEqual({ text: "нового нет", tone: "quiet" });
    expect(macSiteResult(site({ added: 2, trouble: "1 из 11 лент не открылись" }))).toEqual({ text: "1 из 11 лент не открылись", tone: "bad" });
    expect(macSiteResult(site({ seen: false }))).toEqual({ text: "ещё не открывали", tone: "quiet" });
  });

  it("показывает новый ключ один раз и предупреждает о прежнем", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    const { user } = renderPanel();
    await user.click(await screen.findByText("Сбор с Mac"));
    await user.click(screen.getByRole("button", { name: "Выдать новый ключ" }));
    expect(confirm).toHaveBeenCalledWith(expect.stringContaining("Прежний ключ сразу перестанет действовать"));
    expect(await screen.findByLabelText(/^Ключ показан один раз/)).toHaveValue("mac_secret");
  });

  it("после выдачи первого ключа блок остаётся раскрытым: ключ показан один раз", async () => {
    current = overview({ key: null, last: null, articles: [] });
    const { user, container } = renderPanel();
    await screen.findByText("Ключ программе не выдан");
    current = overview({ last: null, articles: [] });
    await user.click(screen.getByRole("button", { name: "Выдать ключ" }));
    await screen.findByText("Программа ещё ни разу не собирала");
    expect(screen.getByLabelText(/^Ключ показан один раз/)).toHaveValue("mac_secret");
    expect(container.querySelector("details")).toHaveAttribute("open");
  });

  it("выключает сбор и отзывает ключ только после подтверждения", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(false);
    const { user } = renderPanel();
    await user.click(await screen.findByText("Сбор с Mac"));
    await user.click(screen.getByRole("button", { name: "Выключить" }));
    await waitFor(() => expect(calls).toContainEqual(["PUT", "/api/mac-collector/paused"]));
    await user.click(screen.getByRole("button", { name: "Отозвать ключ" }));
    expect(calls.some(([method]) => method === "DELETE")).toBe(false);
  });

  it("не загрузился: причину видно, пустого блока нет", async () => {
    refusal = 500;
    const { container, onError } = renderPanel();
    await waitFor(() => expect(onError).toHaveBeenCalledWith(expect.anything(), "Не удалось загрузить сбор с Mac"));
    expect(container).toBeEmptyDOMElement();
  });
});
