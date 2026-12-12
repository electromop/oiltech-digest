import { useEffect, useState } from "react";
import { ApiError } from "../../api/client";
import { getPeriodStats, periodExportUrl } from "../../api/stats";
import type { PeriodStats } from "../../api/types";
import { ErrorState, LoadingState, failureOf } from "../shared/ScreenState";
import type { LoadFailure } from "../shared/ScreenState";
import { PeriodPicker } from "./PeriodPicker";
import { moscowToday, presetRange, rangeLabel } from "./period";
import type { Preset, Range } from "./period";
import { CostsCard, KeyNumbers, PeopleCard, VerdictsCard } from "./StatsKey";
import { FeedCard, InterestCard, SourcesCard, ThemesCard, Trends } from "./StatsMore";
import styles from "./Statistics.module.css";

type Props = {
  onUnauthorized: () => void;
  showToast: (text: string, tone?: "default" | "error") => void;
};

// «Статистика» (только администратору): сначала ключевое за период, потом подробно. Период выбирается одной строкой
// сверху и задаёт все блоки сразу; выгрузка в Excel берёт тот же период.
export function StatisticsPage({ onUnauthorized, showToast }: Props) {
  // «Сегодня» по Москве на каждый показ: экран, открытый через полночь, не застревает во вчерашних сутках.
  const today = moscowToday();
  const [preset, setPreset] = useState<Preset>("week");
  const [range, setRange] = useState<Range>(() => presetRange("week", today));
  const [data, setData] = useState<PeriodStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState<LoadFailure>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setFailed(null);
    getPeriodStats(range.since, range.until)
      .then((body) => {
        if (!cancelled) setData(body);
      })
      .catch((error) => {
        if (cancelled) return;
        if (error instanceof ApiError && error.status === 401) {
          onUnauthorized();
          return;
        }
        if (error instanceof ApiError && error.status === 422) {
          showToast(error.message, "error");
          return;
        }
        setFailed(failureOf(error));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [range.since, range.until, attempt]);

  const shown = data && data.period.since === range.since && data.period.until === range.until ? data.period : null;
  const caption = shown
    ? `${capitalize(rangeLabel(shown.since, shown.until))} · для сравнения ${rangeLabel(shown.previous.since, shown.previous.until)}`
    : capitalize(rangeLabel(range.since, range.until));

  return (
    <section className="screenStack">
      <header className="screenHeader">
        <div>
          <h1>Статистика</h1>
          <p className={styles.caption}>{caption}</p>
        </div>
        <div className={styles.controls}>
          <PeriodPicker preset={preset} range={range} today={today} onChange={(next, nextRange) => {
            setPreset(next);
            setRange(nextRange);
          }} />
          <a className="ghostButton" href={periodExportUrl(range.since, range.until)} download>
            <DownloadIcon />
            Выгрузить в Excel
          </a>
        </div>
      </header>

      {!data && failed ? (
        <ErrorState what="статистику" offline={failed === "offline"} onRetry={() => setAttempt((value) => value + 1)} />
      ) : !data ? (
        <LoadingState label="Считаем статистику" onRetry={() => setAttempt((value) => value + 1)} />
      ) : (
        <div className={`${styles.body} ${loading ? styles.reloading : ""}`} aria-busy={loading}>
          {failed && (
            <ErrorState what="статистику за новый период" offline={failed === "offline"}
              onRetry={() => setAttempt((value) => value + 1)} />
          )}
          <KeyNumbers data={data} />
          <PeopleCard data={data} />
          <div className={styles.grid2}>
            <VerdictsCard data={data} />
            <CostsCard data={data} />
          </div>
          <Trends data={data} />
          <div className={styles.grid2}>
            <FeedCard data={data} />
            <SourcesCard data={data} />
          </div>
          <div className={styles.grid2}>
            <ThemesCard data={data} />
            <InterestCard data={data} />
          </div>
        </div>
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
