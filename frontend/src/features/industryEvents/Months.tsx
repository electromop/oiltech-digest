import type { ReactNode } from "react";
import type { IndustryEvent } from "../../api/industryEvents";
import { monthKey, monthTitle, shortRange } from "./dates";
import { EventRow } from "./EventRow";
import type { Hands } from "./hands";
import { Icon } from "./icons";
import { useWidth } from "./measure";
import { countEvents, isHome } from "./model";

// Месяцы полосками: свёрнутая полоска уже называет мероприятия, раскрытая показывает их строками. «Мои» тем же списком.

const WIDE = 1900;
export const monthOf = (e: IndustryEvent) => monthKey(e) || "none";
export const monthId = (key: string) => `cv-month-${key}`;

function Chip({ e, tick }: { e: IndustryEvent; tick: boolean }) {
  return (
    <span className={["cvMeet cvChip", isHome(e) ? "cvHome" : "cvAway", e.starts_on ? "" : "cvLoose"].filter(Boolean).join(" ")}>
      <i /><span>{tick && e.planned ? "✓ " : ""}{e.starts_on ? `${shortRange(e)} ` : ""}{e.short}</span></span>
  );
}

type Props = {
  title: string;
  list: IndustryEvent[];
  mine: boolean;
  opened: string[];
  onToggle: (key: string) => void;
  onAll: (keys: string[]) => void;
  hands: Hands;
  // Выгрузка своих мероприятий: на сайте ссылками, в кабинете кнопками.
  exports?: ReactNode;
};

export function Months({ title, list, mine, opened, onToggle, onAll, hands, exports }: Props) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const keys = [...new Set(list.map(monthOf))];
  const every = keys.every((key) => opened.includes(key));
  const wide = width >= WIDE;
  const half = Math.ceil(keys.length / 2);
  const columns = wide && keys.length > 1 ? [keys.slice(0, half), keys.slice(half)] : [keys];
  return (
    <div ref={ref} className="cvMonths" id="cv-months">
      <header>
        <h2>{title}</h2>
        <div>
          {exports}
          {hands.phone && mine ? null : (
            <button type="button" className="ghostButton compactButton" onClick={() => onAll(every ? [] : keys)}>{every ? "Свернуть все" : "Раскрыть все"}</button>
          )}
        </div>
      </header>
      <div className={columns.length > 1 ? "cvBars cvBarsPair" : "cvBars"}>
        {columns.map((column) => (
          <div key={column[0]}>
            {column.map((key) => {
              const inside = list.filter((e) => monthOf(e) === key);
              const on = opened.includes(key);
              return (
                <section key={key} id={monthId(key)} className={on ? "cvBar cvBarOn" : "cvBar"}>
                  <h3>
                    <button type="button" aria-expanded={on} onClick={() => onToggle(key)} onMouseEnter={() => hands.onLit(inside.map((e) => e.id))}
                      onMouseLeave={() => hands.onLit([])}>
                      <Icon name="down" size={20} />
                      <strong>{key === "none" ? "Дата не объявлена" : `${monthTitle(key)} ${key.slice(0, 4)}`}</strong>
                      {on ? <span /> : <span className="cvPeek">{inside.map((e) => <Chip key={e.id} e={e} tick={!mine} />)}</span>}
                      <span className="cvCount">{countEvents(inside.length)}</span>
                    </button>
                  </h3>
                  {on ? (
                    <ul className={wide && columns.length === 1 && inside.length > 1 ? "cvTwo" : undefined}>
                      {inside.map((e) => <EventRow key={e.id} e={e} hands={hands} />)}
                    </ul>
                  ) : null}
                </section>
              );
            })}
          </div>
        ))}
      </div>
    </div>
  );
}
