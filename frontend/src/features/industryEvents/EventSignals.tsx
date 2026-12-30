import { useEffect, useState } from "react";
import type { EventSignal, IndustryEvent, SignalStep } from "../../api/industryEvents";
import { dayOfMonth } from "./dates";
import type { Hands } from "./hands";
import { cardUrl } from "./links";
import { count, plural, STEPS } from "./model";
import { Tabs } from "./Tabs";

// Сигналы прошедшего мероприятия: сначала сильные, одним списком. В строке видно, что случилось, откуда новость и когда она
// вышла. Номер ведёт на карточку.

const MORE = 20;

function CardLink({ signal, onCard, className, children, label }: { signal: EventSignal; onCard: Hands["onCard"]; className?: string;
  children: string; label?: string }) {
  return (
    <a className={className} href={cardUrl(signal)} aria-label={label} target={onCard ? undefined : "_blank"} rel="noopener noreferrer"
      onClick={onCard ? (event) => {
        event.preventDefault();
        // Safari по нажатию фокус на ссылку не ставит, а кабинет возвращается к ней по фокусу.
        event.currentTarget.focus();
        onCard(signal);
      } : undefined}>{children}</a>
  );
}

export function EventSignals({ e, hands }: { e: IndustryEvent; hands: Hands }) {
  const [signals, setSignals] = useState<EventSignal[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [chosen, setChosen] = useState<SignalStep | null>(null);
  const page = hands.phone ? 5 : 8;
  const [shown, setShown] = useState(page);
  useEffect(() => {
    let cancelled = false;
    setFailed(false);
    hands.signals(e.id).then((found) => { if (!cancelled) setSignals(found); }).catch(() => { if (!cancelled) setFailed(true); });
    return () => { cancelled = true; };
    // Сервер досчитал публикации, и чисел стало других: открытый список перечитывается, прежний пока на экране.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [e.id, e.signals, e.others, attempt]);

  const others = e.others ? `${count(e.others, "публикация называет", "публикации называют", "публикаций называют")} мероприятие, в ленты ${
    plural(e.others, "она не вошла", "они не вошли", "они не вошли")}.` : "";
  if (failed) {
    return (
      <div className="cvSignals cvWait" role="alert">Сигналы не загрузились.
        <button type="button" className="ghostButton compactButton" onClick={() => setAttempt(attempt + 1)}>Повторить</button></div>
    );
  }
  if (!signals) return <p className="cvSignals cvWait" role="status">Загружаем сигналы</p>;
  if (!signals.length) return <p className="cvSignals cvWait">{others}</p>;

  const steps = STEPS.map(([key, title]) => ({ key, title, items: signals.filter((one) => one.step === key) }))
    // «Без балла» бывает редко: вкладка есть, только когда есть что показать.
    .filter((one) => one.key !== "none" || one.items.length);
  const open = steps.find((one) => one.key === chosen) ?? steps.find((one) => one.items.length)!;
  return (
    <div className="cvSignals">
      <Tabs label="Сила сигналов" className="cvSteps" open={open.key} onOpen={(key) => { setChosen(key); setShown(page); }}
        items={steps.map(({ key, title, items }) => ({ key, title, count: items.length, off: !items.length }))} />
      <p className="cvSignalsHead" aria-hidden="true"><span>Сигнал</span><span>Источник и день</span><span>Карточка</span></p>
      <ol>
        {open.items.slice(0, shown).map((one) => (
          <li key={one.id}>
            <div><CardLink signal={one} onCard={hands.onCard}>{one.title}</CardLink>{one.summary ? <p>{one.summary}</p> : null}</div>
            <p className="cvFrom"><b>{one.source ?? "источник не указан"}</b><span>{dayOfMonth(one.date)}</span></p>
            <CardLink signal={one} onCard={hands.onCard} className="cvNo" label={`Открыть карточку №${one.id}`}>{`№${one.id}`}</CardLink>
          </li>
        ))}
      </ol>
      {shown < open.items.length || others ? (
        <p className="cvMore">
          {shown < open.items.length ? (
            <button type="button" className="ghostButton compactButton" onClick={() => setShown(shown + MORE)}>
              Показать ещё {Math.min(MORE, open.items.length - shown)}</button>
          ) : null}
          {others ? <span>Ещё {others}</span> : null}
        </p>
      ) : null}
    </div>
  );
}
