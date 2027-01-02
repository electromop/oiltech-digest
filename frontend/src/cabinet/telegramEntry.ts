import { ApiError } from "../api/client";
import { telegramLogin } from "../api/cabinet";
import type { CabinetSession, LinkConfirmation } from "../api/cabinet";
import { launchAgeSeconds, launchData, startParam } from "../telegram/webApp";
import { screenStart, startFrom, type CabinetStart } from "./CabinetShell";

// Вход кабинета в Telegram: только по подписи данных запуска, входа почтой и паролем в Telegram нет. Номер связан:
// сессия кабинета и с чего начать; нет: отказ с путём связки через сайт (экран LinkScreen). Подпись старше часа сервер
// всё равно не примет: её не шлём, а просим открыть кабинет заново.

export const LAUNCH_MAX_AGE_SECONDS = 3600;
export const REOPEN_TEXT = "Данные Telegram устарели: закройте кабинет и откройте его заново кнопкой «Кабинет» в чате с ботом.";
// Данных запуска нет (кабинет открыт кнопкой клавиатуры или ссылкой без них): не «устарели», а откуда его открывать.
export const NO_DATA_TEXT = "Кабинет открывается кнопкой «Кабинет» в чате с ботом: закройте это окно и нажмите её.";

// Почему кабинета нет: текст, надо ли открыть его заново, и вопрос о связке, если пришёл код из «Профиля».
export type TelegramGate = { reason: string; reopen: boolean; confirm?: LinkConfirmation; code?: string };
export type TelegramEntry = { session: CabinetSession; start: CabinetStart } | { gate: TelegramGate };

// С чего начать: параметр ссылки, открывшей кабинет, а без него раздел из адреса (страницу перезагрузили после перехода).
export function startOf(session: { start_param?: string | null }): CabinetStart {
  return startFrom(session.start_param ?? startParam() ?? screenStart());
}

export async function enterFromTelegram(): Promise<TelegramEntry> {
  const initData = launchData();
  const age = launchAgeSeconds();
  if (!initData) return { gate: { reason: NO_DATA_TEXT, reopen: true } };
  if (age !== null && age > LAUNCH_MAX_AGE_SECONDS) return { gate: { reason: REOPEN_TEXT, reopen: true } };
  try {
    const response = await telegramLogin(initData);
    if ("token" in response) return { session: response, start: startOf(response) };
    return { gate: { reason: response.detail, reopen: false, confirm: response.confirm, code: response.code } };
  } catch (error) {
    // Подпись не принята (устарела, не сошлась): код связки не поможет, кабинет надо открыть заново.
    const reopen = error instanceof ApiError && error.status === 401;
    return { gate: { reason: error instanceof Error && error.message ? error.message : REOPEN_TEXT, reopen } };
  }
}
