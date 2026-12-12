import { apiFetch } from "./client";
import type { FeedWindowPayload, PeriodStats } from "./types";

// Открытые месяцы окна и прошлые месяцы для переключателя «Архив».
export function getFeedWindow() {
  return apiFetch<FeedWindowPayload>("/api/feed-window");
}

function periodQuery(since: string, until: string): string {
  return new URLSearchParams({ since, until }).toString();
}

// «Статистика» за период: дни по Москве, since и until включительно, ГГГГ-ММ-ДД.
export function getPeriodStats(since: string, until: string) {
  return apiFetch<PeriodStats>(`/api/stats/period?${periodQuery(since, until)}`);
}

// Та же «Статистика» книгой Excel: ссылка скачивания, сессия сайта идёт кукой.
export function periodExportUrl(since: string, until: string): string {
  return `/api/stats/period/export?${periodQuery(since, until)}`;
}
