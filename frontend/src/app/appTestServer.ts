import { vi } from "vitest";
import type { Source, SourceHealth, User } from "../api/types";
import { answer, material } from "../features/materials/materialsTestSupport";

// Подставной сервер платформы для проверок приложения целиком: вход, обе витрины, источники, выпуски, материалы и
// решения. Ответ берётся у первого подходящего пути из своих ответов проверки, затем из общих.

export type Route = (url: URL, init?: RequestInit) => unknown;
export type Call = { method: string; url: URL; body: unknown };

export const ADMIN: User = {
  id: 3, email: "admin@example.test", role: "admin", display_name: "Борис", society_id: 1, theme: "light", feedback_tab: true,
  session_kind: "site", bot_username: "oiltech_test_bot", timezone: new Intl.DateTimeFormat().resolvedOptions().timeZone,
} as User;
export const MEMBER: User = { ...ADMIN, id: 8, email: "member@example.test", role: "user", display_name: "Анна", feedback_tab: false };

const SOURCE: Source = {
  id: 1, name: "Вестник бурения", enabled: true, url: "https://drilling.example", rss_url: null, parse_strategy: "rss", source_type: "News",
  update_frequency: "ежедневно", listing_url: null, listing_strategy: null, listing_selector: null, article_link_selector: null,
  article_date_selector: null, network_region: "auto", network_profile: "direct", last_ru_probe_status: null, last_external_probe_status: null,
  external_required_reason: null, external_cooldown_until: null, last_seen_article_url: null, last_seen_published_at: null, archived_at: null,
};
const healthy = (id: number): SourceHealth => ({ id, verdict: "ok", articles: 20, articles_30d: 5, last_article_at: "2026-12-30T10:00:00Z", watch_verdict: "ok" });

// Месяцы витрины: прошлый ещё открыт для отметок.
const MONTHS = [
  { month: "2027-01", open: true, open_until: null },
  { month: "2026-12", open: true, open_until: "2027-01-10" },
  { month: "2026-11", open: false, open_until: null },
];

export const COMMON: Record<string, Route> = {
  "/api/signals/summary": (url) => ({ total: 0, new_7d: 0, in_digest: 0, with_feedback: 0, merged: 0, matching: 0, unrated: 0, themes: [],
    months: MONTHS, month: url.searchParams.get("month") ?? "2027-01" }),
  "/api/signals/search-health": () => ({ search_health: null }),
  "/api/signals/dictionaries": () => ({}),
  "/api/signals": () => [],
  "/api/source-health": () => [healthy(1), { ...healthy(2), watch_verdict: "feed_failed", watch_reason: "код 404" }],
  "/api/sources": () => [SOURCE, { ...SOURCE, id: 2, name: "Обзор промысла" }],
  "/api/feed-window": () => ({ months: ["2026-12", "2027-01"], month: null, read_only: false, rollover_day: 11, next_issue: null,
    archive: [{ month: "2026-11", articles: 500, digest: 24 }, { month: "2026-10", articles: 450, digest: 12 }] }),
  "/api/articles": () => [],
  "/api/digest-content": () => ({ title: "Выпуск", news: [], sections: [], cover: { highlights: [] } }),
  "/api/digest-preview.pdf": () => new Response(new Blob(["%PDF-1.7"], { type: "application/pdf" }), { headers: { "Content-Type": "application/pdf" } }),
  "/api/monthly-digests/": () => new Response(JSON.stringify({ detail: "Черновика нет" }), { status: 404 }),
  "/api/documents": () => ({ ok: true, documents: [] }),
  "/api/materials/mine": () => answer([
    material({ id: 31, title: "Буровой подрядчик сменил владельца", signal_id: 101, created_at: "2026-12-29T10:00:00+03:00" }),
    material({ id: 12, title: "Испытание насоса на промысле", signal_id: 102, created_at: "2026-12-10T10:00:00+03:00" }),
  ]),
  "/api/cabinet/issues": () => ({ ok: true, issues: [{ month: "2026-11", label: "ноябрь 2026", materials: 24 }] }),
  "/api/feedback-journal/waiting": () => ({ now: "2027-01-01T12:00:00+03:00", next_slice_at: "2027-01-04T09:00:00+03:00", warnings: [], edit_days: 30,
    edits_later: 0, counts: { waiting: 0, applied: 0, rules: 0 }, checks: {}, decisions: [] }),
};

function reply(body: unknown): Response {
  return body instanceof Response ? body : new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json" } });
}

export function serveApp(own: Record<string, Route> = {}, user: User | null = ADMIN): Call[] {
  const calls: Call[] = [];
  const routes: Record<string, Route> = {
    ...own,
    "/api/auth/me": () => (user ? { ok: true, user } : new Response(JSON.stringify({ detail: "Not authenticated" }), { status: 401 })),
    ...COMMON,
    ...own,
  };
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), window.location.origin);
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
    calls.push({ method: (init?.method ?? "GET").toUpperCase(), url, body });
    const path = Object.keys(routes).find((one) => url.pathname === one || (one.endsWith("/") && url.pathname.startsWith(one)));
    return reply(path ? await routes[path](url, init) : { ok: true });
  }));
  return calls;
}

// Ширина окна: телефонная раскладка приложения включается до 720 px. Ответ меняет ширину, как поворот телефона.
export function screenWidth(phone: boolean): (phone: boolean) => void {
  let narrow = phone;
  const heard = new Set<() => void>();
  vi.stubGlobal("matchMedia", (query: string) => ({ get matches() { return narrow && query.includes("max-width"); }, media: query,
    addEventListener: (_event: string, call: () => void) => heard.add(call), removeEventListener: (_event: string, call: () => void) => heard.delete(call),
    addListener: () => undefined, removeListener: () => undefined }));
  return (next) => {
    narrow = next;
    heard.forEach((call) => call());
  };
}
