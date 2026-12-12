// Подробно за период: динамика по интервалам, путь статьи ленты, источники, темы отобранного, интерес, общества.
import type { PeriodStats, StatsUnit } from "../../api/types";
import { formatHours, formatInt, formatRub, formatShare, plural, share } from "./analytics";
import { BarList, ColumnChart, SegmentBar } from "./charts";
import type { Category } from "./charts";
import { bucketDays, bucketLabel, bucketTitle, dayLabel } from "./period";
import { ACTION_LABELS } from "./StatsKey";
import styles from "./Statistics.module.css";
import tables from "./tables.module.css";

const BY: Record<StatsUnit, string> = { hour: "по часам", day: "по дням", week: "по неделям", month: "по месяцам" };
const S1 = "var(--viz-s1)";
const S2 = "var(--viz-s2)";
const S3 = "var(--viz-s3)";

export function Trends({ data }: { data: PeriodStats }) {
  const unit = data.period.unit;
  const by = BY[unit];
  const categories: Category[] = data.buckets.map((key) => ({
    key, label: bucketLabel(key, unit), title: bucketTitle(key, unit),
  }));
  const { signals, people, costs, interest, labels } = data;
  const days = bucketDays(unit);
  const budget = days ? (costs.budget_rub / Math.max(data.period.days, 1)) * days : 0;
  const launch = interest.launch_date ? dayLabel(interest.launch_date) : null;
  return (
    <section className={styles.autoGrid} aria-label="Динамика за период">
      <div className={styles.card}>
        <ColumnChart title={`Пришло сигналов ${by}`} categories={categories} format={formatInt} integerAxis series={[
          { key: "feed", label: labels.origins.feed, color: S1, values: signals.series.feed },
          { key: "radar", label: labels.origins.radar, color: S2, values: signals.series.radar },
          { key: "material", label: labels.origins.material, color: S3, values: signals.series.material },
        ]} />
      </div>
      <div className={styles.card}>
        <ColumnChart title={`Отобрано в ленты ${by}`} categories={categories} format={formatInt} integerAxis series={[
          { key: "technology", label: labels.showcases.technology, color: S1, values: signals.series.technology },
          { key: "business", label: labels.showcases.business, color: S2, values: signals.series.business },
        ]} />
      </div>
      <div className={styles.card}>
        <ColumnChart title={`Действия людей ${by}`} categories={categories} format={formatInt} integerAxis
          empty="За период действий нет." series={[
            { key: "feedback", label: ACTION_LABELS.feedback, color: S1, values: people.series.feedback },
            { key: "digest", label: ACTION_LABELS.digest, color: S2, values: people.series.digest },
            { key: "materials", label: ACTION_LABELS.materials, color: S3, values: people.series.materials },
            { key: "decisions", label: ACTION_LABELS.decisions, color: "var(--viz-context)", values: people.series.decisions },
          ]} />
      </div>
      <div className={styles.card}>
        <ColumnChart title={`Сколько человек что-то сделали ${by}`} categories={categories} format={formatInt} integerAxis
          empty="За период никто не работал." series={[
            { key: "people", label: "Человек", color: S1, values: people.series.people },
          ]} />
      </div>
      <div className={styles.card}>
        <ColumnChart title={`Затраты ${by}, ₽`} categories={categories} format={formatRub} axisFormat={(value) => formatInt(value)}
          empty="За период расходов нет."
          reference={budget > 0 ? { value: budget, label: `бюджет ИИ ${formatRub(budget)}` } : undefined} series={[
            { key: "ai", label: "ИИ", color: S1, values: costs.series.ai_rub },
            { key: "apify", label: "Сбор LinkedIn", color: S2, values: costs.series.apify_rub },
            ...(costs.servers_rub > 0 ? [{ key: "servers", label: "Серверы", color: S3, values: costs.series.servers_rub }] : []),
          ]} />
      </div>
      <div className={styles.card}>
        <ColumnChart title={`Где открывали платформу ${by}`} categories={categories} format={formatInt} integerAxis
          empty={launch ? `Событий нет. Кабинет запущен ${launch}.` : "Событий нет: кабинет ещё не запущен."} series={[
            { key: "cabinet", label: labels.places.cabinet, color: S1, values: interest.series.cabinet },
            { key: "site", label: labels.places.site, color: S2, values: interest.series.site },
            { key: "bot", label: labels.places.bot, color: S3, values: interest.series.bot },
          ]} />
      </div>
    </section>
  );
}

export function FeedCard({ data }: { data: PeriodStats }) {
  const feed = data.feed;
  const pct = (value: number) => formatShare(share(value, feed.collected));
  const steps = [
    { key: "collected", label: "Собрано", value: feed.collected },
    { key: "relevant", label: "Прошло «Отбор»", value: feed.relevant },
    { key: "summarized", label: "Суть и перевод готовы", value: feed.summarized },
    { key: "strong", label: `Сильный сигнал, балл от ${feed.score_thresholds.strong}`, value: feed.strong },
    { key: "top", label: `Топ, балл от ${feed.score_thresholds.top}`, value: feed.top },
    { key: "digest", label: "Отобрано в дайджест", value: feed.digest_selected },
  ];
  return (
    <section className={styles.card} aria-labelledby="stats-feed">
      <div className={styles.cardHead}>
        <h2 id="stats-feed" className={styles.cardTitle}>Лента: путь статьи</h2>
        <span className={styles.cardMeta}>{plural(feed.collected, "статья", "статьи", "статей")}</span>
      </div>
      <BarList color={S1} format={formatInt} max={feed.collected}
        rows={steps.map((step) => ({ ...step, note: pct(step.value) }))} />
      <dl className={styles.facts}>
        <div><dt>С полным текстом</dt><dd>{pct(feed.full_text)}</dd></div>
        <div><dt>Англоязычных</dt><dd>{pct(feed.en)}</dd></div>
        <div><dt>Перепечаток скрыто</dt><dd>{formatInt(feed.reprints)}</dd></div>
        <div><dt>Скрыто как шум</dt><dd>{formatInt(feed.hidden)}</dd></div>
        <div><dt>Время до сигнала</dt><dd>{formatHours(feed.speed_p50_hours)}</dd></div>
        <div><dt>Выгрузок дайджеста</dt><dd>{formatInt(feed.digest_exports)}</dd></div>
      </dl>
    </section>
  );
}

export function SourcesCard({ data }: { data: PeriodStats }) {
  const feed = data.feed;
  return (
    <section className={styles.card} aria-labelledby="stats-sources">
      <div className={styles.cardHead}>
        <h2 id="stats-sources" className={styles.cardTitle}>Источники</h2>
        <span className={styles.cardMeta}>
          дали материалы {formatInt(feed.sources_active)} из {formatInt(feed.sources_enabled)} · цель от {formatInt(feed.targets.sources)}
        </span>
      </div>
      {data.sources.length === 0 ? (
        <p className={styles.chartEmpty}>За период ничего не прошло «Отбор».</p>
      ) : (
        <div className={tables.tableWrap}>
          <table className={`${tables.table} ${tables.stackTable}`}>
            <thead>
              <tr><th scope="col">Источник</th><th scope="col">Собрано</th><th scope="col">Прошло «Отбор»</th><th scope="col">Сильных</th></tr>
            </thead>
            <tbody>
              {data.sources.map((row) => (
                <tr key={row.source_id}>
                  <td className={tables.name}>{row.source}</td>
                  <td data-label="Собрано">{formatInt(row.collected)}</td>
                  <td data-label="Прошло «Отбор»">{formatInt(row.relevant)}</td>
                  <td data-label="Сильных" className={tables.strongCell}>{formatInt(row.strong)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

export function ThemesCard({ data }: { data: PeriodStats }) {
  const { themes } = data;
  const total = themes.reduce((acc, row) => acc + row.technology + row.business, 0);
  return (
    <section className={styles.card} aria-labelledby="stats-themes">
      <div className={styles.cardHead}>
        <h2 id="stats-themes" className={styles.cardTitle}>Темы отобранного</h2>
        <span className={styles.cardMeta}>{plural(total, "сигнал", "сигнала", "сигналов")}</span>
      </div>
      {themes.length === 0 ? (
        <p className={styles.chartEmpty}>За период в ленты ничего не отобрано.</p>
      ) : (
        <BarList color={S1} format={formatInt} rows={themes.map((row) => ({
          key: row.theme, label: row.theme, value: row.technology + row.business,
          note: `техрадар ${formatInt(row.technology)} · бизнес-лента ${formatInt(row.business)}`,
        }))} />
      )}
    </section>
  );
}

export function InterestCard({ data }: { data: PeriodStats }) {
  const { interest, societies, labels } = data;
  return (
    <section className={styles.card} aria-labelledby="stats-interest">
      <div className={styles.cardHead}>
        <h2 id="stats-interest" className={styles.cardTitle}>Интерес и общества</h2>
        {interest.launch_date && <span className={styles.cardMeta}>кабинет с {dayLabel(interest.launch_date)}</span>}
      </div>
      <SegmentBar label="Где открывали платформу" format={formatInt} parts={[
        { label: labels.places.cabinet, value: interest.places.cabinet, color: S1 },
        { label: labels.places.site, value: interest.places.site, color: S2 },
        { label: labels.places.bot, value: interest.places.bot, color: S3 },
      ]} />
      {interest.kinds.length > 0 ? (
        <div className={tables.tableWrap}>
          <table className={`${tables.table} ${tables.stackTable}`}>
            <thead><tr><th scope="col">Что делали</th><th scope="col">Раз</th><th scope="col">Человек</th></tr></thead>
            <tbody>
              {interest.kinds.map((row) => (
                <tr key={row.kind}>
                  <td className={tables.name}>{row.label}</td>
                  <td data-label="Раз" className={tables.strongCell}>{formatInt(row.count)}</td>
                  <td data-label="Человек">{formatInt(row.people)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <p className={styles.chartEmpty}>Просмотров и действий в кабинете за период нет.</p>}
      <h3 className={styles.subTitle}>По обществам</h3>
      {societies.length > 0 ? (
        <div className={tables.tableWrap}>
          <table className={`${tables.table} ${tables.stackTable}`}>
            <thead><tr><th scope="col">Общество</th><th scope="col">Человек</th><th scope="col">Действий</th></tr></thead>
            <tbody>
              {societies.map((row) => (
                <tr key={row.society}>
                  <td className={tables.name}>{row.society}</td>
                  <td data-label="Человек">{formatInt(row.people)}</td>
                  <td data-label="Действий" className={tables.strongCell}>{formatInt(row.actions)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <p className={styles.chartEmpty}>За период действий нет.</p>}
    </section>
  );
}
