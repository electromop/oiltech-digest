// Ключевое за период: плитки (пришло, отобрано, в дайджесте, кто работал, затраты), кто и сколько сделал, какие
// оценки ставили, куда ушли деньги.
import type { PeriodStats, StatsActionKind, StatsVerdictGroup } from "../../api/types";
import { delta, formatInt, formatRub, formatShare, plural, share } from "./analytics";
import { BarList, SegmentBar, StatTile } from "./charts";
import styles from "./Statistics.module.css";
import tables from "./tables.module.css";

// Короткие подписи колонок и рядов: в выгрузке полные (с сервера).
export const ACTION_LABELS: Record<StatsActionKind, string> = {
  feedback: "Обратная связь",
  digest: "«В дайджест»",
  decisions: "Решения",
  materials: "Материалы",
};
const ACTION_ORDER: StatsActionKind[] = ["feedback", "digest", "decisions", "materials"];
const GROUP_ORDER: StatsVerdictGroup[] = ["good", "neutral", "bad", "fix", "none", "other"];
const BASE = "с прошлым периодом";

function add(a: number[], b: number[]): number[] {
  return a.map((value, index) => value + (b[index] ?? 0));
}

export function KeyNumbers({ data }: { data: PeriodStats }) {
  const { signals, people, costs } = data;
  const total = signals.total;
  const before = signals.previous;
  const shown = total.technology + total.business;
  const inDigest = total.digest_technology + total.digest_business;
  const servers = costs.servers_rub > 0 ? ` · серверы ${formatRub(costs.servers_rub)}` : "";
  return (
    <section className={styles.kpiGrid} aria-label="Главное за период">
      <StatTile label="Пришло сигналов" value={formatInt(total.arrived)}
        sub={`лента ${formatInt(total.feed)} · поиск радара ${formatInt(total.radar)} · материалы коллег ${formatInt(total.material)}`}
        change={delta(total.arrived, before.arrived, null)} base={BASE} spark={signals.series.arrived} />
      <StatTile label="Отобрано в ленты" value={formatInt(shown)}
        sub={`${formatShare(share(shown, total.arrived))} пришедших · техрадар ${formatInt(total.technology)} · бизнес-лента ${formatInt(total.business)}`}
        change={delta(shown, before.technology + before.business, true)} base={BASE}
        spark={add(signals.series.technology, signals.series.business)} />
      <StatTile label="Из них в дайджесте" value={formatInt(inDigest)}
        sub={`${formatShare(share(inDigest, shown))} отобранных · техрадар ${formatInt(total.digest_technology)} · бизнес-лента ${formatInt(total.digest_business)}`}
        change={delta(inDigest, before.digest_technology + before.digest_business, true)} base={BASE}
        spark={add(signals.series.digest_technology, signals.series.digest_business)} />
      <StatTile label="Работали" value={`${formatInt(people.worked)} из ${formatInt(people.admitted)}`}
        sub={plural(people.totals.total, "действие", "действия", "действий")}
        change={delta(people.totals.total, people.previous_total, true)} base={`${BASE} (действия)`}
        spark={people.series.people} />
      <StatTile label="Затраты" value={formatRub(costs.total_rub)}
        sub={`ИИ ${formatRub(costs.ai_rub)} · LinkedIn ${formatRub(costs.apify_rub)}${servers}`}
        change={delta(costs.total_rub, costs.previous_total_rub, false)} base={BASE}
        spark={add(costs.series.ai_rub, costs.series.apify_rub)} />
    </section>
  );
}

export function PeopleCard({ data }: { data: PeriodStats }) {
  const { people } = data;
  const workers = people.rows.filter((row) => row.total > 0);
  const idle = people.rows.filter((row) => row.total === 0);
  const total = people.totals.total;
  return (
    <section className={styles.card} aria-labelledby="stats-people">
      <div className={styles.cardHead}>
        <h2 id="stats-people" className={styles.cardTitle}>Кто и сколько сделал</h2>
        <span className={styles.cardMeta}>
          {formatInt(people.worked)} из {formatInt(people.admitted)} · {plural(total, "действие", "действия", "действий")}
        </span>
      </div>
      {workers.length === 0 ? (
        <p className={styles.chartEmpty}>За период никто ничего не сделал.</p>
      ) : (
        <div className={tables.tableWrap}>
          <table className={`${tables.table} ${tables.stackWide}`}>
            <thead>
              <tr>
                <th scope="col">Участник</th>
                {ACTION_ORDER.map((kind) => <th key={kind} scope="col">{ACTION_LABELS[kind]}</th>)}
                <th scope="col">Всего</th>
                <th scope="col" className={tables.shareCell}>Доля</th>
              </tr>
            </thead>
            <tbody>
              {workers.map((row) => (
                <tr key={row.user_id}>
                  <td className={tables.name}>
                    {row.person}
                    {row.society && <span className={tables.nameSub}>{row.society}</span>}
                  </td>
                  {ACTION_ORDER.map((kind) => (
                    <td key={kind} data-label={ACTION_LABELS[kind]}>{formatInt(row[kind])}</td>
                  ))}
                  <td data-label="Всего" className={tables.strongCell}>{formatInt(row.total)}</td>
                  <td data-label="Доля" className={tables.shareCell}><ShareBar value={share(row.total, total)} /></td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr>
                <td>Всего</td>
                {ACTION_ORDER.map((kind) => (
                  <td key={kind} data-label={ACTION_LABELS[kind]}>{formatInt(people.totals[kind])}</td>
                ))}
                <td data-label="Всего">{formatInt(total)}</td>
                <td data-label="Доля" className={tables.shareCell}>100%</td>
              </tr>
            </tfoot>
          </table>
        </div>
      )}
      {idle.length > 0 && (
        <details className={tables.moreRows}>
          <summary>{`${plural(idle.length, "человек", "человека", "человек")} без действий`}</summary>
          {idle.map((row) => row.person).join(", ")}
        </details>
      )}
    </section>
  );
}

function ShareBar({ value }: { value: number | null }) {
  return (
    <span className={tables.shareBar}>
      <span className={tables.shareTrack} aria-hidden="true">
        <span className={tables.shareFill} style={{ width: `${Math.round((value ?? 0) * 100)}%` }} />
      </span>
      {formatShare(value)}
    </span>
  );
}

export function VerdictsCard({ data }: { data: PeriodStats }) {
  const marks = data.verdicts.reduce((acc, row) => acc + row.count, 0);
  const max = Math.max(...data.verdicts.map((row) => row.count), 1);
  const groups = GROUP_ORDER
    .map((group) => ({ group, rows: data.verdicts.filter((row) => row.group === group) }))
    .filter(({ group, rows }) => rows.length > 0 && (group !== "other" || rows.some((row) => row.count > 0)));
  return (
    <section className={styles.card} aria-labelledby="stats-verdicts">
      <div className={styles.cardHead}>
        <h2 id="stats-verdicts" className={styles.cardTitle}>Какие оценки ставили</h2>
        <span className={styles.cardMeta}>{plural(marks, "отметка", "отметки", "отметок")}</span>
      </div>
      {groups.map(({ group, rows }) => (
        <div key={group} className={styles.verdictGroup}>
          <div className={styles.groupHead}>
            <span>{data.labels.verdict_groups[group]}</span>
            <span>{formatInt(rows.reduce((acc, row) => acc + row.count, 0))}</span>
          </div>
          {rows.length > 1 && (
            <BarList color="var(--viz-s1)" format={formatInt} max={max}
              rows={rows.map((row) => ({ key: row.verdict, label: row.label, value: row.count }))} />
          )}
        </div>
      ))}
    </section>
  );
}

export function CostsCard({ data }: { data: PeriodStats }) {
  const { costs } = data;
  const rows = [
    ...costs.areas.map((row) => ({ key: row.area, label: row.label, calls: row.calls, rub: row.cost_rub })),
    ...(costs.apify_rub > 0 || costs.apify_runs > 0
      ? [{ key: "apify", label: "Сбор LinkedIn", calls: costs.apify_runs, rub: costs.apify_rub }] : []),
    ...(costs.servers_rub > 0 ? [{ key: "servers", label: "Серверы платформы", calls: null, rub: costs.servers_rub }] : []),
  ];
  const rate = costs.rate;
  const rateDate = rate.date ? rate.date.slice(0, 10).split("-").reverse().join(".") : "";
  return (
    <section className={styles.card} aria-labelledby="stats-costs">
      <div className={styles.cardHead}>
        <h2 id="stats-costs" className={styles.cardTitle}>Затраты</h2>
        <span className={styles.cardMeta}>{formatRub(costs.total_rub)}</span>
      </div>
      <SegmentBar label="Затраты" format={formatRub} parts={[
        { label: "ИИ", value: costs.ai_rub, color: "var(--viz-s1)" },
        { label: "Сбор LinkedIn", value: costs.apify_rub, color: "var(--viz-s2)" },
        { label: "Серверы", value: costs.servers_rub, color: "var(--viz-s3)" },
      ]} />
      {rows.length === 0 ? (
        <p className={styles.chartEmpty}>За период расходов нет.</p>
      ) : (
        <div className={tables.tableWrap}>
          <table className={`${tables.table} ${tables.stackTable}`}>
            <thead>
              <tr><th scope="col">Статья</th><th scope="col">Вызовов</th><th scope="col">₽</th><th scope="col" className={tables.shareCell}>Доля</th></tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.key}>
                  <td className={tables.name}>{row.label}</td>
                  <td data-label="Вызовов">{row.calls == null ? "" : formatInt(row.calls)}</td>
                  <td data-label="₽" className={tables.strongCell}>{formatRub(row.rub)}</td>
                  <td data-label="Доля" className={tables.shareCell}><ShareBar value={share(row.rub, costs.total_rub)} /></td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr><td>Итого</td><td /><td data-label="₽">{formatRub(costs.total_rub)}</td><td /></tr>
            </tfoot>
          </table>
        </div>
      )}
      <p className={styles.muted}>
        {rate.source === "ЦБ РФ" ? `Курс ЦБ ${rate.usd_rub.toFixed(2).replace(".", ",")} ₽ за $ на ${rateDate}` : `ЦБ не ответил, расчёт по запасному курсу ${rate.usd_rub} ₽ за $`}
        {` · бюджет ИИ на период ${formatRub(costs.budget_rub)}`}
      </p>
    </section>
  );
}
