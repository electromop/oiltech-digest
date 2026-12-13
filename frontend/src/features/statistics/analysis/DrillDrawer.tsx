import { useEffect, useRef, useState } from "react";
import { ApiError } from "../../../api/client";
import { getDrillSignals } from "../../../api/statsAnalysis";
import type { DrillItem, DrillSort, StatsFilters } from "../../../api/statsAnalysis";
import { formatInt, plural } from "../analytics";
import { GROUP_LABELS, SHOWCASE_SHORT, STATUS_LABELS, STEP_LABELS, shortDate, showcaseLink } from "./drill";
import type { Drill } from "./drill";
import styles from "./drawer.module.css";

type Props = {
  drill: Drill;
  since: string;
  until: string;
  filters: StatsFilters;
  onClose: () => void;
  onUnauthorized: () => void;
};

// Боковая панель: сигналы за элементом графика (поиск, порядок, «Показать ещё»), карточка сигнала внутри панели и
// переход в витрину. Фильтры экрана она не меняет.
export function DrillDrawer({ drill, since, until, filters, onClose, onUnauthorized }: Props) {
  const [query, setQuery] = useState("");
  const [typed, setTyped] = useState("");
  const [sort, setSort] = useState<DrillSort>("new");
  const [items, setItems] = useState<DrillItem[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [open, setOpen] = useState<DrillItem | null>(null);
  const lastOpened = useRef<number | null>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  const returnFocus = useRef<Element | null>(null);
  const dialogRef = useRef<HTMLDialogElement>(null);
  const pressedOnBackdrop = useRef(false);
  // Номер последнего запроса: поздний ответ на прежний поиск или порядок список не перезаписывает.
  const lastRequest = useRef(0);
  const key = JSON.stringify(drill.element);

  useEffect(() => {
    returnFocus.current = document.activeElement;
    const dialog = dialogRef.current;
    const native = Boolean(dialog && typeof dialog.showModal === "function");
    if (dialog && native) dialog.showModal();
    else dialog?.setAttribute("open", "");
    closeRef.current?.focus();
    const root = document.documentElement;
    const overflow = root.style.overflow;
    root.style.overflow = "hidden";
    // Без нативного окна (в тестах jsdom) Escape ловит документ; в браузере его ловит само окно (cancel).
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    if (!native) document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      root.style.overflow = overflow;
      if (dialog?.open && native) dialog.close();
      if (returnFocus.current instanceof HTMLElement) returnFocus.current.focus();
    };
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => setQuery(typed.trim()), 250);
    return () => window.clearTimeout(timer);
  }, [typed]);

  useEffect(() => {
    setOpen(null);
    void load(0);
  }, [key, query, sort, since, until, filters.showcase, filters.country, filters.theme]);

  async function load(offset: number) {
    const request = ++lastRequest.current;
    setLoading(true);
    setFailed(false);
    try {
      const page = await getDrillSignals(since, until, filters, drill.element, { q: query, sort, offset });
      if (request !== lastRequest.current) return;
      setTotal(page.total);
      setItems((current) => (offset ? [...current, ...page.items] : page.items));
    } catch (error) {
      if (request !== lastRequest.current) return;
      if (error instanceof ApiError && error.status === 401) onUnauthorized();
      else setFailed(true);
    } finally {
      if (request === lastRequest.current) setLoading(false);
    }
  }

  return (
    <dialog ref={dialogRef} className={`${styles.drawer} statsDrawer`} aria-labelledby="stats-drill-title"
      onCancel={(event) => {
        if (event.target !== event.currentTarget) return;
        event.preventDefault();
        onClose();
      }}
      onPointerDown={(event) => {
        pressedOnBackdrop.current = event.target === event.currentTarget;
      }}
      onClick={(event) => {
        // Затемнение закрывает окно, если на нём и нажали, и отпустили (выделение текста за краем не закрывает).
        const onBackdrop = event.target === event.currentTarget && pressedOnBackdrop.current;
        pressedOnBackdrop.current = false;
        if (onBackdrop) onClose();
      }}>
      <div className={styles.drawerInner}>
        <header className={styles.drawerHead}>
          <div>
            <h2 id="stats-drill-title" className={styles.drawerTitle}>{drill.title}</h2>
            <p className={styles.drawerNote}>
              {loading && !items.length ? "Загружаем сигналы" : plural(total, "сигнал", "сигнала", "сигналов")}
              {drill.note ? ` · ${drill.note}` : ""}
            </p>
          </div>
          <button ref={closeRef} type="button" className={styles.drawerClose} onClick={onClose} aria-label="Закрыть список">×</button>
        </header>
        {open ? (
          <SignalCard item={open} onBack={() => {
            setOpen(null);
            window.setTimeout(() => document.querySelector<HTMLButtonElement>(`[data-id="${lastOpened.current}"]`)?.focus(), 0);
          }} />
        ) : (
          <div className={`${styles.drawerBody} statsDrawerView`}>
            <div className={styles.drawerTools}>
              <label className="field">
                <span>Поиск</span>
                <input type="search" value={typed} onChange={(event) => setTyped(event.target.value)}
                  placeholder="Номер или слова заголовка" maxLength={200} />
              </label>
              <label className="field">
                <span>Порядок</span>
                <select value={sort} onChange={(event) => setSort(event.target.value as DrillSort)}>
                  <option value="new">Сначала новые</option>
                  <option value="score">Сначала по баллу</option>
                </select>
              </label>
            </div>
            {failed && <p className={styles.drawerError} role="alert">Список не загрузился. <button type="button"
              className="ghostButton compactButton" onClick={() => void load(0)}>Повторить</button></p>}
            {!loading && !failed && !items.length && <p className={styles.drawerNote}>Сигналов не нашлось.</p>}
            <ol className={styles.drillList}>
              {items.map((item) => (
                <li key={item.id}>
                  <button type="button" className={styles.drillItem} data-id={item.id} onClick={() => { lastOpened.current = item.id; setOpen(item); }}>
                    <span className={styles.drillMeta}>
                      №{item.id} · {item.showcase ? SHOWCASE_SHORT[item.showcase] : STATUS_LABELS[item.status]} · {STEP_LABELS[item.step]} · {shortDate(item.first_seen)}
                    </span>
                    <span className={styles.drillTitle}>{item.title || "Без заголовка"}</span>
                    <span className={styles.drillTags}>
                      {item.countries.slice(0, 2).map((country) => <span key={country} className="miniPill">{country}</span>)}
                      <span className="miniPill">{item.theme}</span>
                      {item.digest && <span className="miniPill">в дайджесте</span>}
                      {item.rated && <span className="miniPill">оценено</span>}
                    </span>
                  </button>
                </li>
              ))}
            </ol>
            {items.length < total && (
              <button type="button" className="ghostButton" disabled={loading} onClick={() => void load(items.length)}>
                {loading ? "Загружаем" : `Показать ещё ${formatInt(Math.min(30, total - items.length))}`}
              </button>
            )}
          </div>
        )}
      </div>
    </dialog>
  );
}

function SignalCard({ item, onBack }: { item: DrillItem; onBack: () => void }) {
  const link = showcaseLink(item);
  const back = useRef<HTMLButtonElement>(null);
  useEffect(() => back.current?.focus(), []);
  return (
    <article className={`${styles.drawerBody} statsDrawerView`}>
      <div className={styles.cardActions}>
        <button ref={back} type="button" className="ghostButton compactButton" onClick={onBack}>← К списку</button>
        {link && <a className="primaryButton compactButton" href={link} target="_blank" rel="noopener noreferrer">Открыть в витрине</a>}
      </div>
      <p className={styles.drillMeta}>
        №{item.id} · {item.showcase ? SHOWCASE_SHORT[item.showcase] : STATUS_LABELS[item.status]} · {STEP_LABELS[item.step]}
        {item.score !== null ? ` · балл ${Math.floor(item.score)}` : ""} · поступил {shortDate(item.first_seen)}
      </p>
      <h3 className={styles.signalTitle}>{item.title || "Без заголовка"}</h3>
      <div className={styles.drillTags}>
        {item.countries.map((country) => <span key={country} className="miniPill">{country}</span>)}
        <span className="miniPill">{item.theme}</span>
        {item.event_type && item.event_type !== "нет события" && <span className="miniPill">{item.event_type}</span>}
        {item.digest && <span className="miniPill">в дайджесте</span>}
      </div>
      {item.summary && <p className={styles.signalText}>{item.summary}</p>}
      {item.why && <p className={styles.signalWhy}><b>Почему важно.</b> {item.why}</p>}
      <Section title="Публикации" count={item.publications.length}>
        {item.publications.map((pub, index) => (
          <li key={index}>
            {pub.url ? <a href={pub.url} target="_blank" rel="noopener noreferrer">{pub.title}</a> : pub.title}
            <span className={styles.drillMeta}>{[pub.publisher, shortDate(pub.date)].filter(Boolean).join(" · ")}</span>
          </li>
        ))}
      </Section>
      <Section title="Участники" count={item.participants.length}>
        {item.participants.map((person, index) => (
          <li key={index}>
            <b>{person.name}</b>{person.country ? <span className={styles.drillMeta}> {person.country}</span> : null}
            {person.quote && <q className={styles.quote}>{person.quote}</q>}
          </li>
        ))}
      </Section>
      <Section title="Оценки людей" count={item.marks.length}>
        {item.marks.map((mark, index) => (
          <li key={index}>
            <span className="miniPill">{GROUP_LABELS[mark.group]}: {mark.label}</span>
            <span className={styles.drillMeta}> {shortDate(mark.date)}</span>
            {mark.comment && <p className={styles.signalText}>{mark.comment}</p>}
          </li>
        ))}
      </Section>
    </article>
  );
}

function Section({ title, count, children }: { title: string; count: number; children: React.ReactNode }) {
  return (
    <details className={styles.cardSection} open={count > 0 && title === "Публикации"}>
      <summary>{title} <span className={styles.sectionCount}>{count}</span></summary>
      {count ? <ul className={styles.sectionList}>{children}</ul> : <p className={styles.drillMeta}>Нет.</p>}
    </details>
  );
}
