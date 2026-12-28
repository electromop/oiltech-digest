import { useEffect, useRef } from "react";
import { ApiError } from "../../api/client";
import { labelCards, type DiscrepancyAnswer } from "../../api/feedbackJournal";

// Ответы разметки уходят на сервер сразу. Пока идёт запись, новые копятся и уходят одной пачкой: двадцать карточек
// медленная связь не держит. Закрыли вкладку: остаток уходит вслед. Связи нет: ответы ждут следующего.

type Answers = Map<string, DiscrepancyAnswer>;

export function useLabelQueue(onError: (error: unknown) => Promise<void>) {
  // Номер проверки → ещё не отправленные ответы.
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
        const offline = !(error instanceof ApiError);
        // Отказ сервера: эту разметку он больше не ждёт, экран перечитает своё.
        if (offline) unsent.current.set(checkId, new Map([...answers, ...(unsent.current.get(checkId) ?? [])]));
        else unsent.current.delete(checkId);
        await failed.current(error);
        if (offline) return;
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
    return () => window.removeEventListener("pagehide", leave);
  }, []);

  return {
    push: (checkId: number, key: string, answer: DiscrepancyAnswer) => {
      unsent.current.set(checkId, new Map(unsent.current.get(checkId)).set(key, answer));
      void start();
    },
    // Всё, что ответили к этому моменту, записано или не записалось, и об этом сказано.
    saved: () => (running.current || unsent.current.size ? start() : Promise.resolve()),
  };
}
