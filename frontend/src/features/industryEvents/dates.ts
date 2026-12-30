import type { IndustryEvent } from "../../api/industryEvents";
import { count } from "./model";

// Слова о датах мероприятия. Дата всегда с месяцем: одни числа («6-9») человек не поймёт. День по Москве приходит с сервера.

type Dates = Pick<IndustryEvent, "starts_on" | "ends_on" | "month">;

const OF_MONTH = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"];
const MONTH = ["Январь", "Февраль", "Март", "Апрель", "Май", "Июнь", "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь"];
const SHORT = ["янв", "фев", "мар", "апр", "май", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"];

const parts = (iso: string) => iso.split("-").map(Number) as [number, number, number];
const stamp = (iso: string) => {
  const [year, month, day] = parts(iso);
  return Date.UTC(year, month - 1, day);
};

export const daysBetween = (from: string, to: string) => Math.round((stamp(to) - stamp(from)) / 86_400_000);

// Месяц записи «2027-04»; даты не объявлены: пусто.
export const monthKey = (e: Dates) => (e.starts_on ? e.starts_on.slice(0, 7) : e.month) ?? "";
// Порядок по дате начала: известен только месяц после дат этого месяца, без даты последним.
export const orderKey = (e: Dates) => e.starts_on ?? (e.month ? `${e.month}-99` : "9999");
export const monthTitle = (key: string) => MONTH[Number(key.slice(5, 7)) - 1];
export const shortMonth = (key: string) => SHORT[Number(key.slice(5, 7)) - 1];
export const daysIn = (key: string) => new Date(Date.UTC(Number(key.slice(0, 4)), Number(key.slice(5, 7)), 0)).getUTCDate();

export function shiftMonth(key: string, months: number): string {
  const at = Number(key.slice(0, 4)) * 12 + Number(key.slice(5, 7)) - 1 + months;
  return `${Math.floor(at / 12)}-${String((at % 12) + 1).padStart(2, "0")}`;
}

// «12 апреля» и «12 апреля 2027».
export const dayOfMonth = (iso: string) => `${Number(iso.slice(8))} ${OF_MONTH[Number(iso.slice(5, 7)) - 1]}`;
export const fullDay = (iso: string) => `${dayOfMonth(iso)} ${iso.slice(0, 4)}`;

// «12-15 апреля 2027», «30 марта - 2 апреля 2027», «Сентябрь 2027, числа не названы».
export function fullRange(e: Dates): string {
  if (!e.starts_on || !e.ends_on) return e.month ? `${monthTitle(e.month)} ${e.month.slice(0, 4)}, числа не названы` : "дата не объявлена";
  if (e.starts_on.slice(0, 4) !== e.ends_on.slice(0, 4)) return `${fullDay(e.starts_on)} - ${fullDay(e.ends_on)}`;
  return `${withoutYear(e.starts_on, e.ends_on)} ${e.ends_on.slice(0, 4)}`;
}

// То же без года: «12-15 апреля», «сентябрь, числа не названы».
export function longRange(e: Dates): string {
  if (!e.starts_on || !e.ends_on) return e.month ? `${monthTitle(e.month).toLowerCase()}, числа не названы` : "дата не объявлена";
  return withoutYear(e.starts_on, e.ends_on);
}

function withoutYear(first: string, last: string): string {
  if (first === last) return dayOfMonth(first);
  if (first.slice(5, 7) !== last.slice(5, 7)) return `${dayOfMonth(first)} - ${dayOfMonth(last)}`;
  return `${Number(first.slice(8))}-${dayOfMonth(last)}`;
}

// Для карты и ленты: «12-15 апр», «30 мар - 2 апр», «сентябрь», «без даты».
export function shortRange(e: Dates): string {
  if (!e.starts_on || !e.ends_on) return e.month ? monthTitle(e.month).toLowerCase() : "без даты";
  const [, firstMonth, firstDay] = parts(e.starts_on);
  const [, lastMonth, lastDay] = parts(e.ends_on);
  if (firstMonth !== lastMonth) return `${firstDay} ${SHORT[firstMonth - 1]} - ${lastDay} ${SHORT[lastMonth - 1]}`;
  return `${firstDay === lastDay ? firstDay : `${firstDay}-${lastDay}`} ${SHORT[firstMonth - 1]}`;
}

const crossesMonth = (e: Dates) => Boolean(e.starts_on && e.ends_on && e.starts_on.slice(0, 7) !== e.ends_on.slice(0, 7));

// Крупная дата карточки: «12-15 апреля», через границу месяца короче, «30 мар - 2 апр».
export const when = (e: Dates) => (crossesMonth(e) ? shortRange(e) : longRange(e));

// Дата в плашке строки: числа крупно, месяц под ними, через границу месяца ещё «до 2 апреля».
export function leaf(e: Dates): { days: string; month: string; till?: string } {
  if (!e.starts_on || !e.ends_on) return { days: "", month: e.month ? "числа не названы" : "дата не объявлена" };
  const first = parts(e.starts_on);
  if (crossesMonth(e)) return { days: String(first[2]), month: OF_MONTH[first[1] - 1], till: `до ${dayOfMonth(e.ends_on)}` };
  const last = parts(e.ends_on)[2];
  return { days: first[2] === last ? String(last) : `${first[2]}-${last}`, month: OF_MONTH[first[1] - 1] };
}

export function untilStart(e: Dates, today: string): string {
  if (!e.starts_on || !e.ends_on) return "";
  if (e.starts_on <= today) return today <= e.ends_on ? "идёт сейчас" : "";
  const left = daysBetween(today, e.starts_on);
  return left === 1 ? "завтра" : `через ${count(left, "день", "дня", "дней")}`;
}
