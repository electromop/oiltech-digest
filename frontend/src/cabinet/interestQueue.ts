import { sendInterestEvents } from "../api/cabinet";
import type { InterestEvent } from "../api/cabinet";

// События интереса от клиента: просмотры и «Отправить коллеге». Копятся и уходят пачкой раз в несколько секунд и при
// уходе со страницы; сбой отправки тихий: интерес считается, но работе человека не мешает.

const FLUSH_MS = 5000;
const MAX_BATCH = 50;
let queue: InterestEvent[] = [];
let timer: number | undefined;
let enabled = false;

export function enableInterest(on: boolean) {
  enabled = on;
  if (!on) queue = [];
}

export function queueInterest(event: InterestEvent) {
  if (!enabled) return;
  queue.push(event);
  if (queue.length >= MAX_BATCH) {
    void flushInterest();
    return;
  }
  if (timer === undefined) timer = window.setTimeout(() => void flushInterest(), FLUSH_MS);
}

export async function flushInterest() {
  window.clearTimeout(timer);
  timer = undefined;
  const batch = queue.splice(0, MAX_BATCH);
  if (!batch.length) return;
  try {
    await sendInterestEvents(batch);
  } catch {
    // событие интереса не дошло: не повод тревожить человека
  }
}

if (typeof document !== "undefined") {
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") void flushInterest();
  });
}
