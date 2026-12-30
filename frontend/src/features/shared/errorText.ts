import { isOffline } from "./ScreenState";

// Отказ словами для человека: текст сервера, а при обрыве связи не английская ошибка браузера.
export const errorText = (error: unknown, fallback = "Не вышло, попробуйте ещё раз"): string => (
  isOffline(error) ? "Нет связи с платформой, попробуйте ещё раз" : error instanceof Error && error.message ? error.message : fallback);
