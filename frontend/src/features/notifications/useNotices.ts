import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiError } from "../../api/client";
import { actOnNotices, getNotices, type Notice, type NoticeAction, type Notices } from "../../api/notifications";

// Данные колокольчика: список с сервера раз в минуту, пока вкладка видна, и сразу при возвращении на неё; действия со
// строками. Действие видно сразу, не дожидаясь ответа; отказал сервер, и строки такие, какими он прислал их в последний
// раз. Действия идут по очереди, а ответ на запрос, начатый до действия, его итог не перезаписывает.

const REFRESH_MS = 60_000;

type Pending = { action: NoticeAction; ids: number[] };

// Список после действия, ответ на которое ещё в пути. Убранное сервер не отдаёт: вернуть его помогают known, все строки,
// которые от него приходили.
function applied(list: Notices, { action, ids }: Pending, known: Map<number, Notice>): Notices {
  const named = (one: Notice) => ids.includes(one.id);
  let items = list.items;
  if (action === "remove") items = items.filter((one) => !named(one));
  if (action === "seen") items = items.map((one) => (named(one) && one.state === "new" ? { ...one, state: "seen" as const } : one));
  if (action === "restore") {
    const back = ids.flatMap((id) => (items.some((one) => one.id === id) ? [] : known.get(id) ?? []));
    items = [...items, ...back].sort((a, b) => b.at.localeCompare(a.at) || b.id - a.id);
  }
  return { ...list, items, count: items.filter((one) => one.state === "due" || one.state === "new").length };
}

export function useNotices(onUnauthorized: () => void) {
  const [received, setReceived] = useState<Notices | null>(null);
  const [pending, setPending] = useState<Pending[]>([]);
  const [failed, setFailed] = useState(false);
  // Сколько раз число выросло и до скольких в последний: на каждый раз колокольчик качается, диктор объявляет.
  const [rise, setRise] = useState({ times: 0, count: 0 });
  const rows = useRef(new Map<number, Notice>());
  const known = useRef<number | null>(null);
  const asked = useRef(0);
  const acting = useRef(0);
  const queue = useRef<Promise<unknown>>(Promise.resolve());
  const leave = useRef(onUnauthorized);
  leave.current = onUnauthorized;

  const take = useCallback((next: Notices) => {
    const before = known.current;
    if (before !== null && next.count > before) setRise((now) => ({ times: now.times + 1, count: next.count }));
    known.current = next.count;
    next.items.forEach((one) => rows.current.set(one.id, one));
    setReceived(next);
    setFailed(false);
  }, []);

  // waited: ответа ждёт человек. Сессия кончилась: фоновый опрос об этом молчит, иначе он уводил бы на вход посреди
  // недописанной формы; скажет первое же действие.
  const refuse = useCallback((error: unknown, waited: boolean) => {
    if (error instanceof ApiError && error.status === 401) {
      if (waited) leave.current();
      return;
    }
    setFailed(true);
  }, []);

  const load = useCallback(async (waited = false): Promise<void> => {
    // Действие в пути принесёт тот же список.
    if (acting.current) return;
    const number = ++asked.current;
    try {
      const next = await getNotices();
      if (number === asked.current) take(next);
    } catch (error) {
      if (number === asked.current) refuse(error, waited);
    }
  }, [take, refuse]);

  const act = useCallback((action: NoticeAction, ids: number[]): Promise<boolean> => {
    const one = { action, ids };
    asked.current += 1;
    acting.current += 1;
    setPending((now) => [...now, one]);
    const done = queue.current.then(() => actOnNotices(action, ids)).then((next) => {
      take(next);
      return true;
    }, (error) => {
      if (error instanceof ApiError && error.status === 401) leave.current();
      return false;
    }).finally(() => {
      acting.current -= 1;
      setPending((now) => now.filter((other) => other !== one));
    });
    queue.current = done;
    return done;
  }, [take]);

  useEffect(() => {
    void load();
    const refresh = () => { if (!document.hidden) void load(); };
    const timer = window.setInterval(refresh, REFRESH_MS);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [load]);

  const data = useMemo(() => received && pending.reduce((list, one) => applied(list, one, rows.current), received), [received, pending]);
  return { data, received, failed, rise, load, act, forgetFailure: useCallback(() => setFailed(false), []) };
}
