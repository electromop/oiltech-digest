import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import type { EventFields, IndustryEvent } from "../../api/industryEvents";
import { Dialog } from "../shared/Dialog";
import { HOME } from "./model";

// Форма администратора. Поля проверяет сервер, его отказ остаётся в форме вместе с тем, что уже введено.

type Dates = "exact" | "month" | "none";
const DATES: [Dates, string][] = [["exact", "Известны"], ["month", "Известен только месяц"], ["none", "Не объявлены"]];

type Props = {
  all: IndustryEvent[];
  themes: string[];
  countries: string[];
  today: string;
  // Текст отказа или null, когда сохранилось.
  onSave: (fields: EventFields, id: number | null) => Promise<string | null>;
  // Отказ пришёл, когда форму уже закрыли: сказать о нём больше негде.
  onLate: (text: string) => void;
  onRemove: (e: IndustryEvent) => void;
  onClose: () => void;
};

// form: какую запись правим, e пустая у новой; null: окно закрыто. Само окно на странице всегда, чтобы фокус вернулся на
// кнопку, с которой его открыли.
export function EventForm({ form, ...props }: Props & { form: { e: IndustryEvent | null } | null }) {
  return (
    <Dialog open={Boolean(form)} wide title={form?.e ? "Изменить мероприятие" : "Новое мероприятие"} onClose={props.onClose}>
      {form ? <Fields key={form.e?.id ?? 0} e={form.e} {...props} /> : null}
    </Dialog>
  );
}

function fieldsOf(e: IndustryEvent | null, themes: string[], today: string): EventFields {
  if (!e) {
    return { name: "", short: "", series: "", starts_on: null, ends_on: null, month: null, city: null, country: HOME, venue: null, organizer: null,
      theme: themes[0] ?? "", site: "", register: null, note: null, checked_on: today, variants: [] };
  }
  const { name, short, series, starts_on, ends_on, month, city, country, venue, organizer, theme, site, register, note, checked_on, variants = [] } = e;
  return { name, short, series, starts_on, ends_on, month, city, country, venue, organizer, theme, site, register, note, checked_on, variants };
}

function Fields({ e, all, themes, countries, today, onSave, onLate, onRemove, onClose }: Props & { e: IndustryEvent | null }) {
  const [draft, setDraft] = useState(() => fieldsOf(e, themes, today));
  const [dates, setDates] = useState<Dates>(!e || e.starts_on ? "exact" : e.month ? "month" : "none");
  const [spellings, setSpellings] = useState(() => draft.variants.join(", "));
  const [refusal, setRefusal] = useState("");
  const [busy, setBusy] = useState(false);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => { alive.current = false; };
  }, []);
  const set = (patch: Partial<EventFields>) => setDraft((now) => ({ ...now, ...patch }));

  type TextKey = "name" | "short" | "series" | "city" | "venue" | "organizer" | "site" | "register" | "note";
  const text = (key: TextKey, label: string, more: { hint?: string; list?: string; children?: ReactNode } = {}) => (
    <label className="field"><span>{label}</span>
      <input value={draft[key] ?? ""} list={more.list} placeholder={more.hint} onChange={(event) => set({ [key]: event.target.value })} />
      {more.children}</label>
  );
  const choice = (label: string, value: string, options: string[], onChange: (value: string) => void, empty?: string) => (
    <label className="field"><span>{label}</span>
      <select value={value} onChange={(event) => onChange(event.target.value)}>
        {empty ? <option value="">{empty}</option> : null}
        {options.map((name) => <option key={name}>{name}</option>)}
      </select></label>
  );
  const day = (key: "starts_on" | "ends_on" | "checked_on", label: string, max?: string) => (
    <label className="field"><span>{label}</span>
      <input type="date" value={draft[key] ?? ""} max={max} onChange={(event) => set({ [key]: event.target.value || null })} /></label>
  );

  async function submit(event: FormEvent) {
    event.preventDefault();
    // Недописанную дату браузер отдаёт пустой: без проверки мероприятие молча сохранилось бы «без даты».
    const missing = dates === "exact" && !(draft.starts_on && draft.ends_on) ? "Заполните первый и последний день, у однодневного они одинаковые"
      : dates === "month" && !draft.month ? "Выберите месяц" : "";
    setRefusal(missing);
    if (missing) return;
    setBusy(true);
    const blank = (value: string | null) => value?.trim() || null;
    const refused = await onSave({
      ...draft,
      starts_on: dates === "exact" ? draft.starts_on : null,
      ends_on: dates === "exact" ? draft.ends_on : null,
      month: dates === "month" ? draft.month : null,
      city: blank(draft.city), venue: blank(draft.venue), organizer: blank(draft.organizer), register: blank(draft.register), note: blank(draft.note),
      variants: spellings.split(",").map((one) => one.trim()).filter(Boolean),
    }, e?.id ?? null);
    // Пока сервер отвечал, форму могли закрыть и открыть другую: её этот ответ не касается.
    if (!alive.current) {
      if (refused) onLate(refused);
      return;
    }
    setBusy(false);
    if (refused === null) onClose();
    else setRefusal(refused);
  }

  return (
    <form className="cvForm" noValidate onSubmit={(event) => void submit(event)}>
      <div className="cvFormWide">{text("name", "Название", { hint: "ADIPEC 2028" })}</div>
      {text("short", "Короткое название, для карты и ленты", { hint: "ADIPEC" })}
      {text("series", "Серия, выпуски разных лет связаны", { hint: "ADIPEC", list: "cv-series",
        children: <datalist id="cv-series">{[...new Set(all.map((one) => one.series))].map((name) => <option key={name} value={name} />)}</datalist> })}
      <fieldset className="cvFormWide"><legend>Даты</legend>
        {DATES.map(([key, label]) => (
          <label key={key}><input type="radio" name="cv-dates" checked={dates === key} onChange={() => setDates(key)} />{label}</label>
        ))}
        {dates === "exact" ? <div className="cvFormDates">{day("starts_on", "Первый день")}{day("ends_on", "Последний день")}</div> : null}
        {dates === "month" ? (
          <div className="cvFormDates"><label className="field"><span>Месяц</span>
            <input type="month" placeholder="ГГГГ-ММ" value={draft.month ?? ""} onChange={(event) => set({ month: event.target.value || null })} /></label></div>
        ) : null}
      </fieldset>
      {text("city", "Город")}
      {choice("Страна", draft.country ?? "", countries, (value) => set({ country: value || null }), "не определена")}
      {text("venue", "Площадка")}
      {text("organizer", "Организатор")}
      {text("site", "Официальный сайт", { hint: "https://" })}
      {text("register", "Страница регистрации, если есть", { hint: "https://" })}
      {choice("Тема", draft.theme, themes, (value) => set({ theme: value }))}
      {day("checked_on", "Когда проверили сайт", today)}
      <label className="field cvFormWide"><span>Как пишут в публикациях, через запятую</span>
        <input value={spellings} placeholder="ADIPEC, Нефтяная выставка в Абу-Даби" onChange={(event) => setSpellings(event.target.value)} /></label>
      <div className="cvFormWide">{text("note", "Примечание, его видят все")}</div>
      {refusal ? <p className="cvFormBad cvFormWide" role="alert">{refusal}</p> : null}
      <div className="cvFormWide cvFormButtons">
        <button type="submit" className="primaryButton" disabled={busy}>{e ? "Сохранить" : "Добавить"}</button>
        <button type="button" className="ghostButton" onClick={onClose}>Отмена</button>
        {e ? <button type="button" className="ghostButton dangerButton cvFormRemove" disabled={busy} onClick={() => onRemove(e)}>Удалить мероприятие</button> : null}
      </div>
    </form>
  );
}
