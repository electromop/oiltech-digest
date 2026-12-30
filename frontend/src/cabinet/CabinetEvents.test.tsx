import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { User } from "../api/types";
import { App } from "../app/App";
import { list, SIGNALS } from "../features/industryEvents/eventFixtures";
import { json } from "../features/industryEvents/eventsTestServer";
import { baseSignal } from "../features/signals/radarTestSupport";
import { summaryThemes } from "../features/signals/showcaseTestServer";
import { FeedTab } from "./FeedTab";

// «Конференции» третьей кнопкой «Ленты» кабинета и адрес раздела, открытый на телефоне.

const USER = { id: 7, email: "member@example.test", role: "user", display_name: "Анна", theme: "system", session_kind: "site",
  bot_username: "oiltech_test_bot", feedback_tab: false, hypothesis_enabled: false, timezone: new Intl.DateTimeFormat().resolvedOptions().timeZone };
const SUMMARY = { total: 0, new_7d: 0, in_digest: 0, with_feedback: 0, merged: 0, matching: 0, themes: [], unrated: 0, months: [], month: "2026-12" };

const CARD = { ...baseSignal, id: 20540, signal_key: "k20540", title_ru: "Буровая установка показана в Абу-Даби", theme: "Бурение", score: 82,
  otbor_decision: "accept", participants_json: [{ name: "SLB", quote: "", verified: true }] };

function narrow() {
  vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("max-width"), media: query, addEventListener: () => undefined,
    removeEventListener: () => undefined, addListener: () => undefined, removeListener: () => undefined }));
}

describe("«Конференции» в «Ленте» кабинета", () => {
  let calls: string[];
  let cards: typeof CARD[];
  beforeEach(() => {
    calls = [];
    cards = [CARD];
    narrow();
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      calls.push(url);
      if (url.startsWith("/api/auth/me")) return json({ ok: true, user: USER });
      if (url.startsWith("/api/industry-events/") && url.endsWith("/signals")) return json({ ok: true, signals: SIGNALS });
      if (url.startsWith("/api/industry-events")) return json(list());
      const found = url.includes(encodeURIComponent("#20540")) || url.includes("company=SLB") ? cards : [];
      if (url.startsWith("/api/signals/summary")) return json({ ...SUMMARY, total: found.length, matching: found.length, themes: summaryThemes(found) });
      if (url.startsWith("/api/signals/dictionaries")) return json({});
      if (url.startsWith("/api/signals")) return json(found);
      return json({ ok: true, written: 1 });
    }));
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    window.history.replaceState(null, "", "/");
  });

  it("третья кнопка рядом с лентами открывает раздел", async () => {
    render(<App />);
    expect(await screen.findByRole("button", { name: "Бизнес-лента" })).toHaveAttribute("aria-pressed", "true");
    expect(calls.some((url) => url.startsWith("/api/industry-events"))).toBe(false);
    expect(screen.getByRole("button", { name: "Технологический радар" })).toHaveTextContent("Радар");
    fireEvent.click(screen.getByRole("button", { name: "Конференции" }));
    expect(await screen.findByRole("tab", { name: "Впереди 5" })).toBeInTheDocument();
  });

  // Адрес раздела ведёт сразу в него; сигнал прошедшего мероприятия открыт карточкой.
  async function openSignal() {
    window.history.replaceState(null, "", "/?screen=industry-events");
    render(<App />);
    fireEvent.click(await screen.findByRole("tab", { name: "Прошли 2" }));
    fireEvent.click(screen.getAllByRole("button", { name: /^Октябрь 2026/ })[0]);
    fireEvent.click(screen.getByRole("button", { name: "12 сигналов" }));
    // Safari фокус на ссылку по нажатию не ставит: его ставит сам экран.
    fireEvent.click(await screen.findByRole("link", { name: "Открыть карточку №20540" }));
  }

  it("сигнал открывается карточкой, «Назад» возвращает в раздел на то же место", async () => {
    const jump = vi.spyOn(window, "scrollTo").mockImplementation(() => undefined);
    vi.stubGlobal("scrollY", 640);
    await openSignal();
    expect(await screen.findByRole("dialog", { name: CARD.title_ru })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Назад/ }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("button", { name: "Конференции" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("tab", { name: "Прошли 2" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("link", { name: "Открыть карточку №20540" })).toHaveFocus();
    expect(jump).toHaveBeenLastCalledWith(0, 640);
    jump.mockRestore();
  });

  it("компания в карточке открывает её сигналы, а не возвращает в раздел", async () => {
    await openSignal();
    const card = await screen.findByRole("dialog", { name: CARD.title_ru });
    fireEvent.click(within(card).getAllByRole("button", { name: "SLB" })[0]);
    await waitFor(() => expect(calls.some((url) => url.startsWith("/api/signals?") && url.includes("company=SLB"))).toBe(true));
    // Карточка в сигналах компании тоже есть, но сама она поверх списка не раскрывается.
    await act(async () => { await new Promise((done) => setTimeout(done, 50)); });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("button", { name: "Бизнес-лента" })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(screen.getByRole("button", { name: "Конференции" }));
    expect(screen.getByRole("link", { name: "Открыть карточку №20540" })).toBeInTheDocument();
  });

  it("пока выяснялась витрина карточки из ссылки, человек ушёл в «Конференции»: там он и остаётся", async () => {
    let answer: (rows: unknown[]) => void = () => undefined;
    const asked = new Promise<Response>((resolve) => { answer = (rows) => resolve(json(rows)); });
    const usual = window.fetch;
    vi.stubGlobal("fetch", vi.fn((input: RequestInfo | URL) => (
      String(input).startsWith("/api/signals?") && String(input).includes("evidence_limit=0") ? asked : usual(input))));
    render(<FeedTab user={USER as User} isAdmin={false} hypothesisEnabled={false} onUnauthorized={() => undefined} showToast={() => undefined} openCard={20541} />);
    fireEvent.click(screen.getByRole("button", { name: "Конференции" }));
    await screen.findByRole("tab", { name: "Впереди 5" });
    await act(async () => { answer([]); await asked; });
    expect(screen.getByRole("button", { name: "Конференции" })).toHaveAttribute("aria-pressed", "true");
  });

  it("карточка не нашлась: видна пустая выборка ленты, кнопка «Конференции» возвращает на то же место", async () => {
    cards = [];
    await openSignal();
    await waitFor(() => expect(calls.some((url) => url.startsWith("/api/signals/summary") && url.includes(encodeURIComponent("#20540")))).toBe(true));
    expect(screen.getByRole("button", { name: "Бизнес-лента" })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(screen.getByRole("button", { name: "Конференции" }));
    expect(screen.getByRole("link", { name: "Открыть карточку №20540" })).toBeInTheDocument();
  });
});
