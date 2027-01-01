import { apiFetch } from "./client";

// Колокольчик. Текст и состояние строки собирает сервер. state: due дело со сроком, горит, пока его не сделали, срок не
// вышел и строку не убрали; new сообщение, которого ещё не видели; seen уже видели; past погасло само.
export type Notice = {
  id: number;
  kind: "close" | "decide" | "issue" | "material" | "sources";
  at: string;
  title: string;
  text: string;
  lines: Array<{ name: string; state: string }>;
  // Срок дела, пока оно горит: сколько осталось, последний день словами и сам момент.
  left: string | null;
  until: string | null;
  deadline: string | null;
  // phone: раздел есть и в кабинете.
  action: { label: string; url: string; phone: boolean } | null;
  state: "due" | "new" | "seen" | "past";
};

export type Notices = { now: string; count: number; items: Notice[] };
export type NoticeAction = "seen" | "remove" | "restore";

export const getNotices = () => apiFetch<Notices>("/api/notifications");

export const actOnNotices = (action: NoticeAction, ids: number[]) =>
  apiFetch<Notices>(`/api/notifications/${action}`, { method: "POST", body: JSON.stringify({ ids }) });
