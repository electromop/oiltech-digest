import { apiFetch } from "./client";

// Сбор с Mac: страницы сайтов, которые отказывают серверу, приносит программа «Добор новостей» на компьютере администратора.

// Сайт целиком: лент на нём бывает много, а открывается и отказывает он весь. added: новые статьи последнего прохода;
// trouble: что не так, словами; seen: программа здесь уже была.
export type MacSite = { host: string; feeds: number; added: number; trouble: string | null; seen: boolean };

// Принесённая статья. feed: в ленте; waiting: «Отбор» ещё не решил; out: в ленту не попала.
export type MacArticle = {
  title: string;
  url: string;
  source: string;
  published_at: string | null;
  collected_at: string;
  state: "feed" | "waiting" | "out";
};

export type MacOverview = {
  key: { issued_at: string; paused_at: string | null; last_seen_at: string | null; app_version: string | null } | null;
  last: { id: number; manual: boolean; started_at: string; finished_at: string | null; added: number } | null;
  sites: MacSite[];
  articles: MacArticle[];
  // Дольше трёх дней ни одной ленты: программа молчит или VPN выключен.
  stale: boolean;
};

export function macOverview() {
  return apiFetch<MacOverview>("/api/mac-collector/overview");
}

export function issueMacKey() {
  return apiFetch<{ key: string }>("/api/mac-collector/key", { method: "POST" });
}

export function revokeMacKey() {
  return apiFetch<{ ok: boolean }>("/api/mac-collector/key", { method: "DELETE" });
}

export function pauseMac(paused: boolean) {
  return apiFetch<{ ok: boolean }>("/api/mac-collector/paused", { method: "PUT", body: JSON.stringify({ paused }) });
}
