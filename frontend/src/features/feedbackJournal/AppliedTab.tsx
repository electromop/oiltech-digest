import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { getApplied, redoChange, undoChange, type Applied, type AppliedRow, type CardChange } from "../../api/feedbackJournal";
import { ErrorState, LoadingState, failureOf } from "../shared/ScreenState";
import { CardNumber } from "./cards";
import type { Tone } from "./Chip";
import { Icon, type IconName } from "./icons";
import { Overview, Shares } from "./Overview";
import { Marked, wordDiff } from "./textSearch";
import { Stale } from "./Stale";
import { SearchField, ShowcaseSwitch } from "./Toolbar";
import { useRevealed } from "./useRevealed";
import { count, dayMonth, plural } from "./wording";

// «Уже применено»: что отметки поменяли в карточках за неделю. Порядок по пользе: что не легло, что ждёт агента, тексты
// «было и стало» с выделенными словами, поля, и плотным списком убранное, его больше всего. Поиск идёт по всем неделям.

type Kind = "refused" | "pending" | CardChange["group"];
type Item = { key: string; kind: Kind; row: AppliedRow; change: CardChange | null; label: string; left?: string; why: string | null };
const KINDS: Array<{ key: Kind; title: string; note: string; icon: IconName; tone: Tone; first: number }> = [
  { key: "refused", title: "Не применилось", note: "на карточке осталось прежнее", icon: "alert", tone: "warn", first: 6 },
  { key: "pending", title: "Ждёт агента", note: "изменится, когда агент ответит", icon: "clock", tone: "info", first: 6 },
  { key: "text", title: "Заголовки и суть", note: "новые слова выделены", icon: "pen", tone: "info", first: 4 },
  { key: "field", title: "Поля карточки", note: "из слов и полей отметки", icon: "card", tone: "ok", first: 8 },
  { key: "removed", title: "Убрано из лент", note: "шум, не наша тема и повторы", icon: "cross", tone: "muted", first: 12 },
];
const UNDO: Record<CardChange["group"], string> = { text: "Вернуть прежний", field: "Вернуть прежнее", removed: "Вернуть в ленту" };

const MONTHS = ["Январь", "Февраль", "Март", "Апрель", "Май", "Июнь", "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь"];
// Дата словами: «30 ноября», «Ноябрь 2026»; прочее значение как есть.
function human(value: string | null): string {
  if (value === null || value === "нет" || value === "не названа" || value === "не определено") return "не было";
  if (/^\d{4}-\d{2}-\d{2}$/.test(value)) return dayMonth(`${value}T09:00:00Z`);
  const month = value.match(/^(\d{4})-(\d{2})$/);
  return month ? `${MONTHS[Number(month[2]) - 1]} ${month[1]}` : value;
}

// Что не применилось, словами: коротко для подписи и что осталось на карточке.
const REFUSED: Record<string, [string, string]> = {
  title: ["Заголовок", "Заголовок остался прежним."], summary: ["Суть", "Суть осталась прежней."],
  fit: ["Текст", "Текст остался прежним."], scores: ["Баллы", "Баллы остались прежними."],
  agent: ["Рекомендации", "Поля карточки остались прежними."], removed: ["Уборка из ленты", "Карточка осталась в ленте."],
  signal_category: ["Лента", "Карточка осталась в своей ленте."], duplicate_of: ["Повтор", "Карточки не склеились."],
};
const refusedText = (field: string, label: string, reason: string) => (
  field === "removed" && /уже в «Убрано людьми»/.test(reason) ? [REFUSED.removed[0], "Карточку убрали раньше."]
    : REFUSED[field] ?? [label, `Поле «${label}» осталось прежним.`]);
const PENDING: Record<string, string> = { fit: "Текст", scores: "Баллы", agent: "Рекомендации" };

const PREFIX = /^Что исправить \/ проверить: /;
const itemsOf = (row: AppliedRow): Item[] => [
  ...row.refused.map((one, index): Item => {
    const [label, left] = refusedText(one.field, one.label, one.reason);
    return { key: `${row.id}:r${index}`, kind: "refused", row, change: null, label, left, why: one.reason };
  }),
  ...row.pending.map((one, index): Item => (
    { key: `${row.id}:p${index}`, kind: "pending", row, change: null, label: PENDING[one.part] ?? one.label, why: null })),
  ...row.changes.map((change): Item => ({ key: `${row.id}:${change.change}`, kind: change.group, row, change, label: change.label,
    why: change.quote || row.reason || row.comment?.replace(PREFIX, "") || null })),
];

// «21-27 декабря», «30 ноября - 6 декабря»
function weekName(start: string): string {
  const from = dayMonth(`${start}T09:00:00Z`);
  const last = new Date(`${start}T09:00:00Z`);
  last.setUTCDate(last.getUTCDate() + 6);
  const to = dayMonth(last.toISOString());
  const [day, month] = from.split("\u00a0");
  return to.endsWith(month) ? `${day}-${to}` : `${from} - ${to}`;
}

export function AppliedTab({ onChanged, onError, showToast }: {
  // Изменение отменили или применили снова: числа на разделах перечитать.
  onChanged: () => Promise<void>;
  onError: (error: unknown) => void;
  showToast: (text: string) => void;
}) {
  // Ответ вместе со словами, по которым его искали: пока новый в пути, экран не спутает найденное с неделей.
  const [data, setData] = useState<(Applied & { query: string }) | null>(null);
  const [failed, setFailed] = useState<{ offline: boolean } | null>(null);
  const [week, setWeek] = useState("");
  const [typed, setTyped] = useState("");
  const [asked, setAsked] = useState("");
  const [kind, setKind] = useState<Kind | null>(null);
  const [showcase, setShowcase] = useState("");
  const [busy, setBusy] = useState(false);
  const request = useRef(0);

  useEffect(() => {
    const timer = window.setTimeout(() => setAsked(typed.trim()), typed.trim() ? 250 : 0);
    return () => window.clearTimeout(timer);
  }, [typed]);

  const load = useCallback(async () => {
    const number = ++request.current;
    try {
      const found = await getApplied({ week: asked ? undefined : week || undefined, q: asked || undefined });
      if (number !== request.current) return;
      setData({ ...found, query: asked });
      setFailed(null);
    } catch (error) {
      if (number !== request.current) return;
      setFailed({ offline: failureOf(error) === "offline" });
      onError(error);
    }
  }, [week, asked, onError]);
  useEffect(() => { void load(); }, [load]);
  // Ушли с раздела: поздний ответ никому не нужен.
  useEffect(() => () => { request.current += 1; }, []);

  const items = useMemo(() => (data?.rows ?? []).filter((row) => !showcase || row.showcase === showcase).flatMap(itemsOf), [data, showcase]);
  const of = (key: Kind) => items.filter((one) => one.kind === key);

  async function press(item: Item) {
    if (busy || !item.change) return;
    const { row, change } = item;
    setBusy(true);
    try {
      if (change.undone) {
        await redoChange(row.id, change.change);
        showToast("Изменение снова на карточке");
      } else {
        const done = await undoChange(row.id, change.change);
        showToast(done.consequence ?? "Карточка в прежнем состоянии");
      }
    } catch (error) {
      onError(error);
    }
    await Promise.all([load(), onChanged()]);
    setBusy(false);
  }

  if (!data) {
    return failed ? <ErrorState what="изменения" offline={failed.offline} onRetry={() => void load()} />
      : <LoadingState label="Загружаем изменения" onRetry={() => void load()} />;
  }
  if (!data.weeks.length) return <p className="fdNone">Отметки ещё ничего не меняли в карточках. Изменения появятся здесь сразу после отметки.</p>;
  const { query } = data;
  const undone = items.filter((one) => one.change?.undone).length;
  const present = KINDS.filter((one) => one.key !== "pending" || of("pending").length);
  return (
    <div className="fdStack">
      {failed ? <Stale what="изменения" onRetry={() => void load()} /> : null}
      <Overview number={items.length} label={plural(items.length, "изменение по отметкам", "изменения по отметкам", "изменений по отметкам")}
        lead={query ? `Нашлось по словам «${query}»` : `Неделя ${weekName(data.week!)}`}
        note={query ? "Поиск идёт по всем неделям." : "Любое изменение можно отменить, карточка сразу станет прежней."}
        strip={<Shares title={undone ? `Вернули ${undone}` : "Из чего состоит неделя"}
          parts={present.map((one) => ({ key: one.key, tone: one.tone, count: of(one.key).length, dim: Boolean(kind && kind !== one.key) }))} />}
        tilesLabel="Вид изменения" value={kind} onPick={setKind} tiles={present.map((one) => ({ ...one, count: of(one.key).length }))} />
      <div className="fdFilters">
        <SearchField value={typed} onChange={setTyped} placeholder="Найти карточку по номеру или словам" label="Найти карточку" />
        <div className="fdFiltersEnd">
          <select className="fdWeek" aria-label="Неделя" value={query ? "" : data.week ?? ""} disabled={Boolean(query)}
            onChange={(event) => (event.target.value === week ? void load() : setWeek(event.target.value))}>
            {query ? <option value="">Все недели</option> : null}
            {data.weeks.map((one) => (
              <option key={one.start} value={one.start}>
                {weekName(one.start)}, {count(one.changes, "изменение", "изменения", "изменений")}
              </option>
            ))}
          </select>
          <ShowcaseSwitch value={showcase} onChange={setShowcase} short />
        </div>
      </div>
      {present.filter((one) => (!kind || kind === one.key) && of(one.key).length).map((one) => (
        <ChangeGroup key={one.key} group={one} items={of(one.key)} open={kind === one.key || Boolean(query)} query={query}
          onPress={(item) => void press(item)} />
      ))}
      {items.length ? null : (
        <p className="fdNone">
          {query ? `По словам «${query}» ничего нет. Попробуйте номер карточки.` : "В этой витрине за неделю ничего не менялось."}
        </p>
      )}
    </div>
  );
}

function ChangeGroup({ group, items, open, query, onPress }: {
  group: (typeof KINDS)[number];
  items: Item[];
  // Группу выбрали плашкой или нашли поиском: показывается целиком.
  open: boolean;
  query: string;
  onPress: (item: Item) => void;
}) {
  const [all, setAll] = useState(false);
  const { box, focusFrom } = useRevealed<HTMLDivElement>(".apCard .cdNumber");
  const shown = open || all ? items : items.slice(0, group.first);
  return (
    <section className={`apGroup apGroup-${group.key}`} aria-label={group.title}>
      <header>
        <h2>{group.title}</h2><span>{count(items.length, "изменение", "изменения", "изменений")}, {group.note}</span>
        {shown.length < items.length ? (
          <button type="button" className="fdLink" onClick={() => { setAll(true); focusFrom(group.first); }}>Показать все {items.length}</button>
        ) : null}
      </header>
      <div className="apCards" ref={box}>
        {shown.map((item) => <ChangeCard key={item.key} item={item} query={query} onPress={() => onPress(item)} />)}
      </div>
    </section>
  );
}

function ChangeCard({ item, query, onPress }: { item: Item; query: string; onPress: () => void }) {
  const { row, change, kind, label, left, why } = item;
  const undone = Boolean(change?.undone);
  const texts = kind === "text" ? change!.texts : [];
  return (
    <article className={undone ? "apCard apUndone" : "apCard"}>
      <p className="apMeta">
        <span>
          <CardNumber id={row.signal_id} mark={row.mark} quote={change?.quote} title="Отметка, по которой изменилась карточка" />
          , {dayMonth(row.at)}{row.participant ? ", правка участника" : ""}
        </span>
        {kind === "removed" ? change?.note ? <b>{change.note}</b> : null : <b>{label}</b>}
      </p>
      {texts.map((one) => <TextChange key={one.label} label={texts.length > 1 ? one.label : null} before={one.before} after={one.after ?? ""} />)}
      {kind === "field" ? (
        <p className="apSwap"><s>{human(change!.before)}</s><Icon name="arrow" size={18} /><b>{human(change!.after)}</b></p>
      ) : null}
      {kind === "text" ? null : <p className="apTitle"><Marked text={row.signal_title ?? `Карточка №${row.signal_id}`} query={query} /></p>}
      {kind === "refused" ? <p className="apWhy"><b>{left}</b> {why ? `${why[0].toUpperCase()}${why.slice(1)}` : null}</p>
        : why ? <p className="apWhy"><Marked text={why} query={query} /></p> : null}
      {change && (change.can_undo || change.can_redo) ? (
        <button type="button" className="fdLink" onClick={onPress}>
          <Icon name={undone ? "check" : "back"} size={16} />{undone ? "Применить снова" : UNDO[change.group]}
        </button>
      ) : undone ? <p className="apState">Вернули прежнее</p> : null}
    </article>
  );
}

function TextChange({ label, before, after }: { label: string | null; before: string | null; after: string }) {
  const { was, now } = wordDiff(before ?? "", after);
  const text = (words: Array<[string, boolean]>, Tag: "del" | "ins") => {
    const runs: Array<{ text: string; changed: boolean }> = [];
    for (const [word, changed] of words) {
      const last = runs[runs.length - 1];
      if (last && last.changed === changed) last.text += ` ${word}`;
      else runs.push({ text: word, changed });
    }
    return runs.map((run, index) => <span key={index}>{index ? " " : ""}{run.changed ? <Tag>{run.text}</Tag> : run.text}</span>);
  };
  return (
    <>
      {label ? <p className="apState">{label}</p> : null}
      {before ? <p className="apWas"><small>Было</small><span>{text(was, "del")}</span></p> : null}
      <p className="apNew"><small>Стало</small><span>{before ? text(now, "ins") : after}</span></p>
    </>
  );
}
