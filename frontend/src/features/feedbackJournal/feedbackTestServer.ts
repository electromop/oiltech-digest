import { vi } from "vitest";
import type {
  AlarmDecision, Applied, Check, Decision, EditDecision, LibraryRule, RuleDecision, Waiting,
} from "../../api/feedbackJournal";

// Подставной сервер тестов экрана «Обратная связь»: держит состояние и отвечает на решения так же, как настоящий.

export const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

export const check = (id: number, fields: Partial<Check> = {}): Check => ({
  id, status: "done", rows: 40, verdict: "better", p: 0.06, toward_total: 6, away_total: 1, unchanged: 33, no_count: false,
  samples: [], flow: { total: 100, changed: 4, pct: 4, sample_pct: 4, moves: [], discrepancies: [] }, answers: {}, ...fields,
});

export function rule(id: number, name: string, fields: Partial<RuleDecision> = {}): RuleDecision {
  return {
    key: `rule:${id}`, id, kind: "rule", at: "2026-12-21T06:10:00+00:00", outcome: null, can_decide: true, can_undo: false, agent: "otbor",
    rule: { agent: "otbor", step: "decision", step_label: "решение и причина", category: "business", topic: null, name,
      text: `${name}: не брать.` },
    rule_kind: "new", replaced: [], check_id: 5,
    approval: { verdict: "better", allowed: true, needs_reason: false, labels_needed: 0 }, marks: 3, cards: 3,
    basis: [{ mark: 11, signal_id: 501, title: "Контракт на бурение 40 скважин", at: "2026-12-18T09:00:00+00:00",
      verdict_label: "Низкая ценность", quote: "рядовой контракт", opening: "Рядовой контракт, новизны нет." }],
    quotes: ["рядовой контракт"], ...fields,
  };
}

export const edit = (id: number, fields: Partial<EditDecision> = {}): EditDecision => ({
  key: `edit:${id}`, id, kind: "edit", at: "2026-12-22T09:00:00+00:00", outcome: null, can_decide: true, can_undo: false,
  author: "Коллега (colleague@example.test)", signal_id: 502, signal_title: "Пилот роботизированной буровой", showcase: "technology",
  event_id: 21, changes: [{ field: "region", label: "Регион", previous: "Россия", shown: "Европа", text: "Регион: Россия → Европа",
    admin_changed: false }], refused: [], details: { reason: "Работы идут в Норвегии." }, result: "Регион: Россия → Европа", ...fields,
});

export const alarm = (id: number, fields: Partial<AlarmDecision> = {}): AlarmDecision => ({
  key: `alarm:${id}`, id, kind: "alarm", at: "2026-12-24T06:00:00+00:00", outcome: null, can_decide: true, can_undo: false, agent: "otbor",
  agent_label: "«Отбор»", windows: { before: 400, after: 380, days: 14 },
  shifts: [{ key: "technology", label: "принято «технология»", before: 25, after: 5, before_count: 100, after_count: 19, unit: "%" }],
  rollback: { stops: [{ id: 3, name: "Подборки новостей", text: "Подборки новостей не брать.", event_ids: [11, 12], quotes: [] }],
    returns: [] }, ...fields,
});

export const libraryRule = (id: number, name: string, fields: Partial<LibraryRule> = {}): LibraryRule => ({
  rule_id: id, proposal_id: id + 100, agent: "otbor", step_label: "решение и причина", category: "business", name, text: `${name}: не брать.`,
  status: "acting", since: "2026-12-07T09:00:00+00:00", until: null, proposed_at: "2026-12-07T06:00:00+00:00", reason: null,
  event_ids: [11], quotes: ["рядовой контракт"], displaces: [], returns_with: [], can_remove: true, can_restore: false, can_offer: false, ...fields,
});

type State = {
  decisions: Decision[];
  checks: Check[];
  applied: Applied;
  library: LibraryRule[];
  warnings: string[];
  // Что сервер отвечает на запись по этому пути вместо обычного «ок».
  replies: Record<string, unknown>;
};

export function feedbackServer(start: Partial<State> = {}) {
  const state: State = { decisions: [], checks: [check(5)], applied: { week: null, weeks: [], rows: [] }, library: [],
    warnings: [], replies: {}, ...start };
  const posts: Array<{ path: string; body: unknown }> = [];
  // Отказ на следующую запись: статус и причина словами.
  let refusal: { status: number; detail: string } | null = null;
  // Медленная связь: записи дошли, а ответа ещё нет.
  let slow: Promise<void> | null = null;
  // Связи нет вовсе, или ядро перезапускают и отвечает прокси (502).
  let down: "no" | "offline" | "gateway" = "no";

  const settle = (id: number, kinds: string[], outcome: string | null, reason: string | null = null) => {
    state.decisions = state.decisions.map((one) => (one.id !== id || !kinds.includes(one.kind) ? one : {
      ...one, can_decide: !outcome, can_undo: ["approve", "dismiss", "accept", "reject"].includes(outcome ?? ""),
      outcome: outcome ? { id: outcome, at: "2026-12-28T09:00:00+00:00", by: "admin@example.test", reason } : null } as Decision));
  };

  function waiting(): Waiting {
    const open = state.decisions.filter((one) => !one.outcome && one.kind !== "sample" && one.kind !== "reaction");
    return { now: "2026-12-28T09:00:00+00:00", next_slice_at: "2027-01-04T06:00:00+00:00", edit_days: 30, edits_later: 0,
      warnings: state.warnings,
      counts: { waiting: open.length, applied: state.applied.weeks[0]?.changes ?? 0, rules: state.library.length },
      checks: Object.fromEntries(state.checks.map((one) => [String(one.id), one])), decisions: state.decisions };
  }

  // Все карточки размечены: проверка пересчитана, согласовать можно.
  function answer(id: number, key: string, value: string) {
    state.checks = state.checks.map((one) => (one.id === id ? { ...one, answers: { ...one.answers, [key]: value } } as Check : one));
    const now = state.checks.find((one) => one.id === id)!;
    const left = (now.flow?.discrepancies ?? []).filter((one) => !now.answers[one.key]).length;
    state.decisions = state.decisions.map((one) => (one.kind !== "rule" || one.check_id !== id ? one
      : { ...one, approval: left ? { ...one.approval!, labels_needed: left }
        : { verdict: "better", allowed: true, needs_reason: false, labels_needed: 0 } }));
  }

  function write(path: string, body: Record<string, unknown>): unknown {
    const [what, id, action] = path.split("/");
    if (what === "proposals" && action === "decision") {
      const found = state.decisions.find((one) => one.id === Number(id) && (one.kind === "rule" || one.kind === "edit"))!;
      const names = found.kind === "rule" ? ["approve", "dismiss"] : ["accept", "reject"];
      settle(Number(id), [found.kind], body.decision === "approve" ? names[0] : names[1], (body.reason as string) ?? null);
    } else if (what === "proposals") settle(Number(id), ["rule", "edit"], null);
    else if (what === "alarms") settle(Number(id), ["alarm"], action);
    else if (what === "tasks") settle(Number(id), ["sample"], "seen");
    else if (what === "reactions") settle(Number(id), ["reaction"], "seen");
    else if (what === "checks") {
      for (const one of body.labels as Array<{ key: string; answer: string }>) answer(Number(id), one.key, one.answer);
    }
    return { status: "ok" };
  }

  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    if (down === "offline") throw new TypeError("Failed to fetch");
    if (down === "gateway") return new Response("<html>Bad Gateway</html>", { status: 502, statusText: "Bad Gateway" });
    const url = new URL(String(input), "http://test");
    const path = url.pathname.replace("/api/feedback-journal/", "");
    if (init?.method === "POST") {
      const body = init.body ? JSON.parse(String(init.body)) : {};
      posts.push({ path, body });
      if (slow) await slow;
      if (refusal) {
        const { status, detail } = refusal;
        refusal = null;
        return json({ detail }, status);
      }
      const done = write(path, body);
      return json(state.replies[path] ?? done);
    }
    if (path === "waiting") return json(waiting());
    // Поиск идёт по всем неделям, своей у ответа нет.
    if (path === "applied") return json(url.searchParams.get("q") ? { ...state.applied, week: null } : state.applied);
    if (path === "library") return json({ limit: 20, rules: state.library });
    if (path === "cards") {
      const numbers = (name: string) => (url.searchParams.get(name) ?? "").split(",").filter(Boolean).map(Number);
      const marks = numbers("marks").map((id) => ({ id, signal_id: 490 + id, at: "2026-12-18T09:00:00+00:00", verdict_label: "Низкая ценность",
        author: "admin@example.test", reason: "Это рядовой контракт, новизны нет.", comment: null, corrected_title: null, corrected_thesis: null }));
      const cards = [...marks.map((one) => one.signal_id), ...numbers("signals")].map((id) => ({ id, title: `Карточка ${id}`, summary: "Суть.",
        theme: "Бурение", band_label: "Наблюдать", showcase: "business", place: "removed", merged_into: null }));
      return json({ marks, cards });
    }
    return json({ detail: "нет такого пути" }, 404);
  });

  const pause = () => {
    let go = () => undefined as void;
    slow = new Promise((resolve) => { go = () => { slow = null; resolve(); }; });
    return () => go();
  };
  return { state, posts, fetchMock, pause, refuse: (status: number, detail: string) => { refusal = { status, detail }; },
    lose: (how: "offline" | "gateway" = "offline") => { down = how; }, restore: () => { down = "no"; } };
}
