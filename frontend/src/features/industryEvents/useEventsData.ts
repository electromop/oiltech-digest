import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "../../api/client";
import {
  deleteIndustryEvent, getIndustryEvents, saveIndustryEvent, setEventPlan, type EventFields, type EventList, type IndustryEvent,
} from "../../api/industryEvents";
import { failureOf, type LoadFailure } from "../shared/ScreenState";

// Данные раздела: список с сервера, отметка «Я собираюсь», правка администратором.

export type ScreenProps = { onUnauthorized: () => void; showToast: (text: string, tone?: "default" | "error") => void };

// Публикации о только что внесённом прошедшем мероприятии сервер ищет после ответа: перечитываем список, пока ищет.
const LINKING_EVERY_MS = 3000;
const LINKING_TRIES = 10;

export function useEventsData({ onUnauthorized, showToast }: ScreenProps) {
  const [list, setList] = useState<EventList | null>(null);
  const [failed, setFailed] = useState<LoadFailure>(null);
  const tries = useRef(0);

  // Закончился вход: на экран входа. Остальное: текст отказа для человека.
  const refusal = useCallback((error: unknown): string | null => {
    if (error instanceof ApiError && error.status === 401) {
      onUnauthorized();
      return null;
    }
    return error instanceof Error && error.message ? error.message : "Не получилось, попробуйте ещё раз";
  }, [onUnauthorized]);

  const load = useCallback(async (quiet = false) => {
    if (!quiet) setFailed(null);
    try {
      setList(await getIndustryEvents());
    } catch (error) {
      if (refusal(error) !== null && !quiet) setFailed(failureOf(error));
    }
  }, [refusal]);

  // Один раз при открытии: новый обработчик экрана список заново не читает.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { void load(); }, []);

  const linking = Boolean(list?.events.some((e) => e.linking));
  useEffect(() => {
    if (!linking || tries.current >= LINKING_TRIES) return undefined;
    const timer = window.setTimeout(() => {
      tries.current += 1;
      void load(true);
    }, LINKING_EVERY_MS);
    return () => window.clearTimeout(timer);
  }, [linking, list, load]);

  async function mark(e: IndustryEvent, on: boolean) {
    try {
      const { planned } = await setEventPlan(e.id, on);
      setList((now) => now && { ...now, events: now.events.map((one) => (one.id === e.id ? { ...one, planned } : one)) });
      showToast(planned ? "Добавлено в «Мои»" : "Убрано из «Моих»");
    } catch (error) {
      const text = refusal(error);
      if (text) showToast(text, "error");
    }
  }

  // Отказ возвращается текстом: форма остаётся открытой с тем, что человек уже ввёл.
  async function save(fields: EventFields, id: number | null): Promise<string | null> {
    try {
      await saveIndustryEvent(fields, id);
      tries.current = 0;
      await load(true);
      showToast(id === null ? "Мероприятие добавлено" : "Мероприятие сохранено");
      return null;
    } catch (error) {
      return refusal(error) ?? "";
    }
  }

  async function remove(e: IndustryEvent): Promise<boolean> {
    try {
      await deleteIndustryEvent(e.id);
      setList((now) => now && { ...now, events: now.events.filter((one) => one.id !== e.id) });
      showToast("Мероприятие удалено");
      return true;
    } catch (error) {
      const text = refusal(error);
      if (text) showToast(text, "error");
      return false;
    }
  }

  return { list, failed, reload: () => void load(), mark, save, remove };
}
