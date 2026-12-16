import { useMemo } from "react";
import type { StatsAnalysis } from "../../../api/statsAnalysis";
import { formatInt, plural } from "../analytics";
import pageStyles from "../Statistics.module.css";
import { MapChart } from "echarts/charts";
import { GeoComponent } from "echarts/components";
import { echarts } from "./chartsCore";
import type { ChartOption } from "./chartsCore";
import { EChart } from "./EChart";
import { base, tipHtml, tooltip } from "./chartTheme";
import type { ChartTheme } from "./chartTheme";
import type { Drill } from "./drill";
import world from "./world-ru.json";
import styles from "./analysis.module.css";

type World = { points: Record<string, [number, number]> };
const POINTS = (world as unknown as World).points;
echarts.use([MapChart, GeoComponent]);
echarts.registerMap("world-ru", world as unknown as Parameters<typeof echarts.registerMap>[1]);

// Кружок с числом у крупных стран: размер по разряду числа; кружки, которые накрыли бы друг друга, не ставятся.
function badgeSize(count: number): number {
  return count >= 100 ? 34 : count >= 10 ? 28 : 24;
}

function badges(rows: StatsAnalysis["countries"], width: number, limit: number) {
  // Карта мира от -180 до 190 градусов долготы и от -56 до 84 широты: пикселей на градус примерно по ширине места.
  const perDegree = Math.max(1, width - 20) / 370;
  const placed: [number, number, number][] = [];
  const result: { name: string; value: [number, number, number] }[] = [];
  for (const row of rows) {
    const point = POINTS[row.country];
    if (!point || result.length >= limit) continue;
    const size = badgeSize(row.count);
    const x = point[0] * perDegree;
    const y = -point[1] * perDegree / 0.75;
    if (placed.some(([px, py, ps]) => Math.hypot(px - x, py - y) < (ps + size) / 2 + 3)) continue;
    placed.push([x, y, size]);
    result.push({ name: row.country, value: [point[0], point[1], row.count] });
  }
  return result;
}

export function worldMapOption(data: StatsAnalysis, theme: ChartTheme) {
  const rows = data.countries;
  const counts = new Map(rows.map((row) => [row.country, row]));
  const max = Math.max(1, ...rows.map((row) => row.count));
  return (width: number): ChartOption => ({
    ...base(theme),
    tooltip: { ...tooltip(theme), formatter: (p: { name: string }) => {
      const row = counts.get(p.name);
      if (!row) return tipHtml(p.name, [["Сигналов", "0"]]);
      return tipHtml(p.name, [["Сигналов", formatInt(row.count)], ["Техрадар", formatInt(row.technology)],
        ["Бизнес-лента", formatInt(row.count - row.technology)]], "Нажмите, чтобы открыть сигналы");
    } },
    visualMap: { type: "continuous", min: 0, max, seriesIndex: 0, orient: "horizontal", left: 8, bottom: 4, itemWidth: 10,
      itemHeight: 120, text: [formatInt(max), "0"], textStyle: { color: theme.muted }, inRange: { color: theme.seq },
      calculable: false },
    geo: { map: "world-ru", roam: true, scaleLimit: { min: 1, max: 8 }, top: 8, bottom: 32, left: 8, right: 8,
      itemStyle: { areaColor: theme.layer, borderColor: theme.surface, borderWidth: 0.7 },
      emphasis: { itemStyle: { areaColor: theme.selected }, label: { show: false } }, select: { disabled: true } },
    series: [
      { type: "map", geoIndex: 0, data: rows.map((row) => ({ name: row.country, value: row.count })) },
      { type: "scatter", coordinateSystem: "geo", symbol: "circle", zlevel: 2,
        symbolSize: (value: [number, number, number]) => badgeSize(value[2]),
        itemStyle: { color: theme.surface, borderColor: theme.inverse, borderWidth: 1.5 },
        label: { show: true, position: "inside", color: theme.ink, fontWeight: 700, fontSize: 12,
          formatter: (p: { value: [number, number, number] }) => formatInt(p.value[2]) },
        emphasis: { scale: 1.15 },
        data: badges(rows, width, width < 600 ? 8 : 14) },
    ],
  });
}

// «Карта мира»: заливка по числу сигналов о событиях страны, кружки с числом, выбор страны из списка. Нажатие на
// страну открывает её сигналы справа; фильтры экрана не меняются.
export default function MapTab({ data, theme, onDrill }: { data: StatsAnalysis; theme: ChartTheme; onDrill: (drill: Drill) => void }) {
  const rows = data.countries;
  const counts = useMemo(() => new Map(rows.map((row) => [row.country, row])), [rows]);
  const drillOf = (country: string): Drill => ({ element: { in_country: country }, title: `Страна «${country}»`,
    note: "сигналы о событиях в стране" });
  const option = useMemo(() => worldMapOption(data, theme), [data, theme]);

  return (
    <div className={styles.tabGrid}>
      <section className={`${pageStyles.card} ${styles.wide}`} aria-label="Карта мира">
        <div className={pageStyles.cardHead}>
          <h3 className={pageStyles.cardTitle}>Где происходят события</h3>
          <label className={styles.picker}>
            <span>Выбрать страну из списка</span>
            <select value="" onChange={(event) => event.target.value && onDrill(drillOf(event.target.value))}>
              <option value="">Все страны</option>
              {rows.map((row) => <option key={row.country} value={row.country}>{row.country} · {formatInt(row.count)}</option>)}
            </select>
          </label>
        </div>
        {rows.length ? (
          <EChart option={option} height={460} label="Карта мира, число сигналов по странам событий"
            onClick={(click) => {
              const name = click.name ?? "";
              if (counts.has(name)) onDrill(drillOf(name));
            }} />
        ) : <p className={pageStyles.chartEmpty}>У сигналов периода нет стран событий.</p>}
        <p className={pageStyles.muted}>
          Чем темнее страна, тем больше сигналов о событиях в ней. Сигнал о событии в двух странах окрашивает обе, а в общем
          счёте идёт один раз. На карте {plural(rows.length, "страна", "страны", "стран")}, ещё
          {" "}{plural(data.conveyor.no_country, "сигнал", "сигнала", "сигналов")} без страны события. Приближайте карту колесом
          мыши или жестом.
        </p>
      </section>
    </div>
  );
}
