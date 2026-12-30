import { useMemo } from "react";
import type { IndustryEvent } from "../../api/industryEvents";
import { Toolbar } from "../feedbackJournal/Toolbar";
import { dayOfMonth, daysIn, monthKey, monthTitle, orderKey, shiftMonth, shortMonth, shortRange } from "./dates";
import { textWidth, useWidth } from "./measure";
import { cityOf, countEvents, isHome } from "./model";
import type { Tab } from "./useEventsView";

// Лента года: месяцы блоками, мероприятия стоят внутри, как встречи в календаре. Черта встречи стоит на первом дне
// мероприятия, рядом дата и название. Оранжевая черта подписана сегодняшним числом.

const LANE = 28;
const BAR = 4;
const EDGE = 16;
const YEAR_FITS = 60;
type Meet = { e: IndustryEvent; x: number; w: number; turned: boolean; lane: number };

type Props = {
  list: IndustryEvent[];
  tab: Tab;
  today: string;
  opened: string[];
  onMonth: (key: string) => void;
  onOpen: (e: IndustryEvent) => void;
  lit: number[];
  onLit: (ids: number[]) => void;
};

// Какие месяцы показать: вперёд на год от нынешнего, у прошедших от самого раннего до нынешнего. Мероприятие, которое началось в
// прошлом месяце и ещё идёт, начинает ленту со своего.
function monthsOf(list: IndustryEvent[], tab: Tab, now: string): string[] {
  const keys = list.map(monthKey).filter(Boolean).sort();
  const first = tab === "past" ? keys[0] ?? shiftMonth(now, -3) : [now, keys[0] ?? now].sort()[0];
  const last = tab === "past" ? now : [shiftMonth(now, 11), keys[keys.length - 1] ?? now].sort()[1];
  const months = [first];
  while (months[months.length - 1] < last) months.push(shiftMonth(months[months.length - 1], 1));
  return months;
}

export function Ribbon({ list, tab, today, opened, onMonth, onOpen, lit, onLit }: Props) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const size = width >= 1900 ? 16 : 14;
  const months = useMemo(() => monthsOf(list, tab, today.slice(0, 7)), [list, tab, today]);
  const undated = useMemo(() => list.filter((e) => !monthKey(e)).sort((a, b) => orderKey(a).localeCompare(orderKey(b))), [list]);
  const label = (e: IndustryEvent) => `${tab !== "mine" && e.planned ? "✓ " : ""}${e.starts_on ? `${shortRange(e)} ` : ""}${e.short}`;
  const tail = undated.length ? Math.min(width * 0.22, Math.max(...undated.map((e) => textWidth(label(e), size))) + 34) : 0;
  const column = (width - tail) / months.length;
  const xOf = (iso: string) => (months.indexOf(iso.slice(0, 7)) + (Number(iso.slice(8)) - 1) / daysIn(iso.slice(0, 7))) * column;
  const { meets, lanes } = useMemo(() => {
    const ends: number[] = [];
    const first = (e: IndustryEvent) => e.starts_on ?? `${e.month}-01`;
    const placed = list.filter((e) => months.includes(monthKey(e))).sort((a, b) => first(a).localeCompare(first(b))).map((e): Meet => {
      const at = xOf(first(e));
      const w = BAR + textWidth(label(e), size) + 20;
      // У правого края название встаёт слева от своего дня.
      const turned = at + w > width - tail - 2;
      const x = turned ? Math.max(0, at + BAR - w) : at;
      const free = ends.findIndex((end) => end + 6 <= x);
      const lane = free < 0 ? ends.length : free;
      ends[lane] = x + w;
      return { e, x, w, turned, lane };
    });
    return { meets: placed, lanes: Math.max(ends.length, undated.length, 2) };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [list, months, width, tail, size, tab]);
  const now = Math.min(width - tail - 1, xOf(today));
  const flip = now > width * 0.6;
  const home = list.some(isHome);
  const away = list.some((e) => !isHome(e));
  const light = (e: IndustryEvent) => ({ onMouseEnter: () => onLit([e.id]), onMouseLeave: () => onLit([]), onFocus: () => onLit([e.id]), onBlur: () => onLit([]) });
  const look = (e: IndustryEvent, loose: boolean) => (
    ["cvMeet", isHome(e) ? "cvHome" : "cvAway", loose ? "cvLoose" : "", lit.includes(e.id) ? "cvLit" : ""].filter(Boolean).join(" "));

  return (
    <section ref={ref} className="cvRibbon" aria-label="Лента года"
      style={{ fontSize: size, ["--lanes" as string]: lanes, ["--lane" as string]: `${LANE}px` }}>
      <p className="cvToday" style={flip ? { right: width - now } : { left: now }}>сегодня, {dayOfMonth(today)}</p>
      <p className="cvLegend" style={flip ? { left: EDGE } : { right: EDGE }}>
        {home && away ? <><span><i className="cvHome" />в России</span><span><i className="cvAway" />в других странах</span></> : null}
        {list.some((e) => !e.starts_on) ? <span><i className="cvDash" />точных дат нет</span> : null}
      </p>
      <Toolbar label="Месяцы" className="cvBlocks">
        {months.map((key, i) => {
          const inside = list.filter((e) => monthKey(e) === key);
          // В узкой графе год налез бы на соседний месяц.
          const year = column > YEAR_FITS && (key.endsWith("-01") || (i === 0 && column > 96));
          return (
            <button key={key} type="button" style={{ width: column }} disabled={!inside.length} aria-pressed={opened.includes(key)}
              aria-label={`${monthTitle(key)} ${key.slice(0, 4)}, ${countEvents(inside.length)}`} onClick={() => onMonth(key)}
              onMouseEnter={() => onLit(inside.map((e) => e.id))} onMouseLeave={() => onLit([])}>
              <span>{shortMonth(key)}{year ? <small> {key.slice(0, 4)}</small> : null}</span>
            </button>
          );
        })}
        {tail ? (
          <button type="button" style={{ width: tail }} aria-pressed={opened.includes("none")} onClick={() => onMonth("none")}><span>без даты</span></button>
        ) : null}
      </Toolbar>
      <div className="cvMeets">
        {meets.map(({ e, x, w, turned, lane }) => (
          <button key={e.id} type="button" className={look(e, !e.starts_on)} style={{ left: x, width: w, top: lane * LANE }}
            title={`${e.name}, ${cityOf(e)}`} onClick={() => onOpen(e)} {...light(e)}>
            {e.starts_on ? <i style={{ [turned ? "right" : "left"]: 0, width: BAR }} /> : null}
            <span style={{ paddingLeft: turned || !e.starts_on ? 8 : BAR + 8 }}>{label(e)}</span>
          </button>
        ))}
        {undated.map((e, i) => (
          <button key={e.id} type="button" className={look(e, true)} style={{ left: width - tail + 8, width: tail - 14, top: i * LANE }}
            title={e.name} onClick={() => onOpen(e)} {...light(e)}><span style={{ paddingLeft: 7 }}>{label(e)}</span></button>
        ))}
      </div>
      <i className="cvNow" style={{ left: now }} />
    </section>
  );
}
