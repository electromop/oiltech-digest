import { useEffect, useRef } from "react";
import { labelCards, type DiscrepancyAnswer } from "../../api/feedbackJournal";
import { isOffline } from "../shared/ScreenState";

// Ответы разметки уходят на сервер сразу. Пока идёт запись, новые копятся и уходят одной пачкой: двадцать карточек
// медленная связь не держит. Связи нет или ядро перезапускают: ответы ждут следующего. Ушли с экрана или закрыли
// вкладку: остаток уходит вслед.

type Answers = Map<string, DiscrepancyAnswer>;

export function useLabelQueue(onError: (error: unknown) => Promise<void>) {
  // Номер проверки → ещё не записанные ответы.
  const unsent = useRef(new Map<number, Answers>());
  const running = useRef<Promise<void> | null>(null);
  const failed = useRef(onError);
  failed.current = onError;

  async function drain() {
    for (let next = unsent.current.entries().next(); !next.done; next = unsent.current.entries().next()) {
      const [checkId, answers] = next.value;
      unsent.current.delete(checkId);
      try {
        await labelCards(checkId, answers);
      } catch (error) {
        const wait = isOffline(error);
        // Отказ по делу: эту разметку сервер больше не ждёт, экран перечитает своё.
        if (wait) unsent.current.set(checkId, new Map([...answers, ...(unsent.current.get(checkId) ?? [])]));
        else unsent.current.delete(checkId);
        await failed.current(error);
        if (wait) return;
      }
    }
  }

  const start = () => (running.current ??= drain().finally(() => { running.current = null; }));

  useEffect(() => {
    const leave = () => {
      for (const [checkId, answers] of unsent.current) labelCards(checkId, answers).catch(() => undefined);
      unsent.current.clear();
    };
    window.addEventListener("pagehide", leave);
    return () => {
      window.removeEventListener("pagehide", leave);
      leave();
    };
  }, []);

  return {
    push: (checkId: number, key: string, answer: DiscrepancyAnswer) => {
      unsent.current.set(checkId, new Map(unsent.current.get(checkId)).set(key, answer));
      void start();
    },
    // Дописать всё, что ответили. Нет: связи не было, ответы ещё здесь.
    save: async () => {
      if (running.current || unsent.current.size) await start();
      return !unsent.current.size;
    },
  };
}
