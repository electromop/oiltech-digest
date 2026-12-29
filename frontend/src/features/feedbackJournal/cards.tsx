import { createContext, useContext, useMemo, useState, type ReactNode } from "react";
import type { Source } from "../../api/feedbackJournal";
import { CardDrawer, type Opened } from "./CardDrawer";
import { useRevealed } from "./useRevealed";
import { count, dayMonth } from "./wording";

// Номер карточки в любом разделе открывает её и отметку эксперта в боковой панели, не уводя с экрана: видно, есть ли за
// правилом обратная связь, даже если карточку уже убрали из лент.

const Cards = createContext<(what: Opened) => void>(() => undefined);
const useCardDrawer = () => useContext(Cards);

export function CardsProvider({ onUnauthorized, children }: { onUnauthorized: () => void; children: ReactNode }) {
  const [opened, setOpened] = useState<Opened | null>(null);
  return (
    <Cards.Provider value={setOpened}>
      {children}
      {opened ? <CardDrawer what={opened} onClose={() => setOpened(null)} onUnauthorized={onUnauthorized} /> : null}
    </Cards.Provider>
  );
}

export function CardNumber({ id, mark = null, quote = null, title = "Карточка", children }: {
  id: number;
  mark?: number | null;
  quote?: string | null;
  title?: string;
  children?: ReactNode;
}) {
  const open = useCardDrawer();
  return (
    <button type="button" className="fdLink cdNumber" onClick={() => open({ title, items: [{ card: id, mark, quote }] })}>
      {children ?? `№${id}`}
    </button>
  );
}

const PREFIX = /^Что исправить \/ проверить: /;

// Откуда правило: слова эксперта, под каждыми карточка и отметка. Сначала процитированные.
export function Basis({ items, limit, title }: { items: Source[]; limit: number; title: string }) {
  const open = useCardDrawer();
  const [all, setAll] = useState(false);
  const { box, focusFrom } = useRevealed<HTMLOListElement>(".cdSource");
  const links = useMemo(() => items.map((one) => ({ card: one.signal_id, mark: one.mark, quote: one.quote })), [items]);
  if (!items.length) return <p className="cdMissing">Отметок за этим правилом не осталось.</p>;
  return (
    <>
      <ol className="fdQuotes" ref={box}>
        {(all ? items : items.slice(0, limit)).map((one, index) => (
          <li className="fdQuote" key={one.mark}>
            <p>{one.quote ?? one.opening.replace(PREFIX, "")}</p>
            <button type="button" className="cdSource" onClick={() => open({ title, items: links, at: index })}>
              <b>№{one.signal_id}</b><span>{one.title}</span>
              <small>{one.verdict_label ?? "Правка без оценки"}, {dayMonth(one.at)}</small>
            </button>
          </li>
        ))}
      </ol>
      {items.length > limit && !all ? (
        <button type="button" className="fdLink" onClick={() => { setAll(true); focusFrom(limit); }}>
          Ещё {count(items.length - limit, "отметка", "отметки", "отметок")}
        </button>
      ) : null}
    </>
  );
}

// Та же дорога к отметкам там, где правило показано без цитат: история правил, правила за сдвигом.
export function BasisLink({ marks, quotes, title }: { marks: number[]; quotes: string[]; title: string }) {
  const open = useCardDrawer();
  if (!marks.length) return null;
  return (
    <button type="button" className="fdLink" onClick={() => open({ title, items: marks.map((mark) => ({ mark })), quotes })}>
      Откуда правило, {count(marks.length, "отметка", "отметки", "отметок")}
    </button>
  );
}
