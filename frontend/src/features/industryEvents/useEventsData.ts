import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "../../api/client";
import {
  deleteIndustryEvent, getEventSignals, getIndustryEvents, saveIndustryEvent, setEventPlan, type EventFields, type EventList,
  type EventSignal, type IndustryEvent,
} from "../../api/industryEvents";
import { errorText } from "../shared/errorText";
import { failureOf, type LoadFailure } from "../shared/ScreenState";

// Данные раздела: список с сервера, отметка «Я собираюсь», сигналы мероприятия, правка администратором.

export type ScreenProps = { onUnauthorized: () => void; showToast: (text: string, tone?: "default" | "error") => void };

// Публикации о только что внесённом прошедшем мероприятии сервер ищет после ответа: перечитываем список, пока ищет.
const LINKING_EVERY_MS = 3000;
const LINKING_TRIES = 10;

export function useEventsData({ onUnauthorized, showToast }: ScreenProps) {
  const [list, setList] = useState<EventList | null>(null);
  const [failed, setFailed] = useState<LoadFailure>(null);
  const tries = useRef(0);
  // Чтения списка и записи пронумерованы по порядку. Чтение, начатое раньше того, что уже на экране, его не затирает.
  const clock = useRef(0);
  const shown = useRef(0);

  // Закончился вход: на экран входа (null). Остальное: текст отказа для человека.
  const refusal = useCallback((error: unknown): string | null => {
    if (error instanceof ApiError && error.status === 401) {
      onUnauthorized();
      return null;
    }
    return errorText(error);
  }, [onUnauthorized]);

  const load = useCallback(async (quiet = false) => {
    clock.current += 1;
    const started = clock.current;
    if (!quiet) setFailed(null);
    try {
      const fresh = await getIndustryEvents();
      if (started < shown.current) return;
      shown.current = started;
      setFailed(null);
      setList(fresh);
    } catch (error) {
      // Раздел уже на экране или идёт новая попытка: о неудаче прежней человеку знать нечего.
      if (refusal(error) !== null && !quiet && !shown.current && started === clock.current) setFailed(failureOf(error));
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

  // Запись легла на сервер: список меняем сами, чтения, начатые до неё, уже не в счёт.
  function change(events: (now: IndustryEvent[]) => IndustryEvent[]) {
    clock.current += 1;
    shown.current = clock.current;
    setList((now) => now && { ...now, events: events(now.events) });
  }

  // Отказы возвращаются текстом: где его показать, знает тот, кто нажал. Окно закрывает собой уведомления страницы.
  async function mark(e: IndustryEvent, on: boolean): Promise<string | null> {
    try {
      const { planned } = await setEventPlan(e.id, on);
      change((all) => all.map((one) => (one.id === e.id ? { ...one, planned } : one)));
      showToast(planned ? "Добавлено в «Мои»" : "Убрано из «Моих»");
      return null;
    } catch (error) {
      return refusal(error);
    }
  }

  async function unmark(e: IndustryEvent) {
    const refused = await mark(e, false);
    if (refused) showToast(refused, "error");
  }

  async function save(fields: EventFields, id: number | null): Promise<string | null> {
    try {
      const { event } = await saveIndustryEvent(fields, id);
      change((all) => {
        const before = all.find((one) => one.id === event.id);
        if (!before) return [...all, event];
        // Моей отметки и посчитанных сигналов в ответе на правку нет.
        const { planned, signals, others } = before;
        return all.map((one) => (one === before ? { ...event, planned, signals, others } : one));
      });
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
      change((all) => all.filter((one) => one.id !== e.id));
      showToast("Мероприятие удалено");
      return true;
    } catch (error) {
      const text = refusal(error);
      if (text) showToast(text, "error");
      return false;
    }
  }

  async function signals(id: number): Promise<EventSignal[]> {
    try {
      return (await getEventSignals(id)).signals;
    } catch (error) {
      refusal(error);
      throw error;
    }
  }

  return { list, failed, reload: () => void load(), mark, unmark, save, remove, signals, refusal, say: showToast };
}
