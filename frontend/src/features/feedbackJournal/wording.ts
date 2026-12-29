// Числа, проценты и даты словами: общие для трёх разделов экрана «Обратная связь». Время московское.

const MSK = "Europe/Moscow";

export function plural(count: number, one: string, few: string, many: string): string {
  const tail = count % 100;
  if (tail >= 11 && tail <= 14) return many;
  return count % 10 === 1 ? one : count % 10 >= 2 && count % 10 <= 4 ? few : many;
}

export const count = (value: number, one: string, few: string, many: string) =>
  `${value.toLocaleString("ru-RU")} ${plural(value, one, few, many)}`;

export const percent = (value: number) => `${String(Math.round(value * 10) / 10).replace(".", ",")}%`;

const clock = (day: Date) => day.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit", timeZone: MSK });
const weekday = (day: Date) => day.toLocaleDateString("ru-RU", { weekday: "long", timeZone: MSK });

// «30 ноября», число и месяц не расходятся по строкам.
export const dayMonth = (iso: string) =>
  new Date(iso).toLocaleDateString("ru-RU", { day: "numeric", month: "long", timeZone: MSK }).replace(" ", "\u00a0");

// До какого дня: «понедельника, 4 января, 09:00».
export function until(iso: string): string {
  const day = new Date(iso);
  const genitive: Record<string, string> = { понедельник: "понедельника", вторник: "вторника", среда: "среды",
    четверг: "четверга", пятница: "пятницы", суббота: "субботы", воскресенье: "воскресенья" };
  return `${genitive[weekday(day)] ?? weekday(day)}, ${dayMonth(iso)}, ${clock(day)}`;
}

// Когда: «в понедельник, 4 января, в 09:00».
export function when(iso: string): string {
  const day = new Date(iso);
  const name = weekday(day);
  const phrase: Record<string, string> = { вторник: "во вторник", среда: "в среду", пятница: "в пятницу", суббота: "в субботу" };
  return `${phrase[name] ?? `в ${name}`}, ${dayMonth(iso)}, в ${clock(day)}`;
}

// «Осталось 6 дней», «Остался 21 час»
export function timeLeft(now: string, deadline: string): string {
  const hours = Math.max(0, Math.round((new Date(deadline).getTime() - new Date(now).getTime()) / 3_600_000));
  const days = Math.floor(hours / 24);
  return `${plural(days || hours, "Остался", "Осталось", "Осталось")} ${days ? count(days, "день", "дня", "дней") : count(hours, "час", "часа", "часов")}`;
}
