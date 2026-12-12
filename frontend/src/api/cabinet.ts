import { apiFetch } from "./client";
import type { AuthResponse, ThemePreference, User } from "./types";

// Кабинет: вход из Telegram по подписи и связка с учёткой кодом из «Профиля», учётка, материалы, выпуски, события
// интереса.

export type CabinetSession = AuthResponse & { token: string; expires_in: number; start_param?: string | null };

// С какой учёткой будет связка: имя и почта не целиком, свой Telegram, сколько материалов из бота перейдёт.
export type LinkConfirmation = { account: string; telegram: string; materials: number };

// Ответ без токена: отказ «нужна связка» или, если пришёл код связки, вопрос «связать с этой учёткой?».
export type LinkRefusal = {
  ok: false;
  link_required: true;
  detail: string;
  start_param?: string | null;
  code?: string;
  confirm?: LinkConfirmation;
};

export type TelegramLoginResponse = CabinetSession | LinkRefusal;

export type LinkCode = { ok: true; code: string; start_param: string; link: string | null; expires_in: number };

export function telegramLogin(initData: string) {
  return apiFetch<TelegramLoginResponse>("/api/auth/telegram", {
    method: "POST",
    body: JSON.stringify({ init_data: initData }),
  });
}

// Связка кодом из «Профиля»: без confirm сервер только называет учётку кода, с confirm связывает и открывает кабинет.
export function telegramLink(initData: string, code: string, confirm = false) {
  return apiFetch<TelegramLoginResponse>("/api/auth/telegram/link", {
    method: "POST",
    body: JSON.stringify({ init_data: initData, code, confirm }),
  });
}

// Одноразовый код связки для вошедшей учётки (на сайте). Вход на сайт был давно: сервер отвечает 428, и код выдаётся
// с паролем ещё раз.
export function createLinkCode(password?: string) {
  return apiFetch<LinkCode>("/api/auth/telegram/link-code", {
    method: "POST",
    ...(password ? { body: JSON.stringify({ password }) } : {}),
  });
}

export function telegramLogout() {
  return apiFetch<{ ok: boolean }>("/api/auth/telegram/logout", { method: "POST" });
}

export function unlinkTelegram() {
  return apiFetch<{ ok: boolean; unlinked: boolean }>("/api/auth/telegram", { method: "DELETE" });
}

export function unlinkUserTelegram(userId: number) {
  return apiFetch<{ ok: boolean; unlinked: boolean }>(`/api/users/${userId}/telegram`, { method: "DELETE" });
}

// --- учётка и общества -------------------------------------------------------------------------------------------

export type Society = { id: number; name: string; members?: number; created_at?: string };

export type Profile = {
  id: number;
  email: string;
  role: "admin" | "user";
  display_name: string | null;
  society_id: number | null;
  society: string | null;
  theme: ThemePreference;
  telegram_linked: boolean;
  telegram_username: string | null;
  telegram_linked_at: string | null;
};

export function getProfile() {
  return apiFetch<{ ok: boolean; profile: Profile; societies: Society[] }>("/api/profile");
}

export function updateProfile(patch: { display_name?: string; society_id?: number | null; theme?: ThemePreference }) {
  return apiFetch<{ ok: boolean; profile: Profile }>("/api/profile", { method: "PUT", body: JSON.stringify(patch) });
}

export function listSocieties() {
  return apiFetch<{ ok: boolean; societies: Society[] }>("/api/societies");
}

export function createSociety(name: string) {
  return apiFetch<{ ok: boolean; society: Society }>("/api/societies", { method: "POST", body: JSON.stringify({ name }) });
}

export function renameSociety(id: number, name: string) {
  return apiFetch<{ ok: boolean; society: Society }>(`/api/societies/${id}`, {
    method: "PATCH",
    body: JSON.stringify({ name }),
  });
}

export function deleteSociety(id: number) {
  return apiFetch<{ ok: boolean }>(`/api/societies/${id}`, { method: "DELETE" });
}

// --- материалы ----------------------------------------------------------------------------------------------------

export type MaterialStep = {
  step: "sent" | "otbor" | "signal" | "issue";
  state: "done" | "waiting" | "stopped";
  label: string;
  at?: string | null;
  signal_id?: number;
  month?: string;
};

export type CabinetMaterial = {
  id: number;
  kind: "link" | "file" | "event";
  kind_label: string;
  title: string;
  description: string;
  url: string | null;
  companies: string[];
  verdict: string;
  verdict_label: string;
  verdict_comment: string | null;
  has_file: boolean;
  file_name: string | null;
  author: string;
  signal_id: number | null;
  created_at: string | null;
  origin: "bot" | "cabinet";
  path: MaterialStep[];
};

export type Verdict = { value: string; label: string };

export function getMyMaterials(scope: "mine" | "all" = "mine", offset = 0) {
  const params = new URLSearchParams({ scope, offset: String(offset), limit: "50" });
  return apiFetch<{ ok: boolean; materials: CabinetMaterial[]; total: number; verdicts: Verdict[] }>(
    `/api/materials/mine?${params.toString()}`,
  );
}

export type MaterialForm = {
  kind: "link" | "file" | "event";
  url?: string;
  title: string;
  description: string;
  companies: string[];
  verdict: string;
  verdict_comment?: string;
};

export function submitMaterial(material: MaterialForm, clientKey: string, file?: File | null) {
  const form = new FormData();
  form.set("material", JSON.stringify(material));
  form.set("client_key", clientKey);
  if (file) form.set("file", file);
  return apiFetch<{ ok: boolean; created: boolean; material: { id: number; title: string } }>("/api/materials", {
    method: "POST",
    body: form,
  });
}

// --- выпуски и скачивание -----------------------------------------------------------------------------------------

export type ClosedIssue = { month: string; label: string; materials: number };

export function getIssues() {
  return apiFetch<{ ok: boolean; issues: ClosedIssue[] }>("/api/cabinet/issues");
}

export function createDownload(kind: string, ref: string) {
  return apiFetch<{ ok: boolean; url: string; file_name: string; expires_in: number }>("/api/downloads", {
    method: "POST",
    body: JSON.stringify({ kind, ref }),
  });
}

// --- интерес ------------------------------------------------------------------------------------------------------

export type InterestEvent = { kind: "open_cabinet" | "open_card" | "share_card"; signal_id?: number };

export function sendInterestEvents(events: InterestEvent[]) {
  return apiFetch<{ ok: boolean; written: number }>("/api/interest/events", {
    method: "POST",
    body: JSON.stringify({ events }),
  });
}

export type InterestWeek = {
  week: string;
  people: number;
  kinds: Record<string, number>;
  places: Record<string, number>;
  after_launch: boolean;
};

export type InterestAverage = { weeks: number; people?: number; feedback_saved?: number; digest_mark?: number; material_sent?: number };

export type InterestSummary = {
  ok: boolean;
  launch_date: string | null;
  kinds: Record<string, string>;
  weeks: InterestWeek[];
  societies: Array<{ society: string; people: number; actions: number }>;
  before_after: { before: InterestAverage; after: InterestAverage } | null;
};

export function getInterestSummary(weeks = 12) {
  return apiFetch<InterestSummary>(`/api/interest/summary?weeks=${weeks}`);
}

export type { User };
