import { useEffect, useMemo, useState } from "react";
import { ApiError } from "../../api/client";
import { getSignalDictionaries, getSignalSearchHealth } from "../../api/signals";
import type {
  SignalDictionaries, SignalFilters, SignalMonth, SignalSearchHealth, SignalShowcase, SignalSort, SignalTile,
} from "../../api/signals";
import type { Signal } from "../../api/types";
import { SignalCard } from "./SignalCard";
import { CARD_EVIDENCE_LIMIT } from "./SignalCardDetail";
import { EMPTY_CARD_FILTERS, anyCardFilter } from "./SignalCardFilters";
import type { CardFilterValues } from "./SignalCardFilters";
import { RADAR_TIME_ZONE, dayOfMonth, monthName } from "./signalCardFormat";
import { ShowcaseGroups } from "./ShowcaseGroups";
import { ShowcaseToolbar } from "./ShowcaseToolbar";
import { useNarrowScreen } from "./useNarrowScreen";
import { useShowcaseData } from "./useShowcaseData";
import { useSignalCardActions } from "./useSignalCardActions";
import { queueInterest } from "../../cabinet/interestQueue";
import { ErrorState, LoadingState } from "../../cabinet/ScreenState";
import { haptic, inTelegram, shareCard } from "../../telegram/webApp";

export { feedbackToast } from "./useSignalCardActions";

const DEFAULT_SORT: SignalSort = "score_desc";
// «Все месяцы»: поиск карточки по номеру и словам за всё время.
const ALL_MONTHS = "all";

type ToastWriter = (text: string, tone?: "default" | "error") => void;

type Props = {
  onUnauthorized: () => void;
  showToast: ToastWriter;
  isAdmin?: boolean;
  // Витрина: «technology», технологический радар, «business», бизнес-лента; устроены одинаково, служебное поиска
  // (плашка здоровья) только у радара.
  showcase?: SignalShowcase;
  // Раздел «Гипотеза для Компании» включён (сессия): выключенный блок гипотезы на карточке не рисуется.
  hypothesisEnabled?: boolean;
  // Телефонная раскладка кабинета: карточка открывается своим экраном при любой ширине окна.
  cabinet?: boolean;
  // Бот кабинета: ссылка «Отправить коллеге» вне Telegram.
  botUsername?: string | null;
  // Открыть сразу: карточку по номеру (ссылка в кабинет) или режим «Не оценено мной».
  openCard?: number | null;
  startUnrated?: boolean;
};

const SCREENS: Record<SignalShowcase, { heading: string; catalog: string; searchIn: string; loadError: string; summary: string }> = {
  technology: {
    heading: "Технологический радар",
    catalog: "Каталог технологических сигналов",
    searchIn: "радару",
    loadError: "Не удалось загрузить технологический радар",
    summary: "Сводка радара",
  },
  business: {
    heading: "Бизнес-лента",
    catalog: "Каталог бизнес-сигналов",
    searchIn: "ленте",
    loadError: "Не удалось загрузить бизнес-ленту",
    summary: "Сводка бизнес-ленты",
  },
};

// Плашки над списком и их фильтры, по выбранному месяцу; «Всего» снимает фильтр плашки.
const TILES: Array<{ tile: SignalTile | ""; label: string }> = [
  { tile: "", label: "Всего сигналов" },
  { tile: "new_7d", label: "Новые за 7 дней" },
  { tile: "in_digest", label: "В дайджесте" },
  { tile: "with_feedback", label: "С обратной связью" },
];

const TILE_EMPTY: Record<SignalTile, string> = {
  new_7d: "Новых за 7 дней сигналов здесь нет.",
  in_digest: "Отмеченных в дайджест сигналов здесь нет. Отметить можно кнопкой «В дайджест» на карточке.",
  with_feedback: "Сигналов с обратной связью здесь нет.",
};

// Поиск из адреса (?q=…): ссылка «Журнала обмена» открывает витрину на всех месяцах сразу на карточке по номеру.
function searchFromUrl(): string {
  return new URLSearchParams(window.location.search).get("q") ?? "";
}

function currentMonth(): string {
  const parts = new Intl.DateTimeFormat("en-CA", { year: "numeric", month: "2-digit", timeZone: RADAR_TIME_ZONE })
    .formatToParts(new Date());
  return `${parts.find((part) => part.type === "year")?.value}-${parts.find((part) => part.type === "month")?.value}`;
}

// Подпись месяца в списке: прошлый месяц с пометкой, до какого числа он открыт для «в дайджест».
function monthOption(item: SignalMonth): string {
  if (item.open_until) return `${monthName(item.month)} · «в дайджест» до ${dayOfMonth(item.open_until)}`;
  return item.open ? monthName(item.month) : `${monthName(item.month)} · архив`;
}

// Плашка только для админа: поиск не ответил в части тем последнего прогона; после прогона без сбоев её нет.
function searchHealthNotice(health: SignalSearchHealth | null): string {
  if (!health || !health.topics || !health.failed) return "";
  const date = health.run_at ? new Date(health.run_at) : null;
  const when = date && !Number.isNaN(date.getTime())
    ? `${date.toLocaleDateString("ru-RU", { day: "2-digit", month: "2-digit", timeZone: RADAR_TIME_ZONE })} в ${date.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit", timeZone: RADAR_TIME_ZONE })}`
    : "";
  const topicsWord = health.topics % 10 === 1 && health.topics % 100 !== 11 ? "темы" : "тем";
  const cause = (health.first_error || "").trim();
  const noSignals = health.signals === 0 ? " Новых сигналов нет." : "";
  return `Прогон${when ? ` ${when}` : ""}: поиск не ответил в ${health.failed} из ${health.topics} ${topicsWord}${cause ? ` (${cause})` : ""}.${noSignals}`;
}

// «Обновить» значком (кабинет): круговая стрелка 16 px, цвет текста кнопки.
const REFRESH_ICON = (
  <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth={1.6} aria-hidden="true">
    <path d="M13.5 8a5.5 5.5 0 1 1-1.61-3.89" strokeLinecap="round" />
    <path d="M13.5 2.5v3h-3" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);

export function SignalRadarPage({
  onUnauthorized, showToast, isAdmin = false, showcase = "technology", hypothesisEnabled = false, cabinet = false,
  botUsername = null, openCard = null, startUnrated = false,
}: Props) {
  const business = showcase === "business";
  const screenText = SCREENS[showcase];
  const narrowScreen = useNarrowScreen();
  const narrow = narrowScreen || cabinet;
  const initialSearch = openCard ? `#${openCard}` : searchFromUrl();
  const [search, setSearch] = useState(initialSearch);
  // Ссылка с поиском в адресе открывает «Все месяцы»: карточка найдётся, в каком бы месяце она ни была.
  const [month, setMonth] = useState(() => (initialSearch ? ALL_MONTHS : ""));
  // «Не оценено мной»: карточки без моей отметки ОС; после сохранения отметки открывается следующая.
  const [unrated, setUnrated] = useState(startUnrated);
  const [maturity, setMaturity] = useState("");
  const [theme, setTheme] = useState("");
  const [sort, setSort] = useState<SignalSort>(DEFAULT_SORT);
  const [tile, setTile] = useState<SignalTile | "">("");
  // «Отклонённые»: только админу, все разделы «кто убрал → причина» одним списком в обеих витринах.
  const [showHidden, setShowHidden] = useState(false);
  const [cardFilters, setCardFilters] = useState<CardFilterValues>(EMPTY_CARD_FILTERS);
  const [dictionaries, setDictionaries] = useState<SignalDictionaries | null>(null);
  const [searchHealth, setSearchHealth] = useState<SignalSearchHealth | null>(null);
  const [expanded, setExpanded] = useState<Set<number>>(new Set());
  const [expandedGroups, setExpandedGroups] = useState<Set<string>>(new Set());
  // Свёрнутые вручную: сильнее авто-раскрытия при поиске и фильтрах.
  const [collapsedGroups, setCollapsedGroups] = useState<Set<string>>(new Set());

  const filters: SignalFilters = useMemo(() => ({
    showcase: business ? "business" : undefined,
    month: month || undefined,
    q: search.trim() || undefined,
    theme: theme || undefined,
    maturity: maturity || undefined,
    section: isAdmin && showHidden ? "all" : undefined,
    eventType: cardFilters.eventType || undefined,
    region: cardFilters.region || undefined,
    technologyClass: cardFilters.technologyClass || undefined,
    technologyMaturity: cardFilters.technologyMaturity || undefined,
    country: cardFilters.country || undefined,
    company: cardFilters.company.trim() || undefined,
    since: cardFilters.arrivalFrom || undefined,
    until: cardFilters.arrivalTo || undefined,
    feedback: cardFilters.feedback || undefined,
    collectedVia: cardFilters.collectedVia.length ? cardFilters.collectedVia : undefined,
    tile: !showHidden && tile ? tile : undefined,
    unrated: !showHidden && unrated ? true : undefined,
  }), [business, month, search, theme, maturity, isAdmin, showHidden, cardFilters, tile, unrated]);

  function handleError(error: unknown, fallback: string) {
    if (error instanceof ApiError && error.status === 401) {
      onUnauthorized();
      return;
    }
    showToast((error instanceof Error && error.message) || fallback, "error");
  }

  const data = useShowcaseData({
    filters, sort, evidenceLimit: CARD_EVIDENCE_LIMIT, onError: handleError, loadError: screenText.loadError,
  });
  const actions = useSignalCardActions(data, showToast, handleError, { onFeedbackSaved: openNextUnrated });
  const summary = data.summary;

  // Карточки в порядке экрана: группы тем сводки, в каждой загруженные строки.
  function orderedCards(): Signal[] {
    return (data.summary?.themes ?? []).flatMap((item) => data.groups[item.theme]?.rows ?? []);
  }

  // Отметка сохранена в режиме «Не оценено мной»: карточка уходит из выборки, открывается следующая неоценённая;
  // хвост сообщения называет, сколько осталось (без движения это единственный знак, что открылась другая карточка).
  function openNextUnrated(signalId: number): string | undefined {
    if (!unrated) return undefined;
    const cards = orderedCards();
    const remaining = Math.max(0, (summary?.unrated ?? cards.length) - 1);
    const index = cards.findIndex((card) => card.id === signalId);
    const next = cards.slice(index + 1).find((card) => card.id !== signalId)
      ?? cards.slice(0, Math.max(0, index)).find((card) => card.id !== signalId);
    data.dropCard(signalId);
    if (!next) {
      setExpanded(new Set());
      return "В выборке всё оценено.";
    }
    queueInterest({ kind: "open_card", signal_id: next.id });
    setExpanded((current) => {
      if (narrow) return new Set([next.id]);
      const updated = new Set(current);
      updated.delete(signalId);
      updated.add(next.id);
      return updated;
    });
    if (!narrow) {
      window.requestAnimationFrame(() => document.querySelector(`.signalCard[data-signal-id="${next.id}"]`)
        ?.scrollIntoView({ block: "start" }));
    }
    return `Осталось не оценённых: ${remaining}.`;
  }

  // Карточка из ссылки в кабинет: открыть её экран, как только она загрузилась.
  useEffect(() => {
    if (!openCard) return;
    if (orderedCards().some((card) => card.id === openCard)) {
      setExpanded(new Set([openCard]));
      queueInterest({ kind: "open_card", signal_id: openCard });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [openCard, data.groups]);

  useEffect(() => {
    // Справочники не пришли: нет списков атрибутов; поиск по компании работает и без них.
    getSignalDictionaries().then(setDictionaries).catch(() => setDictionaries(null));
  }, []);

  useEffect(() => {
    // Здоровье поиска: только у радара и только администратору; не загрузилась: плашки просто нет.
    if (!isAdmin || business) return;
    getSignalSearchHealth().then((response) => setSearchHealth(response.search_health)).catch(() => setSearchHealth(null));
  }, [isAdmin, business]);

  const narrowedByCard = anyCardFilter(cardFilters);
  const narrowedBesidesTile = Boolean(search.trim() || theme || maturity) || narrowedByCard;
  const allThemes = summary?.themes ?? [];
  // Выбранная тема: только её группа; список «Тема» строится из сводки, а не из загруженного.
  const shownThemes = theme ? allThemes.filter((item) => item.theme === theme) : allThemes;
  const themeNames = useMemo(() => {
    const names = allThemes.map((item) => item.theme);
    return theme && !names.includes(theme) ? [...names, theme] : names;
  }, [allThemes, theme]);
  // Без фильтров группы свёрнуты; поиск, тема, фильтры панели, нажатая плашка и «Отклонённые» раскрывают их сами.
  const forcedOpen = Boolean(search.trim()) || narrowedByCard || Boolean(maturity) || Boolean(tile) || showHidden
    || unrated || shownThemes.length === 1;

  function isOpen(group: string) {
    return !collapsedGroups.has(group) && (expandedGroups.has(group) || forcedOpen || theme === group);
  }

  // Раскрытая группа без карточек (новая выборка или только что раскрыта) загружает свою первую страницу; пока идёт
  // новая сводка, ждёт её: иначе загрузила бы группу дважды.
  useEffect(() => {
    if (data.searching) return;
    for (const item of shownThemes) {
      const group = data.groups[item.theme];
      if (item.count && isOpen(item.theme) && (!group || (group.stale && !group.loading))) void data.loadGroup(item.theme);
    }
  });

  function toggleGroup(group: string, open: boolean) {
    const change = (current: Set<string>, add: boolean) => {
      const next = new Set(current);
      if (add) next.add(group);
      else next.delete(group);
      return next;
    };
    setExpandedGroups((current) => change(current, !open));
    setCollapsedGroups((current) => change(current, open));
  }

  function setAllGroups(open: boolean) {
    const names = shownThemes.map((item) => item.theme);
    setExpandedGroups(new Set(open ? names : []));
    setCollapsedGroups(new Set(open ? [] : names));
  }

  // Снять фильтры выборки (нажатая плашка тоже фильтр); порядок списка возвращает только «Сбросить».
  function clearFilters() {
    setSearch("");
    setTheme("");
    setMaturity("");
    setCardFilters(EMPTY_CARD_FILTERS);
    setTile("");
    setUnrated(false);
  }

  // «Отправить коллеге»: в Telegram окно выбора чата, в браузере окно «поделиться» Telegram.
  const canShare = inTelegram() || Boolean(botUsername);
  function share(signal: Signal) {
    if (shareCard(signal.id, signal.title_ru || signal.title, botUsername)) {
      queueInterest({ kind: "share_card", signal_id: signal.id });
    } else {
      showToast("Бот кабинета не настроен: отправить в Telegram пока нельзя", "error");
    }
  }

  function resetFilters() {
    clearFilters();
    setSort(DEFAULT_SORT);
  }

  // Клик по компании, «всё про компанию»: все сигналы витрины с её участием, а не пересечение с прежними фильтрами.
  function showCompany(name: string) {
    clearFilters();
    setCardFilters({ ...EMPTY_CARD_FILTERS, company: name });
  }

  function toggleExpanded(signalId: number) {
    if (!expanded.has(signalId)) queueInterest({ kind: "open_card", signal_id: signalId });
    setExpanded((current) => {
      // На узком экране карточка открывается своим экраном: раскрыта одна за раз.
      if (narrow) return current.has(signalId) ? new Set() : new Set([signalId]);
      const next = new Set(current);
      if (next.has(signalId)) next.delete(signalId);
      else next.add(signalId);
      return next;
    });
  }

  const months = summary?.months ?? [];
  const chosenMonth = month || summary?.month || currentMonth();
  const monthIndex = months.findIndex((item) => item.month === chosenMonth);
  const previousMonth = monthIndex >= 0 ? months[monthIndex + 1] : undefined;
  const searchNotice = isAdmin && !business ? searchHealthNotice(searchHealth) : "";
  // «N из M сигналов»: N в выборке по фильтрам, M во всём месяце; у «Отклонённых» их число.
  const countBadge = data.searching
    ? "Обновляем выборку…"
    : summary
      ? showHidden
        ? `Отклонённых: ${summary.matching}`
        : `${summary.matching} из ${summary.total} ${summary.total % 10 === 1 && summary.total % 100 !== 11 ? "сигнала" : "сигналов"}`
      : "";

  function emptyState() {
    const query = search.trim();
    if (unrated && !showHidden && !query && !narrowedBesidesTile && !tile) {
      return (
        <>
          <span>Всё в этой выборке вы уже оценили.</span>
          <button type="button" className="ghostButton compactButton" onClick={() => setUnrated(false)}>Показать все</button>
        </>
      );
    }
    if (tile && !showHidden && !narrowedBesidesTile) {
      return (
        <>
          <span>{TILE_EMPTY[tile]}</span>
          <button type="button" className="ghostButton compactButton" onClick={clearFilters}>Показать все сигналы</button>
        </>
      );
    }
    if (query) {
      return (
        <>
          <span>По запросу «{query}» сигналов нет{month !== ALL_MONTHS ? ` за ${monthName(chosenMonth).toLowerCase()}` : ""}.</span>
          <button type="button" className="ghostButton compactButton" onClick={resetFilters}>Сбросить фильтры</button>
          {month !== ALL_MONTHS ? (
            <button type="button" className="ghostButton compactButton" onClick={() => setMonth(ALL_MONTHS)}>Искать во всех месяцах</button>
          ) : null}
        </>
      );
    }
    if (narrowedBesidesTile || showHidden) {
      return (
        <>
          <span>
            {cardFilters.company.trim()
              ? "Сигналов по выбранным фильтрам нет. Компания ищется по имени целиком: выберите её из подсказок поля «Компания»."
              : "Сигналов по выбранным фильтрам нет."}
          </span>
          {tile && !showHidden ? (
            <button type="button" className="ghostButton compactButton" onClick={clearFilters}>Показать все сигналы</button>
          ) : narrowedBesidesTile ? (
            <button type="button" className="ghostButton compactButton" onClick={resetFilters}>Сбросить фильтры</button>
          ) : null}
        </>
      );
    }
    if (month === ALL_MONTHS) return <span>Сигналов пока нет.</span>;
    return (
      <>
        <span>За {monthName(chosenMonth).toLowerCase()} карточек нет.</span>
        {previousMonth ? (
          <button type="button" className="ghostButton compactButton" onClick={() => setMonth(previousMonth.month)}>
            Показать {monthName(previousMonth.month).toLowerCase()}
          </button>
        ) : null}
      </>
    );
  }

  return (
    <section className="screenStack">
      <header className="screenHeader showcaseHeader">
        <h1>{screenText.heading}</h1>
        <label className="field showcaseMonth">
          <span>Месяц</span>
          <select value={month || chosenMonth} onChange={(event) => setMonth(event.target.value)}>
            {(months.length ? months : [{ month: chosenMonth, open: true, open_until: null }]).map((item) => (
              <option key={item.month} value={item.month}>{monthOption(item)}</option>
            ))}
            <option value={ALL_MONTHS}>Все месяцы</option>
          </select>
        </label>
      </header>

      {showHidden ? (
        <div className="archiveNotice" role="status">
          <span>
            Отклонённые одним списком: что убрали «Отбор» и поиск радара, сбои «Отбора» и скрытое прежними правилами
            радара. Причина у каждой карточки в «Подробнее»: «кто убрал → причина».
          </span>
        </div>
      ) : null}
      {searchNotice ? <div className="archiveNotice" role="status"><span>{searchNotice}</span></div> : null}

      {summary ? (
        <section className="statsGridReact signalTiles" aria-label={screenText.summary}>
          {TILES.map((item) => {
            const pressed = !showHidden && (item.tile === "" ? !tile : tile === item.tile);
            const value = item.tile === "" ? summary.total : summary[item.tile];
            const flash = item.tile === "in_digest" && actions.digestFlash;
            return (
              <button key={item.label} type="button" className="statCardReact statCardButton" aria-pressed={pressed}
                onClick={() => {
                  setShowHidden(false);
                  setTile(item.tile === "" || pressed ? "" : item.tile);
                }}>
                <span key={item.tile === "in_digest" ? value : undefined} className={flash ? "statValueReact statValueFlash" : "statValueReact"}>
                  {value}
                </span>
                <span className="metaText">{item.label}</span>
              </button>
            );
          })}
          {summary.unrated != null ? (
            <button type="button" className="statCardReact statCardButton signalUnratedTile" aria-pressed={unrated && !showHidden}
              onClick={() => {
                haptic.selection();
                setShowHidden(false);
                setUnrated((current) => !current);
              }}>
              <span className="statValueReact">{summary.unrated}</span>
              <span className="metaText">Не оценено мной</span>
            </button>
          ) : null}
          {isAdmin && summary.rejected != null ? (
            <button type="button" className="statCardReact statCardButton" aria-pressed={showHidden}
              aria-label={`Отклонённые: ${summary.rejected}`}
              onClick={() => {
                setTile("");
                setShowHidden((current) => !current);
              }}>
              <span className="statValueReact">{summary.rejected}</span>
              <span className="metaText">Отклонённые</span>
            </button>
          ) : null}
        </section>
      ) : null}

      <section className="panel">
        <div className="panelHeader">
          <h2>{showHidden ? "Отклонённые" : screenText.catalog}</h2>
          <div className="settingsActions signalRadarPanelActions">
            {countBadge ? <span className="badge">{countBadge}</span> : null}
            {showHidden ? (
              <button type="button" className="primaryButton" onClick={() => setShowHidden(false)}>
                {business ? "К ленте" : "К радару"}
              </button>
            ) : null}
            {shownThemes.length ? (
              <>
                <button type="button" className="ghostButton" onClick={() => setAllGroups(true)}>Развернуть всё</button>
                <button type="button" className="ghostButton" onClick={() => setAllGroups(false)}>Свернуть всё</button>
              </>
            ) : null}
            {/* В кабинете «Обновить» значком: действия каталога встают в одну строку телефона. */}
            <button type="button" className={cabinet ? "ghostButton signalRadarRefresh signalRadarRefreshIcon" : "ghostButton signalRadarRefresh"}
              disabled={data.searching} onClick={data.reload} aria-label={cabinet ? "Обновить" : undefined}
              title={cabinet ? "Обновить" : undefined}>
              {cabinet ? REFRESH_ICON : "Обновить"}
            </button>
          </div>
        </div>

        <ShowcaseToolbar
          searchIn={screenText.searchIn}
          search={search}
          onSearch={setSearch}
          theme={theme}
          themes={themeNames}
          onTheme={setTheme}
          sort={sort}
          onSort={setSort}
          maturity={maturity}
          onMaturity={setMaturity}
          cardFilters={cardFilters}
          onCardFilters={(patch) => setCardFilters((current) => ({ ...current, ...patch }))}
          dictionaries={dictionaries}
          companyGroup={summary?.company_group}
          onReset={resetFilters}
          narrow={narrow}
        />

        {!data.loaded ? (
          <LoadingState label="Загружаем сигналы" onRetry={data.reload} />
        ) : shownThemes.length ? (
          <ShowcaseGroups
            themes={shownThemes}
            groups={data.groups}
            isOpen={isOpen}
            onToggle={toggleGroup}
            busy={data.searching}
            onMore={(group) => void data.loadGroup(group, { more: true })}
            renderCard={(signal) => (
              <SignalCard
                key={signal.id}
                signal={signal}
                business={business}
                isAdmin={isAdmin}
                hypothesisEnabled={hypothesisEnabled}
                narrow={narrow}
                expanded={expanded.has(signal.id)}
                onToggle={() => toggleExpanded(signal.id)}
                saving={Boolean(actions.saving[signal.id])}
                digestFlash={actions.digestFlash === signal.id}
                dictionaries={dictionaries}
                feedback={actions.feedbackFor(signal)}
                onDigest={(selected) => void actions.setDigest(signal, selected)}
                onCompany={showCompany}
                onSaveHypothesis={(text) => void actions.saveHypothesis(signal, text)}
                onRestore={() => void actions.restoreRemoved(signal)}
                returnOpen={actions.returnOpen.has(signal.id)}
                onToggleReturn={() => actions.toggleReturn(signal.id)}
                onReturn={(payload) => void actions.returnRejected(signal, payload)}
                actions={canShare ? (
                  <button type="button" className="ghostButton compactButton" onClick={() => share(signal)}>
                    Отправить коллеге
                  </button>
                ) : undefined}
              />
            )}
          />
        ) : data.failure ? (
          <ErrorState what="сигналы" offline={data.failure === "offline"} onRetry={data.reload} />
        ) : (
          <div className="emptyState">{emptyState()}</div>
        )}
      </section>
    </section>
  );
}

