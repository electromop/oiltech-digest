import { useEffect, useMemo, useRef, useState } from "react";
import type { Decision, Waiting } from "../../api/feedbackJournal";
import type { Tone } from "./Chip";
import { DecisionLane, textsOf, tick, type Actions } from "./DecisionLane";
import { Icon, type IconName } from "./icons";
import { buildLanes, isDecision, type Lane } from "./lanes";
import { Overview } from "./Overview";
import { matches } from "./textSearch";
import { SearchField, ShowcaseSwitch } from "./Toolbar";
import { count, plural, timeLeft, until, when } from "./wording";

// «Ждут решения»: сверху статистика раздела, её плашки служат фильтром, под ней поиск и витрина, ниже своя лента у каждого
// агента и каждого вида решений. При входе ленты свёрнуты.

type StatKey = "ready" | "reason" | "labels" | "blocked" | "waiting" | "alarm" | "edit" | "info" | "done" | "seen";
const STATS: Array<{ key: StatKey; title: string; icon: IconName; tone: Tone }> = [
  { key: "ready", title: "Можно согласовать", icon: "check", tone: "ok" },
  { key: "reason", title: "Нужна причина", icon: "pen", tone: "warn" },
  { key: "labels", title: "Сначала разметка", icon: "list", tone: "info" },
  { key: "blocked", title: "Согласовать нельзя", icon: "stop", tone: "bad" },
  { key: "waiting", title: "Ждут проверки", icon: "clock", tone: "muted" },
  { key: "alarm", title: "Агент решает иначе", icon: "alert", tone: "warn" },
  { key: "edit", title: "Правки участников", icon: "user", tone: "info" },
  { key: "info", title: "К сведению", icon: "message", tone: "muted" },
  { key: "done", title: "Уже решено", icon: "check", tone: "ok" },
];

function statOf(one: Decision, lane: Lane): StatKey {
  // Прочитанный отклик решением не считается: число сходится с «Решено N из M».
  if (one.outcome) return isDecision(one) ? "done" : "seen";
  if (one.kind === "rule") return lane.state ?? "waiting";
  return one.kind === "alarm" || one.kind === "edit" ? one.kind : "info";
}

const showcaseOf = (one: Decision) => (one.kind === "rule" ? one.rule.category
  : one.kind === "edit" || one.kind === "reaction" ? one.showcase : null);
const numbersOf = (one: Decision) => [String(one.id), ...(one.kind === "edit" || one.kind === "reaction" ? [String(one.signal_id)]
  : one.kind === "rule" ? one.basis.map((source) => String(source.signal_id)) : [])];

export function WaitingTab({ waiting, start, actions, onHistory }: {
  waiting: Waiting;
  // Правка участника, к которой ведёт ссылка с карточки.
  start: number | null;
  actions: Actions;
  onHistory: () => void;
}) {
  // Порядок лент держится, пока раздел открыт: решённая не уезжает вниз из-под рук.
  const order = useRef<string[]>([]);
  const lanes = useMemo(() => {
    const built = buildLanes(waiting);
    const places = new Map(built.map((lane, index) => {
      const known = order.current.indexOf(lane.key);
      return [lane.key, known < 0 ? order.current.length + index : known];
    }));
    built.sort((a, b) => places.get(a.key)! - places.get(b.key)!);
    order.current = built.map((lane) => lane.key);
    return built;
  }, [waiting]);
  const all = lanes.flatMap((lane) => lane.decisions.map((one) => ({ one, stat: statOf(one, lane) })));
  const first = useRef(lanes.find((lane) => lane.kind === "edit" && lane.decisions.some((one) => one.id === start)) ?? null);
  const [query, setQuery] = useState("");
  // Плашка запоминает номера решений на миг нажатия: решённое не пропадает из-под рук, пока человек в этой ленте.
  const [stat, setStat] = useState<{ key: StatKey; keys: Set<string> } | null>(null);
  const [showcase, setShowcase] = useState("");
  const [open, setOpen] = useState<Set<string>>(new Set(first.current ? [first.current.key] : []));
  // Лента, которую только что раскрыл человек: она заберёт фокус один раз. Вернётся после фильтра, фокус останется в поиске.
  const [focusOn, setFocusOn] = useState<string | null>(first.current?.key ?? null);
  const search = useRef<HTMLInputElement>(null);
  const words = query.trim().replace(/[#№]/g, "");
  const decisions = all.filter(({ one }) => isDecision(one));
  const left = decisions.filter(({ one }) => !one.outcome);
  const rulesWait = left.some(({ one }) => one.kind === "rule");

  const visible = lanes.map((lane) => ({ lane, shown: lane.decisions.filter((one) => (!stat || stat.keys.has(one.key))
    && (!showcase || !showcaseOf(one) || showcaseOf(one) === showcase)
    && matches(words, lane.title, lane.note, ...numbersOf(one), ...textsOf(one))) })).filter((lane) => lane.shown.length);
  const found = visible.reduce((sum, lane) => sum + lane.shown.length, 0);

  function toggle(key: string, on: boolean) {
    setOpen((current) => {
      const next = new Set(current);
      if (on) next.add(key);
      else next.delete(key);
      return next;
    });
    if (on) setFocusOn(key);
  }

  function reset() {
    setQuery("");
    setStat(null);
    setShowcase("");
  }

  // Лента кончилась: сначала следующая из найденных, потом любая, где ещё есть что решать.
  function following(key: string): Lane | null {
    const at = lanes.findIndex((lane) => lane.key === key);
    const rest = [...lanes.slice(at + 1), ...lanes.slice(0, at)].filter((lane) => lane.decisions.some((one) => !one.outcome));
    return rest.find((lane) => visible.some((one) => one.lane === lane)) ?? rest[0] ?? null;
  }

  return (
    <div className="fdStack">
      {all.some(({ one }) => !one.outcome) ? null : <Empty when={when(waiting.next_slice_at)} done={decisions.length} onHistory={onHistory} />}
      {lanes.length ? (
        <>
          <Overview number={left.length} label={plural(left.length, "решение ждёт вас", "решения ждут вас", "решений ждут вас")}
            lead={rulesWait ? `Новые правила решите до ${until(waiting.next_slice_at)}` : "Новых правил сейчас нет"}
            note={rulesWait ? `${timeLeft(waiting.now, waiting.next_slice_at)}. Нерешённое уйдёт в историю, придёт новый список.`
              : left.some(({ one }) => one.kind === "edit") ? `Правка участника ждёт ${count(waiting.edit_days, "день", "дня", "дней")}, у предупреждений срока нет.`
                : "У предупреждений срока нет, решайте, когда удобно."}
            strip={<><span>Решено {decisions.length - left.length} из {decisions.length}</span><TotalStrip lanes={lanes} /></>}
            tilesLabel="Что ждёт решения" value={stat?.key ?? null}
            tiles={STATS.map((one) => ({ ...one, count: all.filter((each) => each.stat === one.key).length }))
              .filter((one) => one.count || one.key === "done")}
            onPick={(key) => setStat(key && { key, keys: new Set(all.filter((one) => one.stat === key).map(({ one }) => one.key)) })} />
          <div className="fdFilters">
            <SearchField value={query} onChange={setQuery} field={search} label="Найти решение"
              placeholder="Найти решение по словам, агенту или номеру карточки" />
            <div className="fdFiltersEnd">
              <ShowcaseSwitch value={showcase} onChange={setShowcase} />
              <button type="button" className="ghostButton"
                onClick={() => setOpen(open.size ? new Set() : new Set(visible.map(({ lane }) => lane.key)))}>
                {open.size ? "Свернуть все" : "Раскрыть все"}
              </button>
            </div>
          </div>
          {words || stat || showcase ? (
            <p className="fdFound" role="status">
              {found ? `Показано ${found} из ${all.length}` : "По этим словам и фильтрам решений нет"}
              <button type="button" className="fdLink" onClick={() => { reset(); search.current?.focus(); }}>Сбросить</button></p>
          ) : null}
          <div className="lnRows">
            {visible.map(({ lane, shown }) => (
              <DecisionLane key={lane.key} lane={lane} shown={shown} query={words} collapsed={!open.has(lane.key)} actions={actions}
                start={lane.key === first.current?.key ? `edit:${start}` : null} following={following(lane.key)}
                onToggle={() => toggle(lane.key, !open.has(lane.key))} focusOn={focusOn === lane.key} onFocused={() => setFocusOn(null)}
                onNext={(key) => {
                  if (!visible.some((one) => one.lane.key === key)) reset();
                  toggle(lane.key, false);
                  toggle(key, true);
                }} />
            ))}
          </div>
        </>
      ) : null}
    </div>
  );
}

// Полоска всех решений: деление на каждое, лента от ленты отделена промежутком.
function TotalStrip({ lanes }: { lanes: Lane[] }) {
  return (
    <div className="lnTotal" aria-hidden="true">
      {lanes.filter((lane) => isDecision(lane.decisions[0])).map((lane) => (
        <span key={lane.key} style={{ flexGrow: lane.decisions.length }}>
          {lane.decisions.map((one) => <i key={one.key} className={tick(one)} />)}
        </span>
      ))}
    </div>
  );
}

function Empty({ when: day, done, onHistory }: { when: string; done: number; onHistory: () => void }) {
  const heading = useRef<HTMLHeadingElement>(null);
  // Последнее решение ставит фокус внутри своей ленты, итог важнее: он появляется позже и забирает фокус.
  useEffect(() => { if (done) window.setTimeout(() => heading.current?.focus(), 0); }, [done]);
  return (
    <div className="fdEmpty">
      <Icon name="check" size={40} />
      <h2 ref={heading} tabIndex={-1}>{done ? `Готово, принято ${count(done, "решение", "решения", "решений")}` : "Решать нечего"}</h2>
      <p>Новые правила появятся {day}, после разбора отметок. Правки участников и сдвиги в решениях агентов придут сюда сразу.</p>
      <button type="button" className="ghostButton" onClick={onHistory}>Открыть историю правил</button>
    </div>
  );
}
