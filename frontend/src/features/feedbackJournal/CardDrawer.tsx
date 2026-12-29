import { useEffect, useRef, useState } from "react";
import { ApiError } from "../../api/client";
import { getCards, type CardInfo, type CardMark } from "../../api/feedbackJournal";
import { Chip, type Tone } from "./Chip";
import { Icon } from "./icons";
import { dayMonth } from "./wording";

// Боковая панель: карточка и отметка эксперта целиком, слова из правила выделены, стрелки листают остальные отметки.

type Item = { card?: number; mark?: number | null; quote?: string | null };
// quotes: слова правила, чья отметка заранее не известна: панель находит их в тексте сама.
export type Opened = { title: string; items: Item[]; at?: number; quotes?: string[] };
type Loaded = { cards: Map<number, CardInfo>; marks: Map<number, CardMark> };

const PLACES: Record<CardInfo["place"], [string, Tone]> = {
  shown: ["Видна в ленте", "ok"], removed: ["Убрана из лент", "muted"], rejected: ["Отклонена", "muted"],
  merged: ["Склеена с повтором", "muted"],
};

const flat = (text: string) => text.replace(/ё/g, "е").replace(/\s+/g, " ").trim().toLowerCase();
const textOf = (mark: CardMark) => [mark.reason, mark.comment, mark.corrected_title, mark.corrected_thesis].filter(Boolean).join(" ");

function platformLink(card: Pick<CardInfo, "id" | "showcase" | "place" | "merged_into">): string {
  const screen = card.showcase === "business" ? "business-feed" : "signal-radar";
  // Склеенная карточка живёт внутри главной; убранной и отклонённой в ленте нет, она в «Отклонённых».
  const id = card.place === "merged" && card.merged_into ? card.merged_into : card.id;
  const hidden = card.place === "removed" || card.place === "rejected" ? "&hidden=1" : "";
  return `?screen=${screen}&q=${encodeURIComponent(`#${id}`)}${hidden}`;
}

export function CardDrawer({ what, onClose, onUnauthorized }: { what: Opened; onClose: () => void; onUnauthorized: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const pressed = useRef(false);
  const [at, setAt] = useState(what.at ?? 0);
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const box = dialog.current;
    const native = Boolean(box && typeof box.showModal === "function");
    const opener = document.activeElement;
    if (box && native) box.showModal();
    else box?.setAttribute("open", "");
    const root = document.documentElement;
    const before = root.style.overflow;
    root.style.overflow = "hidden";
    // Без нативного окна (тесты) Escape ловит документ, в браузере само окно.
    const onKey = (event: KeyboardEvent) => { if (event.key === "Escape") onClose(); };
    if (!native) document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      root.style.overflow = before;
      if (box?.open && native) box.close();
      if (opener instanceof HTMLElement) opener.focus({ preventScroll: true });
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function load() {
    setFailed(false);
    try {
      const found = await getCards(what.items.flatMap((one) => (one.mark ? [one.mark] : [])),
        what.items.flatMap((one) => (one.card && !one.mark ? [one.card] : [])));
      setLoaded({ cards: new Map(found.cards.map((one) => [one.id, one])), marks: new Map(found.marks.map((one) => [one.id, one])) });
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) onUnauthorized();
      else setFailed(true);
    }
  }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { void load(); }, []);
  useEffect(() => { heading.current?.focus(); }, [at, loaded]);

  const item = what.items[at];
  const mark = item.mark ? loaded?.marks.get(item.mark) ?? null : null;
  const card = loaded?.cards.get(item.card ?? mark?.signal_id ?? 0) ?? null;
  const quote = item.quote ?? (mark ? what.quotes?.find((one) => flat(textOf(mark)).includes(flat(one))) : null) ?? null;

  return (
    <dialog ref={dialog} className="cdDrawer statsDrawer" aria-labelledby="cd-title" onCancel={(event) => { event.preventDefault(); onClose(); }}
      onPointerDown={(event) => { pressed.current = event.target === event.currentTarget; }}
      onClick={(event) => { if (pressed.current && event.target === event.currentTarget) onClose(); }}>
      <div className="cdInner">
        <header>
          <p>{what.title}</p>
          {what.items.length > 1 ? (
            <span className="cdStep">
              <button type="button" aria-label="Предыдущая отметка" disabled={at === 0} onClick={() => setAt(at - 1)}>
                <Icon name="left" size={20} />
              </button>
              <b>{at + 1}</b> из {what.items.length}
              <button type="button" aria-label="Следующая отметка" disabled={at === what.items.length - 1} onClick={() => setAt(at + 1)}>
                <Icon name="right" size={20} />
              </button>
            </span>
          ) : null}
          <button type="button" className="cdClose" aria-label="Закрыть" onClick={onClose}><Icon name="cross" size={22} /></button>
        </header>
        <div className="cdBody" key={at}>
          {card ? <CardView card={card} heading={heading} /> : (
            <section>
              <h2 id="cd-title" ref={heading} tabIndex={-1}>
                {failed ? "Карточка не загрузилась" : loaded ? "Карточки больше нет в лентах" : "Загружаем карточку"}
              </h2>
              {failed ? <button type="button" className="ghostButton" onClick={() => void load()}>Повторить</button> : null}
            </section>
          )}
          {mark ? <MarkView mark={mark} quote={quote} /> : null}
        </div>
      </div>
    </dialog>
  );
}

function CardView({ card, heading }: { card: CardInfo; heading: React.RefObject<HTMLHeadingElement> }) {
  const [place, tone] = PLACES[card.place];
  const about = [card.theme && card.theme !== "не классифицировано" ? card.theme : null,
    card.band_label ? `оценка платформы «${card.band_label}»` : null].filter(Boolean).join(", ");
  return (
    <section>
      <p className="cdMeta">№{card.id}, {card.showcase === "business" ? "бизнес-лента" : "технологический радар"} <Chip tone={tone}>{place}</Chip></p>
      <h2 id="cd-title" ref={heading} tabIndex={-1}>{card.title}</h2>
      {card.summary ? <p>{card.summary}</p> : null}
      {about ? <p className="cdMeta">{about}</p> : null}
      <a className="fdLink" href={platformLink(card)} target="_blank" rel="noopener noreferrer">
        {card.place === "merged" ? `Открыть главную карточку №${card.merged_into}`
          : card.place === "shown" ? "Открыть карточку в ленте" : "Открыть карточку в «Отклонённых»"}
        <Icon name="out" size={14} />
      </a>
    </section>
  );
}

function MarkView({ mark, quote }: { mark: CardMark; quote: string | null }) {
  const parts: Array<[string, string | null]> = [["Обоснование", mark.reason],
    ["Что исправить", mark.comment?.replace(/^Что исправить \/ проверить: /, "") ?? null],
    ["Свой заголовок", mark.corrected_title], ["Своя суть", mark.corrected_thesis]];
  return (
    <section className="cdMark">
      <h3><Icon name="user" size={20} />Отметка эксперта, {dayMonth(mark.at)}</h3>
      <p className="cdVerdict">{mark.verdict_label ?? "Правка без оценки"}</p>
      {mark.author ? <p className="cdMeta">{mark.author}</p> : null}
      {parts.filter(([, text]) => text).map(([title, text]) => <div key={title}><h4>{title}</h4><p><Quoted text={text!} quote={quote} /></p></div>)}
    </section>
  );
}

// Слова, на которых стоит правило, выделены в полном тексте отметки.
function Quoted({ text, quote }: { text: string; quote: string | null }) {
  if (!quote) return <>{text}</>;
  const pattern = quote.trim().split(/\s+/).map((word) => word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/[её]/gi, "[её]")).join("\\s+");
  const found = text.match(new RegExp(pattern, "i"));
  if (!found || found.index === undefined) return <>{text}</>;
  return <>{text.slice(0, found.index)}<mark>{found[0]}</mark>{text.slice(found.index + found[0].length)}</>;
}
