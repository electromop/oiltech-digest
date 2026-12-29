import { useEffect, useId, useMemo, useRef, useState } from "react";
import type { Decision, DiscrepancyAnswer, OutcomeId } from "../../api/feedbackJournal";
import { Chip } from "./Chip";
import { DecisionCard, LabelsCard, type Room } from "./DecisionCard";
import { Icon } from "./icons";
import { GOOD, STATE, labelled, outcomeOf, titleOf, type Lane } from "./lanes";
import { Marked, snippet } from "./textSearch";
import { plural } from "./wording";

// Лента решений одного агента или одного вида. Свёрнутая это строка: имя, полоска, сколько решено, что следующее.
// Раскрытая ведёт по решениям по одному; после решения открывается следующее, и фокус переходит на него.

export type Actions = {
  busy: boolean;
  // Да: решение записано. Нет: не вышло, причину экран показал. null: передумали в окне подтверждения.
  decide: (one: Decision, id: OutcomeId, reason?: string) => Promise<boolean | null>;
  takeBack: (one: Decision) => Promise<boolean>;
  answer: (checkId: number, key: string, answer: DiscrepancyAnswer) => void;
  // Разметка закончена: ответы сохранены, проверка пересчитана. Нет: связи не было, ответы не записаны.
  finishLabels: () => Promise<boolean>;
};

type Step = { key: string; decision: Decision | null };

// Разметка одна на все правила агента, поэтому стоит первой, за ней решения (при поиске только найденные).
function stepsOf(lane: Lane, shown: Decision[]): Step[] {
  const labels = lane.state === "labels" || (labelled(lane.check).total > 0 && Object.keys(lane.check?.answers ?? {}).length > 0);
  return [...(labels ? [{ key: `labels:${lane.check!.id}`, decision: null }] : []),
    ...shown.map((decision) => ({ key: decision.key, decision }))];
}

const WORDS: Record<Lane["kind"], [string, string]> = {
  rule: ["Согласовано", "отклонено"], alarm: ["Решено", ""], edit: ["Принято", "отклонено"],
  sample: ["Просмотрено", ""], reaction: ["Прочитано", ""],
};

export const tick = (one: Decision | null) => (one?.outcome ? (GOOD.has(one.outcome.id) ? "lnYes" : "lnNo") : "");

// Где искать решение: имя, текст правила, слова эксперта, правила под откатом.
export const textsOf = (one: Decision): Array<string | null> => [titleOf(one),
  ...(one.kind === "rule" ? [one.rule.text, ...one.quotes] : one.kind === "alarm" ? (one.rollback?.stops ?? []).map((rule) => rule.text) : [])];

// После каждого шага лента целиком в окне. Не помещается: видны решение и его кнопки, шапка ленты уходит под край; не
// помещается и решение: лента с шапки.
function reveal(box: HTMLElement | null) {
  if (!box) return;
  const top = 56;
  const room = window.innerHeight - top;
  const lane = box.getBoundingClientRect();
  const body = box.querySelector(".lnBody")?.getBoundingClientRect() ?? lane;
  const toBottom = lane.bottom - window.innerHeight + 8;
  const by = lane.height <= room ? (lane.top < top ? lane.top - top : Math.max(0, toBottom))
    : body.height <= room ? toBottom : lane.top - top;
  if (by) window.scrollBy({ top: by });
}

export function DecisionLane({ lane, shown, query, collapsed, start, following, focusOn, actions, onFocused, onToggle, onNext }: {
  lane: Lane;
  shown: Decision[];
  query: string;
  collapsed: boolean;
  // Решение, на котором лента открывается (ссылка с карточки).
  start: string | null;
  following: Lane | null;
  // Ленту раскрыл человек: фокус на её вопрос, один раз (onFocused).
  focusOn: boolean;
  actions: Actions;
  onFocused: () => void;
  onToggle: () => void;
  onNext: (key: string) => void;
}) {
  const steps = useMemo(() => stepsOf(lane, shown), [lane, shown]);
  const isOpen = (step: Step) => (step.decision ? !step.decision.outcome : lane.state === "labels");
  const [picked, setPicked] = useState<string | null>(start);
  const [lastKey, setLastKey] = useState<string | null>(null);
  const [room, setRoom] = useState<Room>({ width: 0, height: 0 });
  const box = useRef<HTMLElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  // Сколько раз шаг сменили: после каждого фокус на вопросе, даже если это тот же шаг (решение взяли назад).
  const [turn, setTurn] = useState(0);
  const bodyId = useId();
  const waiting = steps.filter(isOpen);
  const current = steps.find((step) => step.key === picked) ?? waiting[0] ?? null;
  const at = current ? steps.indexOf(current) : -1;

  useEffect(() => {
    if (typeof ResizeObserver === "undefined" || !box.current) return undefined;
    const measure = () => {
      const now = { width: box.current?.clientWidth ?? 0, height: window.innerHeight };
      setRoom((before) => (before.width === now.width && before.height === now.height ? before : now));
    };
    const watch = new ResizeObserver(measure);
    watch.observe(box.current);
    window.addEventListener("resize", measure);
    return () => {
      watch.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, []);
  function land() {
    heading.current?.focus({ preventScroll: true });
    reveal(box.current);
  }
  useEffect(() => { if (turn) land(); }, [turn]);
  useEffect(() => {
    if (!focusOn || collapsed) return;
    land();
    onFocused();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusOn, collapsed]);

  function go(key: string | null) {
    setPicked(key);
    setTurn((now) => now + 1);
  }

  function next(after: string) {
    const index = steps.findIndex((step) => step.key === after);
    const rest = [...steps.slice(index + 1), ...steps.slice(0, index)].filter(isOpen);
    go(rest[0]?.key ?? null);
  }

  async function decide(one: Decision, id: OutcomeId, reason?: string) {
    setPicked(one.key);
    const done = await actions.decide(one, id, reason);
    if (done === null) return;
    if (done) {
      setLastKey(one.key);
      next(one.key);
    } else go(one.key);
  }

  async function takeBack(one: Decision) {
    if (!(await actions.takeBack(one))) return;
    setLastKey(null);
    go(one.key);
  }

  const settled = shown.filter((one) => one.outcome);
  const [yes, no] = WORDS[lane.kind];
  const good = no ? settled.filter((one) => GOOD.has(one.outcome!.id)).length : settled.length;
  const last = lane.decisions.find((one) => one.key === lastKey && one.can_undo) ?? null;
  const ahead = waiting.find((step) => step.decision)?.decision ?? null;
  const hit = query ? snippet(query, shown.flatMap(textsOf)) : null;
  const labelsFirst = waiting[0] && !waiting[0].decision;

  return (
    <section className={collapsed ? "lnLane" : "lnLane lnOpened"} ref={box} aria-label={lane.title}>
      <header className="lnHead">
        <h2 className="lnTitle">
          <button type="button" className="lnToggle" onClick={onToggle} aria-expanded={!collapsed} aria-controls={bodyId}>
            <span className={waiting.length ? "lnIcon" : "lnIcon lnIconDone"}>
              <Icon name={waiting.length ? lane.icon : "check"} size={24} />
            </span>
            <span className="lnName"><b><Marked text={lane.title} query={query} /></b><small>{lane.note}</small></span>
          </button>
        </h2>
        <ol className="lnTicks" aria-label={`${yes} ${good} из ${shown.length}`}>
          {steps.map((step) => {
            const title = step.decision ? titleOf(step.decision) : "Разметка карточек";
            const state = step.decision ? tick(step.decision) : isOpen(step) ? "" : "lnYes";
            return (
              <li key={step.key} className={`${state}${step === current && !collapsed ? " lnNow" : ""}`}>
                <button type="button" tabIndex={-1} title={title} onClick={() => { go(step.key); if (collapsed) onToggle(); }}>
                  <i /><span>{title}</span>
                </button>
              </li>
            );
          })}
        </ol>
        <p className="lnTally">
          {yes} <b>{good}</b>{settled.length - good ? <>, {no} <b>{settled.length - good}</b></> : null}
          {waiting.length ? <>, осталось <b>{shown.length - settled.length}</b></> : null}
        </p>
        {collapsed ? (
          <p className="lnNext"><small>{hit ? "Нашлось в тексте" : !ahead ? "Всё решено" : labelsFirst ? "После разметки" : "Следующее"}</small>
            {hit ? <Marked text={hit} query={query} /> : ahead ? titleOf(ahead) : "Раскройте, чтобы посмотреть или вернуть"}</p>
        ) : (
          <div className="lnStep">
            {last ? (
              <button type="button" className="fdLink" onClick={() => void takeBack(last)}>
                <Icon name="back" size={16} />{outcomeOf(last).undo} последнее
              </button>
            ) : null}
            {current && steps.length > 1 ? (
              <span>
                <button type="button" aria-label="Предыдущее" disabled={at === 0} onClick={() => go(steps[at - 1].key)}>
                  <Icon name="left" size={20} />
                </button>
                <b>{at + 1}</b> из {steps.length}
                <button type="button" aria-label="Следующее" disabled={at === steps.length - 1} onClick={() => go(steps[at + 1].key)}>
                  <Icon name="right" size={20} />
                </button>
              </span>
            ) : null}
          </div>
        )}
        <span className="lnState">
          {waiting.length ? <LaneChip lane={lane} left={shown.length - settled.length} /> : <Chip tone="ok" icon="check">Готово</Chip>}
        </span>
        <span className="lnArrow"><Icon name="down" size={22} /></span>
      </header>
      <div id={bodyId} hidden={collapsed} className={collapsed ? undefined : "revealIn"}>
        {collapsed ? null : !current ? (
          <Done lane={lane} shown={settled} following={following} heading={heading} onTakeBack={(one) => void takeBack(one)} onNext={onNext} />
        ) : current.decision ? (
          <DecisionCard key={current.key} one={current.decision} lane={lane} room={room} query={query} heading={heading} busy={actions.busy}
            onAct={(one, id, reason) => void decide(one, id, reason)} onLabels={() => go(steps[0].key)}
            onTakeBack={() => void takeBack(current.decision!)} />
        ) : (
          <LabelsCard lane={lane} open={isOpen(current)} heading={heading}
            onAnswer={(key, answer) => actions.answer(lane.check!.id, key, answer)}
            onFinish={async () => {
              const saved = await actions.finishLabels();
              if (saved) next(current.key);
              return saved;
            }} />
        )}
      </div>
    </section>
  );
}

function Done({ lane, shown, following, heading, onTakeBack, onNext }: {
  lane: Lane;
  shown: Decision[];
  following: Lane | null;
  heading: React.RefObject<HTMLHeadingElement>;
  onTakeBack: (one: Decision) => void;
  onNext: (key: string) => void;
}) {
  return (
    <div className="lnDone">
      <h3 ref={heading} tabIndex={-1}>{lane.title}, всё решено</h3>
      <ul>
        {shown.map((one) => {
          const outcome = one.outcome!;
          const words = outcomeOf(one);
          return (
            <li key={one.key} className={tick(one)}>
              <Icon name={GOOD.has(outcome.id) ? "check" : "cross"} size={20} />
              <b>{titleOf(one)}</b>
              <span>{words.short}{outcome.reason ? `, причина «${outcome.reason}»` : ""}</span>
              {one.can_undo ? (
                <button type="button" className="ghostButton compactButton" onClick={() => onTakeBack(one)}>{words.undo}</button>
              ) : null}
            </li>
          );
        })}
      </ul>
      {following ? (
        <button type="button" className="primaryButton" onClick={() => onNext(following.key)}>
          Дальше {following.title}<Icon name="arrow" size={18} />
        </button>
      ) : null}
    </div>
  );
}

function LaneChip({ lane, left }: { lane: Lane; left: number }) {
  if (lane.state) {
    const state = STATE[lane.state];
    const { done, total } = labelled(lane.check);
    return <Chip tone={state.tone} icon={state.icon}>{state.label}{lane.state === "labels" && done ? `, ${done} из ${total}` : ""}</Chip>;
  }
  if (lane.kind === "alarm") return <Chip tone="warn" icon="alert">{plural(left, "Проверьте сдвиг", "Проверьте сдвиги", "Проверьте сдвиги")}</Chip>;
  if (lane.kind === "edit") return <Chip tone="info" icon="user">Ждёт ответа</Chip>;
  return <Chip tone="muted" icon={lane.icon}>К сведению</Chip>;
}
