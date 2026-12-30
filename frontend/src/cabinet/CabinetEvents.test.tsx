import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../app/App";
import { list, SIGNALS } from "../features/industryEvents/eventFixtures";
import { json } from "../features/industryEvents/eventsTestServer";

// «Конференции» третьей кнопкой «Ленты» кабинета и адрес раздела, открытый на телефоне.

const USER = { id: 7, email: "member@example.test", role: "user", display_name: "Анна", theme: "system", session_kind: "site",
  bot_username: "oiltech_test_bot", feedback_tab: false, hypothesis_enabled: false, timezone: new Intl.DateTimeFormat().resolvedOptions().timeZone };
const SUMMARY = { total: 0, new_7d: 0, in_digest: 0, with_feedback: 0, merged: 0, matching: 0, themes: [], unrated: 0, months: [], month: "2026-12" };

function narrow() {
  vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("max-width"), media: query, addEventListener: () => undefined,
    removeEventListener: () => undefined, addListener: () => undefined, removeListener: () => undefined }));
}

describe("«Конференции» в «Ленте» кабинета", () => {
  let calls: string[];
  beforeEach(() => {
    calls = [];
    narrow();
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      calls.push(url);
      if (url.startsWith("/api/auth/me")) return json({ ok: true, user: USER });
      if (url.startsWith("/api/industry-events/") && url.endsWith("/signals")) return json({ ok: true, signals: SIGNALS });
      if (url.startsWith("/api/industry-events")) return json(list());
      if (url.startsWith("/api/signals/summary")) return json(SUMMARY);
      if (url.startsWith("/api/signals/dictionaries")) return json({});
      if (url.startsWith("/api/signals")) return json([]);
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

  it("адрес раздела на телефоне ведёт сразу в него, сигнал открывается карточкой в ленте", async () => {
    window.history.replaceState(null, "", "/?screen=industry-events");
    render(<App />);
    fireEvent.click(await screen.findByRole("tab", { name: "Прошли 2" }));
    fireEvent.click(screen.getAllByRole("button", { name: /^Октябрь 2026/ })[0]);
    fireEvent.click(screen.getByRole("button", { name: "12 сигналов" }));
    fireEvent.click(await screen.findByRole("link", { name: "Открыть карточку №20540" }));
    await waitFor(() => expect(calls.some((url) => url.startsWith("/api/signals?") && url.includes(encodeURIComponent("#20540")))).toBe(true));
    expect(screen.getByRole("button", { name: "Конференции" })).toHaveAttribute("aria-pressed", "false");
  });
});
