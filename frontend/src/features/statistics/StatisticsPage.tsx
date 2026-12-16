import { lazy, Suspense, useEffect, useRef, useState } from "react";
import type { KeyboardEvent } from "react";
import { ApiError } from "../../api/client";
import { getPeriodStats, periodExportUrl } from "../../api/stats";
import { getStatsAnalysis } from "../../api/statsAnalysis";
import type { StatsAnalysis, StatsFilters } from "../../api/statsAnalysis";
import type { PeriodStats } from "../../api/types";
import { ErrorState, LoadingState, failureOf } from "../shared/ScreenState";
import type { LoadFailure } from "../shared/ScreenState";
import { ConveyorLine } from "./analysis/ConveyorLine";
import { DrillDrawer } from "./analysis/DrillDrawer";
import type { Drill } from "./analysis/drill";
import { InteractionsTab } from "./analysis/InteractionsTab";
import { MoreTab } from "./analysis/MoreTab";
import { ErrorBoundary } from "../../app/ErrorBoundary";
import { SignalsTab } from "./analysis/SignalsTab";
import { StatsFiltersBar } from "./analysis/StatsFilters";
import { WorkTab } from "./analysis/WorkTab";
import { useChartTheme } from "./analysis/chartTheme";
import { moscowToday, presetRange, rangeLabel } from "./period";
import type { Range } from "./period";
import { KeyNumbers } from "./StatsKey";
import analysisStyles from "./analysis/analysis.module.css";
import styles from "./Statistics.module.css";

type Props = {
  onUnauthorized: () => void;
  showToast: (text: string, tone?: "default" | "error") => void;
};

// Карта мира со своими данными грузится, только когда открыли её вкладку.
const MapTab = lazy(() => import("./analysis/MapTab"));

type Tab = "signals" | "map" | "graph" | "work" | "more";
const TABS: { id: Tab; label: string }[] = [
  { id: "signals", label: "Сигналы" }, { id: "map", label: "Карта мира" }, { id: "graph", label: "Взаимодействия" },
  { id: "work", label: "Работа и затраты" }, { id: "more", label: "Подробно" },
];
const NO_FILTERS: StatsFilters = { showcase: null, country: null, theme: null };

// Загрузка одного блока экрана: прежние данные видны, пока идут новые; 401 уводит на вход, 422 показывает причину.
function useLoad<T>(load: () => Promise<T>, deps: unknown[], onUnauthorized: () => void,
  showToast: Props["showToast"]) {
  const [data, setData] = useState<T | null>(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState<LoadFailure>(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setFailed(null);
    load()
      .then((body) => { if (!cancelled) setData(body); })
      .catch((error) => {
        if (cancelled) return;
        if (error instanceof ApiError && error.status === 401) onUnauthorized();
        else if (error instanceof ApiError && error.status === 422) showToast(error.message, "error");
        else setFailed(failureOf(error));
      })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [...deps, attempt]);
  return { data, loading, failed, retry: () => setAttempt((value) => value + 1) };
}

// «Статистика» (только администратору). Сверху период и фильтры: только они задают выборку. Нажатие на графике
// открывает справа сигналы за элементом, фильтры от этого не меняются.
export function StatisticsPage({ onUnauthorized, showToast }: Props) {
  const today = moscowToday();
  const [range, setRange] = useState<Range>(() => presetRange("month", today));
  const [filters, setFilters] = useState<StatsFilters>(NO_FILTERS);
  const [tab, setTab] = useState<Tab>("signals");
  const [drill, setDrill] = useState<Drill | null>(null);
  const [exporting, setExporting] = useState(false);
  const theme = useChartTheme();
  const tabRefs = useRef<(HTMLButtonElement | null)[]>([]);
  const period = useLoad<PeriodStats>(() => getPeriodStats(range.since, range.until), [range.since, range.until],
    onUnauthorized, showToast);
  const analysis = useLoad<StatsAnalysis>(() => getStatsAnalysis(range.since, range.until, filters),
    [range.since, range.until, filters.showcase, filters.country, filters.theme], onUnauthorized, showToast);

  const shown = period.data && period.data.period.since === range.since && period.data.period.until === range.until
    ? period.data.period : null;
  // В шапке только период: строка сравнения стоит у плашек, иначе на узком экране шапка дорастала бы и сдвигала фильтры.
  const caption = capitalize(rangeLabel(range.since, range.until));
  const pdfCaption = shown ? `${caption} · для сравнения ${rangeLabel(shown.previous.since, shown.previous.until)}` : caption;
  // Первая загрузка: конвейер, плашки и вкладки появляются вместе, иначе вкладки съезжали бы вниз по мере ответов сервера.
  const settled = (block: { data: unknown; failed: LoadFailure; loading: boolean }) =>
    Boolean(block.data || block.failed || !block.loading);
  const firstLoad = !settled(analysis) || !settled(period);
  const filtered = Boolean(filters.showcase || filters.country || filters.theme);
  const filtersLabel = [
    filters.showcase === "technology" ? "Технологический радар" : filters.showcase === "business" ? "Бизнес-лента" : "Обе витрины",
    filters.country ? `страна события ${filters.country}` : "все страны",
    filters.theme ? `тема «${filters.theme}»` : "все темы",
  ].join(" · ");

  // PDF собирается в браузере: модуль выгрузки и библиотека PDF грузятся только по нажатию.
  const exportPdf = async () => {
    if (!analysis.data || !period.data) return;
    setExporting(true);
    try {
      const { exportStatisticsPdf } = await import("./analysis/pdfExport");
      await exportStatisticsPdf({ since: range.since, until: range.until, caption: pdfCaption, filters: filtersLabel,
        analysis: analysis.data, stats: period.data });
    } catch {
      showToast("PDF не собрался, попробуйте ещё раз", "error");
    } finally {
      setExporting(false);
    }
  };

  const onTabKey = (event: KeyboardEvent<HTMLButtonElement>, index: number) => {
    if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
    const next = (index + (event.key === "ArrowRight" ? 1 : TABS.length - 1)) % TABS.length;
    setTab(TABS[next].id);
    tabRefs.current[next]?.focus();
  };

  return (
    <section className="screenStack">
      <header className="screenHeader">
        <div>
          <h1>Статистика</h1>
          <p className={styles.caption}>{caption}</p>
        </div>
        <div className={styles.controls}>
          <a className="ghostButton" href={periodExportUrl(range.since, range.until)} download>
            <DownloadIcon />
            Выгрузить в Excel
          </a>
          <button type="button" className="ghostButton" disabled={!analysis.data || !period.data || exporting}
            aria-busy={exporting} onClick={() => void exportPdf()}>
            <DownloadIcon />
            {exporting ? "Собираем PDF" : "Выгрузить в PDF"}
          </button>
        </div>
      </header>

      <StatsFiltersBar range={range} today={today} onRangeChange={setRange} filters={filters}
        options={analysis.data?.options ?? null} onChange={setFilters} />

      {firstLoad ? <LoadingState label="Считаем статистику" onRetry={() => { analysis.retry(); period.retry(); }} /> : (<>
      {analysis.data && <ConveyorLine analysis={analysis.data} onDrill={setDrill} />}

      {!period.data && period.failed ? (
        <ErrorState what="статистику" offline={period.failed === "offline"} onRetry={period.retry} />
      ) : period.data ? (
        <div className={`${styles.body} ${period.loading ? styles.reloading : ""}`} aria-busy={period.loading}>
          {shown && <p className={styles.muted}>Сравниваем с прошлым отрезком, {rangeLabel(shown.previous.since, shown.previous.until)}.</p>}
          {filtered && <p className={styles.muted}>Плашки считают весь период без фильтров витрины, страны и темы.</p>}
          <KeyNumbers data={period.data} />
        </div>
      ) : null}

      <div className={analysisStyles.tabs} role="tablist" aria-label="Разделы статистики">
        {TABS.map((item, index) => (
          <button key={item.id} ref={(element) => { tabRefs.current[index] = element; }} type="button" role="tab"
            id={`stats-tab-${item.id}`} aria-controls={`stats-panel-${item.id}`} aria-selected={tab === item.id}
            tabIndex={tab === item.id ? 0 : -1} className={analysisStyles.tab} onClick={() => setTab(item.id)}
            onKeyDown={(event) => onTabKey(event, index)}>
            {item.label}
          </button>
        ))}
      </div>

      <div key={tab} id={`stats-panel-${tab}`} role="tabpanel" aria-labelledby={`stats-tab-${tab}`} className="statsPanel">
        {tab === "work" || tab === "more" ? (
          !period.data ? <LoadingState label="Считаем статистику" onRetry={period.retry} />
            : tab === "work" ? <WorkTab data={period.data} theme={theme} filtered={filtered} />
              : <MoreTab data={period.data} filtered={filtered} />
        ) : !analysis.data && analysis.failed ? (
          <ErrorState what="сигналы за период" offline={analysis.failed === "offline"} onRetry={analysis.retry} />
        ) : !analysis.data ? (
          <LoadingState label="Считаем сигналы за период" onRetry={analysis.retry} />
        ) : (
          <div className={analysis.loading ? styles.reloading : ""} aria-busy={analysis.loading}>
            {tab === "signals" && <SignalsTab data={analysis.data} theme={theme} onDrill={setDrill} />}
            {tab === "map" && (
              <ErrorBoundary title="Карта не загрузилась. Обновите страницу">
                <Suspense fallback={<LoadingState label="Загружаем карту мира" onRetry={() => window.location.reload()} />}>
                  <MapTab data={analysis.data} theme={theme} onDrill={setDrill} />
                </Suspense>
              </ErrorBoundary>
            )}
            {tab === "graph" && <InteractionsTab data={analysis.data} theme={theme} onDrill={setDrill} />}
          </div>
        )}
      </div>
      </>)}

      {drill && (
        <DrillDrawer drill={drill} since={range.since} until={range.until} filters={filters} onClose={() => setDrill(null)}
          onUnauthorized={onUnauthorized} />
      )}
    </section>
  );
}

function capitalize(text: string): string {
  return text ? text[0].toUpperCase() + text.slice(1) : text;
}

function DownloadIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth={1.6} aria-hidden="true">
      <path d="M8 2.5v8M4.5 7 8 10.5 11.5 7" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M3 13.5h10" strokeLinecap="round" />
    </svg>
  );
}
