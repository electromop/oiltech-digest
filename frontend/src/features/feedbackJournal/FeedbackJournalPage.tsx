import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from "react";
import { ApiError } from "../../api/client";
import {
  closeSample, decideProposal, getWaiting, keepRules, readReactions, rollbackRules, takeBack, type Decision, type DiscrepancyAnswer,
  type EditAnswer, type EditDecision, type OutcomeId, type Waiting,
} from "../../api/feedbackJournal";
import { askConfirm } from "../shared/confirm";
import { ErrorState, LoadingState, failureOf, isOffline } from "../shared/ScreenState";
import { AppliedTab } from "./AppliedTab";
import { CardsProvider } from "./cards";
import type { Actions } from "./DecisionLane";
import { watchedAgents } from "./lanes";
import { LibraryTab } from "./LibraryTab";
import { Stale } from "./Stale";
import { useLabelQueue } from "./useLabelQueue";
import { WaitingTab } from "./WaitingTab";
import { count } from "./wording";
import "./styles/feedback.css";
import "./styles/overview.css";
import "./styles/lanes.css";
import "./styles/decision.css";
import "./styles/parts.css";
import "./styles/drawer.css";
import "./styles/applied.css";
import "./styles/library.css";

// Экран «Обратная связь» из трёх разделов: «Ждут решения» (правила агентов, предупреждения, правки участников), «Уже
// применено» (что отметки поменяли в карточках, с отменой) и «История правил» (найти правило, убрать или вернуть).
// Ссылка со значка карточки: ?screen=feedback-journal&action=<правка участника>.

type Props = {
  onUnauthorized: () => void;
  showToast: (text: string, tone?: "default" | "error") => void;
};

const TABS = [["waiting", "Ждут решения", "Ждут"], ["applied", "Уже применено", "Применено"], ["rules", "История правил", "История"]] as const;
type TabKey = (typeof TABS)[number][0];

const startAction = () => Number(new URLSearchParams(window.location.search).get("action")) || null;

const errorText = (error: unknown) => (isOffline(error) ? "Нет связи с платформой, попробуйте ещё раз"
  : error instanceof Error && error.message ? error.message : "Не вышло, попробуйте ещё раз");
const sentence = (text: string) => `${text[0].toUpperCase()}${text.slice(1)}`;

// Принятую правку сервер мог положить на карточку не всю или отдать агенту. Легла целиком: сказать нечего.
function editNote(one: EditDecision, { refused = [], pending = [] }: EditAnswer): string | null {
  if (refused.length) {
    return `${refused.length < one.changes.length ? "Правка принята, но легла не вся" : "Правка принята, но карточка прежняя"}. ${sentence(refused[0].reason)}`;
  }
  return pending.length ? `Правка принята. ${pending.includes("scores") ? "Баллы пересчитывает" : "Текст переписывает"} агент, карточка изменится, когда он закончит` : null;
}

// Запись решения на сервер по его виду.
function send(one: Decision, id: OutcomeId, reason?: string): Promise<unknown> {
  switch (one.kind) {
    case "rule": return decideProposal(one.id, id === "approve" ? "approve" : "dismiss", reason);
    case "edit": return decideProposal(one.id, id === "accept" ? "approve" : "dismiss");
    case "alarm": return id === "keep" ? keepRules(one.id) : rollbackRules(one.id);
    case "sample": return closeSample(one.id);
    default: return readReactions(one.signal_id, one.reactions.map((row) => row.id));
  }
}

export function FeedbackJournalPage({ onUnauthorized, showToast }: Props) {
  const [tab, setTab] = useState<TabKey>("waiting");
  const [waiting, setWaiting] = useState<Waiting | null>(null);
  const [failure, setFailure] = useState<{ offline: boolean } | { closed: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [start] = useState(startAction);
  // Обработчики App меняются с каждой его перерисовкой: загрузка от них не зависит.
  const outer = useRef({ onUnauthorized, showToast });
  outer.current = { onUnauthorized, showToast };
  // Поздний ответ на прежний запрос экран не перезаписывает.
  const request = useRef(0);

  const load = useCallback(async () => {
    const number = ++request.current;
    try {
      const found = await getWaiting();
      if (number !== request.current) return;
      setWaiting(found);
      setFailure(null);
    } catch (error) {
      if (number !== request.current) return;
      if (error instanceof ApiError && error.status === 401) outer.current.onUnauthorized();
      else if (error instanceof ApiError && error.status === 403) setFailure({ closed: error.message });
      else setFailure({ offline: failureOf(error) === "offline" });
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  const fail = useCallback((error: unknown) => {
    if (error instanceof ApiError && error.status === 401) outer.current.onUnauthorized();
    else outer.current.showToast(errorText(error), "error");
  }, []);

  const labels = useLabelQueue(async (error) => {
    fail(error);
    await load();
  });

  // Записать и перечитать: экран показывает то, что записал сервер. Отказ (кто-то решил раньше) тоже перечитывает.
  async function act(run: () => Promise<unknown>): Promise<boolean> {
    if (busy) return false;
    setBusy(true);
    try {
      await run();
      await load();
      return true;
    } catch (error) {
      fail(error);
      await load();
      return false;
    } finally {
      setBusy(false);
    }
  }

  const actions: Actions = {
    busy,
    decide: async (one, id, reason) => {
      if (one.kind === "alarm" && id === "rollback") {
        const stops = one.rollback?.stops.length ?? 0;
        const returns = one.rollback?.returns.length ?? 0;
        const what = [stops ? `${count(stops, "правило перестанет", "правила перестанут", "правил перестанут")} действовать сразу` : null,
          returns ? count(returns, "прежнее правило вернётся", "прежних правила вернутся", "прежних правил вернутся") : null];
        const ok = await askConfirm(`${what.filter(Boolean).join(", ")}. Передумать можно в «Истории правил».`,
          { title: "Откатить к прежним правилам?", confirm: "Откатить" });
        if (!ok) return null;
      }
      return act(async () => {
        const answer = await send(one, id, reason);
        const note = one.kind === "edit" && id === "accept" ? editNote(one, answer as EditAnswer) : null;
        if (note) outer.current.showToast(note, (answer as EditAnswer).refused?.length ? "error" : "default");
      });
    },
    takeBack: (one) => act(() => takeBack(one.id)),
    // Ответ виден сразу, запись идёт следом.
    answer: (checkId: number, key: string, answer: DiscrepancyAnswer) => {
      setWaiting((now) => {
        const check = now?.checks[String(checkId)];
        return now && check ? { ...now, checks: { ...now.checks, [checkId]: { ...check, answers: { ...check.answers, [key]: answer } } } } : now;
      });
      labels.push(checkId, key, answer);
    },
    finishLabels: async () => {
      const saved = await labels.save();
      if (saved) await load();
      return saved;
    },
  };

  const title = <h1 className="fdTitle">Обратная связь</h1>;
  if (failure && "closed" in failure) {
    return <section className="screenStack fdScreen">{title}<p className="fdNone">{failure.closed}</p></section>;
  }
  if (!waiting) {
    return (
      <section className="screenStack fdScreen">{title}
        {failure ? <ErrorState what="решения" offline={failure.offline} onRetry={() => void load()} />
          : <LoadingState label="Загружаем решения" onRetry={() => void load()} />}
      </section>
    );
  }
  return (
    <CardsProvider onUnauthorized={onUnauthorized}>
      <section className="screenStack fdScreen">
        {title}
        {failure ? <Stale what="решения" onRetry={() => void load()} /> : null}
        {waiting.warnings.map((one) => <p className="fdNotice" role="status" key={one}>{one}</p>)}
        <Tabs tab={tab} onTab={setTab} counts={waiting.counts} />
        <div role="tabpanel" id="fd-panel" aria-labelledby={`fd-tab-${tab}`}>
          {tab === "waiting" ? <WaitingTab waiting={waiting} start={start} actions={actions} onHistory={() => setTab("rules")} />
            : tab === "applied" ? <AppliedTab onChanged={load} onError={fail} showToast={showToast} />
              : <LibraryTab watched={watchedAgents(waiting.decisions)} onChanged={load} onError={fail} showToast={showToast} />}
        </div>
      </section>
    </CardsProvider>
  );
}

function Tabs({ tab, onTab, counts }: { tab: TabKey; onTab: (tab: TabKey) => void; counts: Record<TabKey, number> }) {
  const list = useRef<HTMLDivElement>(null);
  function onKeyDown(event: KeyboardEvent) {
    const at = TABS.findIndex(([key]) => key === tab);
    const to = { ArrowRight: at + 1, ArrowLeft: at - 1 + TABS.length, Home: 0, End: TABS.length - 1 }[event.key];
    if (to === undefined) return;
    event.preventDefault();
    const next = to % TABS.length;
    onTab(TABS[next][0]);
    list.current?.querySelectorAll<HTMLButtonElement>("button")[next]?.focus();
  }
  return (
    <div className="fdTabs" role="tablist" aria-label="Разделы обратной связи" ref={list} onKeyDown={onKeyDown}>
      {TABS.map(([key, label, short]) => (
        <button key={key} type="button" role="tab" id={`fd-tab-${key}`} aria-controls="fd-panel" aria-selected={tab === key}
          aria-label={counts[key] ? `${label} ${counts[key]}` : label} tabIndex={tab === key ? 0 : -1} onClick={() => onTab(key)}>
          <span className="fdWide">{label}</span><span className="fdShort">{short}</span>
          {counts[key] ? <span className={key === "waiting" ? "fdCount fdCountMain" : "fdCount"}>{counts[key]}</span> : null}
        </button>
      ))}
    </div>
  );
}
