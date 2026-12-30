import type { IndustryEvent } from "../../api/industryEvents";
import { orderKey, untilStart, when } from "./dates";
import { SignButton } from "./EventRow";
import type { Hands } from "./hands";
import { textWidth } from "./measure";
import { cityOf, countEvents, countSignals, isHome } from "./model";

// «Ближайшие» рядом с картой и подсказка пустых «Моих». Строка занимает плашку по ширине и по высоте: её вид выбирает
// раскладка страницы (layout.ts).

export type NearLook = "tight" | "usual" | "big" | "cards";
const PADDING = 40;
const withVenue = (e: IndustryEvent) => [cityOf(e), e.venue].filter(Boolean).join(", ");

function Top({ e, today }: { e: IndustryEvent; today: string }) {
  return (
    <span className="cvNearTop">
      <b>{e.past ? countSignals(e.signals) : when(e)}</b><span>{e.past ? when(e) : untilStart(e, today)}</span></span>
  );
}

function BigCard({ e, hands }: { e: IndustryEvent; hands: Hands }) {
  return (
    <li className="cvBig" onMouseEnter={() => hands.onLit([e.id])} onMouseLeave={() => hands.onLit([])}>
      <Top e={e} today={hands.today} />
      <h3>{e.name}</h3>
      <p>{withVenue(e)}</p>
      <p className="cvBigActs">
        {e.past ? null : <SignButton e={e} onSignup={hands.onSignup} />}
        <button type="button" className="cvJump" aria-label={`Подробнее, ${e.name}`} onClick={() => hands.onOpen(e)}>подробнее</button>
      </p>
    </li>
  );
}

function NearRow({ e, look, width, hands }: { e: IndustryEvent; look: NearLook; width: number; hands: Hands }) {
  const big = look === "big";
  // Полное название и площадка, когда помещаются в строку целиком, иначе короткое название и город.
  const fits = (text: string, size: number, bold: boolean) => textWidth(text, size, bold) < width - PADDING;
  const place = withVenue(e);
  return (
    <li>
      <button type="button" className={`cvNear cvNear-${look}`} onClick={() => hands.onOpen(e)} onMouseEnter={() => hands.onLit([e.id])}
        onMouseLeave={() => hands.onLit([])}>
        <Top e={e} today={hands.today} />
        <strong>{fits(e.name, big ? 20 : 16, true) ? e.name : e.short}</strong>
        <span>{look !== "tight" && fits(place, big ? 16 : 14, false) ? place : cityOf(e)}</span>
      </button>
    </li>
  );
}

type Props = { list: IndustryEvent[]; total: number; past: boolean; look: NearLook; count: number; width: number; hands: Hands; onAll: () => void };

export function NearEvents({ list, total, past, look, count, width, hands, onAll }: Props) {
  const title = past ? "Больше всего сигналов" : "Ближайшие";
  const top = past ? [...list].sort((a, b) => b.signals - a.signals) : list.filter((e) => e.starts_on && !e.past);
  return (
    <section className={look === "cards" ? "cvNext cvNextRow" : "cvNext"} aria-label={title}>
      <h2>{title}{total > 1 ? <button type="button" className="cvJump" onClick={onAll}>все {countEvents(total)}</button> : null}</h2>
      <ul>
        {top.slice(0, count).map((e) => (look === "cards" ? <BigCard key={e.id} e={e} hands={hands} />
          : <NearRow key={e.id} e={e} look={look} width={width} hands={hands} />))}
      </ul>
    </section>
  );
}

// Пока отметок нет, «Мои» предлагают ближайшие мероприятия, сначала российские: отметить можно здесь же.
export function EmptyMine({ events, columns, rows, hands, onAll }: { events: IndustryEvent[]; columns: number; rows: { home: number; away: number };
  hands: Hands; onAll: () => void }) {
  const near = (home: boolean, n: number) => events.filter((e) => isHome(e) === home && e.starts_on && !e.past)
    .sort((a, b) => orderKey(a).localeCompare(orderKey(b))).slice(0, n);
  const blocks = [{ title: "Ближайшие в России", list: near(true, columns * rows.home) }, { title: "Ближайшие в мире", list: near(false, columns * rows.away) }]
    .filter((block) => block.list.length);
  return (
    <div className="cvEmpty">
      <h2>Здесь будут ваши конференции</h2>
      <p>Нажмите «Записаться» и отметьте «Я собираюсь». Список видите только вы, он одинаков на компьютере и в Telegram. Его можно
        выгрузить в календарь или в таблицу.</p>
      {blocks.map((block, i) => (
        <section key={block.title} className="cvNext" aria-label={block.title}>
          <h2>{block.title}{i ? null : <button type="button" className="cvJump" onClick={onAll}>все предстоящие</button>}</h2>
          <ul style={{ gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))` }}>{block.list.map((e) => <BigCard key={e.id} e={e} hands={hands} />)}</ul>
        </section>
      ))}
    </div>
  );
}
