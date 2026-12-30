import { useState, type ReactNode } from "react";
import type { IndustryEvent } from "../../api/industryEvents";
import { fullRange, leaf, untilStart } from "./dates";
import { EventSignals } from "./EventSignals";
import type { Hands } from "./hands";
import { Icon } from "./icons";
import { host } from "./links";
import { countSignals, isHome, NO_ORGANIZER, place, townOf } from "./model";

// Мероприятие строкой: дата, подписанные поля, запись или сигналы, сайт организатора. На телефоне та же строка анкетой.

export const eventId = (id: number) => `cv-${id}`;

// Подпись поля и значение: видно, что обозначает каждое слово.
function Field({ label, children }: { label: string; children: ReactNode }) {
  return <div className="cvField"><dt>{label}</dt><dd>{children}</dd></div>;
}

export function SignButton({ e, onSignup }: { e: IndustryEvent; onSignup: (e: IndustryEvent) => void }) {
  return (
    <button type="button" className={`${e.planned ? "primaryButton" : "ghostButton"} compactButton cvSign`} onClick={() => onSignup(e)}>
      {e.planned ? <><Icon name="check" size={16} />Собираюсь</> : "Записаться"}</button>
  );
}

function SignalsButton({ e, open, onToggle }: { e: IndustryEvent; open: boolean; onToggle: () => void }) {
  const found = e.signals || e.others;
  return (
    <button type="button" className="ghostButton compactButton cvSign" aria-expanded={open} disabled={!found || e.linking} onClick={onToggle}>
      {e.linking ? "Ищем публикации" : found ? countSignals(e.signals) : "Сигналов нет"}
      {found && !e.linking ? <Icon name="down" size={16} /> : null}</button>
  );
}

// Выпуск другого года той же серии: из прошедшего следующий, из предстоящего последний прошедший.
function otherEdition(e: IndustryEvent, all: IndustryEvent[]): IndustryEvent | undefined {
  const others = all.filter((one) => one.series === e.series && one.id !== e.id && one.past !== e.past);
  return e.past ? others[0] : others[others.length - 1];
}

export function EventRow({ e, hands }: { e: IndustryEvent; hands: Hands }) {
  const { all, today, canEdit, lit, onLit, onOpen, onEdit, onSignup, onUnmark } = hands;
  const [open, setOpen] = useState(false);
  const day = leaf(e);
  const other = otherEdition(e, all);
  return (
    <li id={eventId(e.id)} tabIndex={-1} className={["cvRow", isHome(e) ? "cvRowHome" : "", lit.includes(e.id) ? "cvRowLit" : ""].filter(Boolean).join(" ")}
      onMouseEnter={() => onLit([e.id])} onMouseLeave={() => onLit([])}>
      <p className="cvLeaf">
        {day.days ? <><b>{day.days}</b><span>{day.month}</span>{day.till ? <span>{day.till}</span> : null}</> : <><Icon name="clock" size={24} /><span>{day.month}</span></>}
      </p>
      <dl className="cvName">
        <Field label="Название"><h4>{e.name}</h4></Field>
        <Field label="Организатор">{e.organizer ?? <i>{NO_ORGANIZER}</i>}</Field>
        {e.note ? <Field label="Примечание">{e.note}</Field> : null}
      </dl>
      <dl className="cvWhere">
        <Field label={isHome(e) ? "Город" : "Город и страна"}>{(isHome(e) ? townOf(e) : e.city || e.country ? place(e) : "") || <i>не определён</i>}</Field>
        <Field label="Площадка">{e.venue ?? <i>не определена</i>}</Field>
      </dl>
      <dl className="cvWhat">
        <Field label="Тема">{e.theme}</Field>
        {other ? (
          <Field label={e.past ? "Следующее" : `В ${(other.starts_on ?? other.month ?? "").slice(0, 4)} году`}>
            <button type="button" className="cvJump" onClick={() => onOpen(other)}>{e.past ? fullRange(other) : countSignals(other.signals)}</button>
          </Field>
        ) : e.past ? null : <Field label="До начала">{untilStart(e, today).replace(/^через /, "") || <i>дата не объявлена</i>}</Field>}
      </dl>
      <div className="cvActs">
        {e.past ? <SignalsButton e={e} open={open} onToggle={() => setOpen(!open)} /> : <SignButton e={e} onSignup={onSignup} />}
        <a href={e.site} target="_blank" rel="noopener noreferrer">{host(e.site)}<Icon name="out" size={14} /></a>
        {e.past && e.planned ? <button type="button" className="cvJump" onClick={() => onUnmark(e)}>Убрать из «Моих»</button> : null}
      </div>
      {canEdit ? (
        <button type="button" className="cvEdit" aria-label={`Изменить ${e.name}`} title="Изменить" onClick={() => onEdit(e)}><Icon name="pen" size={18} /></button>
      ) : null}
      {open ? <EventSignals e={e} hands={hands} /> : null}
    </li>
  );
}
