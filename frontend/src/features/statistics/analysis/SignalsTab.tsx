import { useMemo } from "react";
import type { StatsAnalysis } from "../../../api/statsAnalysis";
import { ChartCard, Legend } from "./ChartCard";
import type { ChartTheme } from "./chartTheme";
import type { Drill } from "./drill";
import { METHOD_GROUPS, agreementChart, funnelChart, methodColors, sourcesChart, techChart, themesChart } from "./signalCharts";
import styles from "./analysis.module.css";

const BY = { hour: "по часам", day: "по дням", week: "по неделям", month: "по месяцам" } as const;

// «Сигналы»: воронка, источники, темы по интервалам, радар технологий, согласие людей с платформой.
export function SignalsTab({ data, theme, onDrill }: { data: StatsAnalysis; theme: ChartTheme; onDrill: (drill: Drill) => void }) {
  const specs = useMemo(() => ({
    funnel: funnelChart(data, theme), sources: sourcesChart(data, theme), themes: themesChart(data, theme),
    tech: techChart(data, theme), agreement: agreementChart(data, theme),
  }), [data, theme]);
  const colors = methodColors(theme);
  return (
    <div className={styles.tabGrid}>
      <ChartCard title="Воронка" meta="сколько дошло до каждого этапа" spec={specs.funnel} onDrill={onDrill} />
      <ChartCard title="Источники" meta="кто приносит много и что проходит «Отбор» · весь поток" spec={specs.sources}
        onDrill={onDrill} legend={<Legend items={(Object.keys(METHOD_GROUPS) as (keyof typeof METHOD_GROUPS)[]).map((key) => ({
          label: METHOD_GROUPS[key], color: colors[key] }))} />} />
      <ChartCard wide title={`Темы ${BY[data.unit]}`} meta="где густо и где пусто; цвет: число сигналов" spec={specs.themes}
        onDrill={onDrill} />
      <ChartCard title="Радар технологий" meta="классы технологий и их зрелость: от центра к краю" spec={specs.tech}
        onDrill={onDrill} legend={<Legend items={data.tech.maturities.map((name, index) => ({ label: name, ring: true,
          color: name === "не определено" ? theme.context
            : theme.seq[Math.min(3, 1 + Math.round((index / Math.max(1, data.tech.maturities.length - 1)) * 2))] }))} />} />
      <ChartCard title="Согласие людей с платформой" meta="оценки людей по ступеням балла платформы" spec={specs.agreement}
        onDrill={onDrill} />
    </div>
  );
}
