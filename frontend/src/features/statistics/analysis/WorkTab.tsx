import { useMemo } from "react";
import type { PeriodStats } from "../../../api/types";
import { formatRub, formatShare, share } from "../analytics";
import pageStyles from "../Statistics.module.css";
import { CostsCard, PeopleCard, VerdictsCard } from "../StatsKey";
import { Legend } from "./ChartCard";
import type { ChartOption } from "./chartsCore";
import { EChart } from "./EChart";
import { base, tipHtml, tooltip } from "./chartTheme";
import type { ChartTheme } from "./chartTheme";
import styles from "./analysis.module.css";

// Куда ушли деньги: шесть крупных статей ИИ, сбор LinkedIn и серверы, остальное одной долей «Прочее».
export function costParts(data: PeriodStats, theme: ChartTheme) {
  const { costs } = data;
  const areas = costs.areas.slice().sort((a, b) => b.cost_rub - a.cost_rub);
  const parts = areas.slice(0, 6).map((row) => ({ label: row.label, value: row.cost_rub }));
  const rest = areas.slice(6).reduce((sum, row) => sum + row.cost_rub, 0);
  if (costs.apify_rub > 0) parts.push({ label: "Сбор LinkedIn", value: costs.apify_rub });
  if (costs.servers_rub > 0) parts.push({ label: "Серверы", value: costs.servers_rub });
  if (rest > 0) parts.push({ label: "Прочее", value: rest });
  const palette = [theme.s1, theme.s2, theme.s3, theme.s4, theme.seq[1], theme.seq[3], theme.technology, theme.business];
  return parts.filter((part) => part.value > 0).map((part, index) => ({
    ...part, color: part.label === "Прочее" ? theme.context : palette[index % palette.length] }));
}

export function costsOption(parts: ReturnType<typeof costParts>, total: number, theme: ChartTheme): ChartOption {
  return {
    ...base(theme),
    tooltip: { ...tooltip(theme), formatter: (p: { name: string; value: number }) => tipHtml(p.name, [
      ["Затраты", formatRub(p.value)], ["Доля", formatShare(share(p.value, total))]]) },
    graphic: [{ type: "text", left: "center", top: "middle", silent: true,
      style: { text: formatRub(total), fill: theme.ink, font: `700 16px ${theme.font}`, textAlign: "center" } }],
    series: [{ type: "pie", radius: ["52%", "80%"], center: ["50%", "50%"], avoidLabelOverlap: true, label: { show: false },
      itemStyle: { borderColor: theme.surface, borderWidth: 2 },
      data: parts.map((part) => ({ name: part.label, value: part.value, itemStyle: { color: part.color } })) }],
  };
}

// Подпись на вкладках, которые считают весь период: фильтры витрины, страны и темы на них не действуют.
export function FiltersNote() {
  return <p className={pageStyles.muted}>Фильтры витрины, страны и темы этот раздел не меняют, здесь весь период.</p>;
}

export function WorkTab({ data, theme, filtered }: { data: PeriodStats; theme: ChartTheme; filtered: boolean }) {
  const parts = useMemo(() => costParts(data, theme), [data, theme]);
  const total = data.costs.total_rub;
  const option = useMemo(() => costsOption(parts, total, theme), [parts, total, theme]);
  return (
    <div className={styles.tabGrid}>
      {filtered && <div className={styles.wide}><FiltersNote /></div>}
      <div className={styles.wide}><PeopleCard data={data} /></div>
      <VerdictsCard data={data} />
      <CostsCard data={data} />
      <section className={`${pageStyles.card} ${styles.wide}`} aria-label="Куда ушли деньги">
        <div className={pageStyles.cardHead}>
          <h3 className={pageStyles.cardTitle}>Куда ушли деньги</h3>
          <span className={pageStyles.cardMeta}>статьи затрат за период</span>
        </div>
        {parts.length ? (
          <div className={styles.ringRow}>
            <div className={styles.ringChart}><EChart option={option} height={260} label="Кольцо затрат по статьям" /></div>
            <div className={styles.ringLegend}>
              <Legend items={parts.map((part) => ({ label: `${part.label} ${formatRub(part.value)}`, color: part.color }))} />
            </div>
          </div>
        ) : <p className={pageStyles.chartEmpty}>Затрат за период нет.</p>}
      </section>
    </div>
  );
}
