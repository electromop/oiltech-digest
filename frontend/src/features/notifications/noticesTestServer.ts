import type { Notice, Notices } from "../../api/notifications";
import type { Call, Route } from "../../app/appTestServer";
import { ADMIN, serveApp } from "../../app/appTestServer";

// Сервер колокольчика для проверок приложения: строки пяти видов, «просмотрено», «убрать» и «вернуть» с тем же правилом
// числа, что у платформы.

export const CLOSE: Notice = {
  id: 1, kind: "close", at: "2027-01-01T09:00:00+03:00", title: "Выпуск за декабрь закрывается 10 января",
  text: "Отмечено 0 карточек. Сильных и полезных в лентах 120, в прошлый выпуск вошло 24.", lines: [], left: "осталось 9 дней", until: "10 января",
  deadline: "2027-01-11T00:00:00+03:00", action: { label: "Открыть ленту", url: "?screen=signal-radar&month=2026-12", phone: true }, state: "due",
};
export const DECIDE: Notice = {
  id: 2, kind: "decide", at: "2026-12-31T10:00:00+03:00", title: "Ждут решения 7 предложений правил",
  text: "В понедельник, 4 января, в 9:00 придёт новый список, и нерешённые предложения устареют.", lines: [], left: "осталось 2 дня", until: "4 января",
  deadline: "2027-01-04T09:00:00+03:00", action: { label: "Решить", url: "?screen=feedback-journal", phone: true }, state: "due",
};
export const SOURCES: Notice = {
  id: 3, kind: "sources", at: "2026-12-28T09:00:00+03:00", title: "Неполадки у 2 источников дольше 3 дней", text: "Всего с тревогой 12.",
  lines: [{ name: "Обзор промысла", state: "не открывается с 19 декабря" }, { name: "Вестник бурения", state: "молчит с 30 ноября" }],
  left: null, until: null, deadline: null, action: { label: "Открыть источники", url: "?screen=sources&problem=watch", phone: false }, state: "new",
};
export const MATERIAL: Notice = {
  id: 4, kind: "material", at: "2026-12-15T12:30:00+03:00", title: "Ваш материал взят в технологический радар", text: "«Испытание насоса на промысле».",
  lines: [], left: null, until: null, deadline: null, action: { label: "Открыть материал", url: "?screen=colleague-materials&material=12", phone: true }, state: "new",
};
export const ISSUE: Notice = {
  id: 5, kind: "issue", at: "2026-12-11T08:00:00+03:00", title: "Вышел выпуск за ноябрь", text: "В нём 24 материала, 15 о технологиях и 9 о бизнесе.",
  lines: [], left: null, until: null, deadline: null, action: { label: "Открыть выпуск", url: "?screen=digest&month=2026-11", phone: true }, state: "new",
};
export const ALL = [CLOSE, DECIDE, SOURCES, MATERIAL, ISSUE];

export class NoticeServer {
  gone = new Set<number>();
  // Отказ вместо ответа: 500 сбой платформы, 401 сессия кончилась.
  refusal = 0;
  // Ответ в пути, пока проверка его не отпустит: список собран сразу, а действие дошло до сервера только тогда.
  listGate: Promise<void> | null = null;
  actGate: Promise<void> | null = null;

  constructor(public items: Notice[]) {}

  list(): Notices | Response | Promise<Notices | Response> {
    const now = this.answer();
    return this.listGate ? this.listGate.then(() => now) : now;
  }

  answer(): Notices | Response {
    if (this.refusal) return new Response(JSON.stringify({ detail: "Отказ" }), { status: this.refusal });
    const items = this.items.filter((one) => !this.gone.has(one.id));
    return { now: "2027-01-01T18:00:00+03:00", items, count: items.filter((one) => one.state === "due" || one.state === "new").length };
  }

  act(action: string, ids: number[]): Notices | Response {
    if (!this.refusal) {
      if (action === "seen") this.items = this.items.map((one) => (ids.includes(one.id) && one.state === "new" ? { ...one, state: "seen" } : one));
      if (action === "remove") ids.forEach((id) => this.gone.add(id));
      if (action === "restore") ids.forEach((id) => this.gone.delete(id));
    }
    return this.answer();
  }
}

export function serveNotices(items: Notice[], { user = { ...ADMIN, notifications: true }, routes = {} }: {
  user?: typeof ADMIN; routes?: Record<string, Route>;
} = {}): { server: NoticeServer; calls: Call[] } {
  const server = new NoticeServer(items);
  const calls = serveApp({
    "/api/notifications": () => server.list(),
    "/api/notifications/": async (url, init) => {
      await server.actGate;
      return server.act(url.pathname.split("/").pop() ?? "", JSON.parse(String(init?.body)).ids);
    },
    ...routes,
  }, user);
  return { server, calls };
}
