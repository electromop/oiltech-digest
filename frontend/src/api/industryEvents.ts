import { apiFetch } from "./client";

// Раздел «Конференции»: отраслевые мероприятия, их сигналы и отметки «Я собираюсь».

export type SignalStep = "strong" | "useful" | "watch" | "weak" | "none";

export type IndustryEvent = {
  id: number;
  name: string;
  short: string;
  // Записи разных лет одного мероприятия связаны именем серии.
  series: string;
  starts_on: string | null;
  ends_on: string | null;
  // Точных дат нет, известен месяц: «2027-09».
  month: string | null;
  city: string | null;
  country: string | null;
  // Долгота и широта города; города нет в справочнике: null.
  point: [number, number] | null;
  venue: string | null;
  organizer: string | null;
  theme: string;
  site: string;
  register: string | null;
  note: string | null;
  checked_on: string | null;
  past: boolean;
  // Отметка «Я собираюсь» вошедшего человека.
  planned: boolean;
  // Публикации о мероприятии ещё ищутся: запись только что поправили.
  linking: boolean;
  // У прошедшего: сигналов в лентах и остальных публикаций.
  signals: number;
  others: number;
  // Только администратору: как мероприятие пишут в публикациях.
  variants?: string[];
};

export type EventList = {
  // День по Москве, от него считается «через сколько».
  today: string;
  can_edit: boolean;
  events: IndustryEvent[];
  themes: string[];
  countries: string[];
};

export type EventSignal = {
  id: number;
  title: string;
  summary: string;
  step: SignalStep;
  score: number | null;
  showcase: "business" | "technology";
  source: string | null;
  date: string;
};

export type EventFields = Pick<IndustryEvent, "name" | "short" | "series" | "starts_on" | "ends_on" | "month" | "city" | "country"
  | "venue" | "organizer" | "theme" | "site" | "register" | "note" | "checked_on"> & { variants: string[] };

const ROOT = "/api/industry-events";

export function getIndustryEvents() {
  return apiFetch<EventList>(ROOT);
}

export function saveIndustryEvent(fields: EventFields, id: number | null) {
  return apiFetch<{ event: IndustryEvent }>(id === null ? ROOT : `${ROOT}/${id}`, {
    method: id === null ? "POST" : "PUT",
    body: JSON.stringify(fields),
  });
}

export function deleteIndustryEvent(id: number) {
  return apiFetch<{ ok: boolean }>(`${ROOT}/${id}`, { method: "DELETE" });
}

export function getEventSignals(id: number) {
  return apiFetch<{ signals: EventSignal[] }>(`${ROOT}/${id}/signals`);
}

export function setEventPlan(id: number, planned: boolean) {
  return apiFetch<{ planned: boolean }>(`${ROOT}/${id}/plan`, { method: planned ? "PUT" : "DELETE" });
}

// Файлы: «my.ics» и «my.xlsx» свои мероприятия, «12.ics» одно мероприятие. Вид файла для одноразовой ссылки кабинета.
export const EVENT_FILES = "industry_events";
export const eventFileUrl = (ref: string) => `${ROOT}/files/${ref}`;
