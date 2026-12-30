import { vi } from "vitest";
import type { EventFields, EventList, IndustryEvent } from "../../api/industryEvents";
import { list, SIGNALS } from "./eventFixtures";

// Подставной сервер тестов раздела «Конференции»: держит список и отметки и отвечает так же, как настоящий.

export const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

export type Call = { method: string; path: string; body: unknown };

export function serve(fields: Partial<EventList> = {}, refuse: (call: Call) => Response | Promise<Response> | null = () => null) {
  const state: EventList = { ...list(fields), events: list(fields).events.map((e) => ({ ...e })) };
  const calls: Call[] = [];
  // after: что сервер досчитал после записи, следующее чтение списка это покажет.
  const server = { state, calls, sent: (method: string) => calls.filter((call) => call.method === method),
    after: null as ((saved: IndustryEvent) => void) | null };
  const find = (path: string) => state.events.find((e) => e.id === Number(path.split("/")[3]));
  vi.stubGlobal("fetch", vi.fn(async (input: string, init: RequestInit = {}) => {
    const call = { method: init.method ?? "GET", path: String(input), body: init.body ? JSON.parse(String(init.body)) : null };
    calls.push(call);
    const refused = refuse(call);
    if (refused) return refused;
    const { method, path } = call;
    if (path === "/api/downloads") return json({ ok: true, url: "/api/downloads/token", file_name: "Мои_конференции.ics", expires_in: 300 });
    if (path === "/api/industry-events" && method === "GET") return json(state);
    if (path.endsWith("/signals")) return json({ ok: true, signals: SIGNALS });
    if (path.endsWith("/plan")) {
      const e = find(path)!;
      e.planned = method === "PUT";
      return json({ ok: true, planned: e.planned });
    }
    const values = (body: unknown): Partial<IndustryEvent> => ({ ...(body as EventFields), past: false, planned: false, linking: false, signals: 0, others: 0 });
    if (method === "POST") {
      const saved = { ...state.events[0], ...values(call.body), id: 100 } as IndustryEvent;
      state.events.push(saved);
      return json({ ok: true, event: saved });
    }
    const e = find(path);
    if (!e) return json({ detail: "Мероприятия нет" }, 404);
    if (method === "DELETE") {
      state.events = state.events.filter((one) => one !== e);
      return json({ ok: true });
    }
    // Прошло ли, решает сервер по датам. Моей отметки и посчитанных сигналов в ответе на правку нет.
    Object.assign(e, values(call.body), { planned: e.planned, past: e.past });
    const saved = { ...e, planned: false };
    server.after?.(e);
    return json({ ok: true, event: saved });
  }));
  return server;
}
