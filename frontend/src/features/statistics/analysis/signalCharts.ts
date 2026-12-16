import type { ScoreStep, Stage, StatsAnalysis, VerdictGroup } from "../../../api/statsAnalysis";
import { formatInt, formatShare, share } from "../analytics";
import { bucketLabel, bucketTitle } from "../period";
import type { ChartOption } from "./chartsCore";
import type { ChartClick } from "./EChart";
import { base, tipHtml, tooltip } from "./chartTheme";
import type { ChartTheme } from "./chartTheme";
import { GROUP_LABELS, STAGE_LABELS, STEP_LABELS } from "./drill";
import type { Drill } from "./drill";

// График вкладки: настройки, элемент за нажатием и те же элементы списком (выбор с клавиатуры и на телефоне).
export type ChartSpec = {
  option: ChartOption | ((width: number) => ChartOption);
  height: number;
  drill: (click: ChartClick) => Drill | null;
  choices: { label: string; drill: Drill }[];
  empty: boolean;
};

const STAGES: Stage[] = ["arrived", "selected", "rated", "digest"];
const STEPS: ScoreStep[] = ["strong", "useful", "watch", "weak", "none"];
const GROUPS: VerdictGroup[] = ["good", "neutral", "bad", "fix", "none", "other"];
const STREAM_NOTE = "весь поток за период, без фильтров";

function cut(text: string, length: number): string {
  return text.length > length ? `${text.slice(0, length - 1)}…` : text;
}

export function funnelChart(data: StatsAnalysis, t: ChartTheme): ChartSpec {
  const c = data.conveyor;
  const values: Record<Stage, number> = { arrived: c.arrived, selected: c.selected, rated: c.rated, digest: c.digest };
  const colors: Record<Stage, string> = { arrived: t.seq[1], selected: t.s1, rated: t.s4, digest: t.s3 };
  const drillOf = (stage: Stage): Drill => ({ element: { stage }, title: `${STAGE_LABELS[stage]} за период`,
    note: stage === "arrived" ? STREAM_NOTE : undefined });
  const option: ChartOption = {
    ...base(t),
    tooltip: { ...tooltip(t), formatter: (p: { name: Stage; value: number }) => tipHtml(STAGE_LABELS[p.name], [
      ["Сигналов", formatInt(p.value)], ["От пришедших", formatShare(share(p.value, c.arrived))]]) },
    series: [{
      type: "funnel", sort: "none", left: "4%", width: "58%", top: 6, bottom: 6, minSize: "8%", gap: 3,
      label: { show: true, position: "right", color: t.ink, fontSize: 13,
        formatter: (p: { name: Stage; value: number }) => `${STAGE_LABELS[p.name]}  ${formatInt(p.value)}` },
      labelLine: { lineStyle: { color: t.axis } },
      itemStyle: { borderColor: t.surface, borderWidth: 2 },
      emphasis: { label: { fontWeight: 700 } },
      data: STAGES.map((stage) => ({ name: stage, value: values[stage], itemStyle: { color: colors[stage] } })),
    }],
  };
  return { option, height: 340, empty: !c.arrived, drill: (click) => (click.name ? drillOf(click.name as Stage) : null),
    choices: STAGES.map((stage) => ({ label: `${STAGE_LABELS[stage]} · ${formatInt(values[stage])}`, drill: drillOf(stage) })) };
}

// Способ сбора источника пятью группами: сайты (RSS, листинг, браузер), Telegram, LinkedIn, поиск радара, материалы.
function methodGroup(method: string | null): "sites" | "telegram" | "linkedin" | "radar" | "material" {
  if (method === "telegram" || method === "linkedin" || method === "radar" || method === "material") return method;
  return "sites";
}

export const METHOD_GROUPS = { sites: "Сайты", telegram: "Telegram", linkedin: "LinkedIn", radar: "Поиск радара",
  material: "Материалы коллег" } as const;

export function methodColors(t: ChartTheme): Record<keyof typeof METHOD_GROUPS, string> {
  return { sites: t.s1, telegram: t.s2, linkedin: t.s4, radar: t.s3, material: t.context };
}

export function sourcesChart(data: StatsAnalysis, t: ChartTheme): ChartSpec {
  const rows = data.sources.filter((row) => row.brought > 0);
  const colors = methodColors(t);
  const maxShown = Math.max(1, ...rows.map((row) => row.shown));
  const drillOf = (row: (typeof rows)[number]): Drill => ({
    element: row.source_id ? { source: row.source_id } : { origin: row.origin === "material" ? "material" : "radar" },
    title: `Источник «${row.label}»`, note: STREAM_NOTE });
  const labeled = new Set(rows.slice(0, 4).map((row) => row.label));
  const option = (width: number): ChartOption => ({
    ...base(t),
    // Подписи крупных источников у правого края с выносками: на пузырях и друг на друге они не лежат.
    grid: { left: 48, right: width > 440 ? 150 : 24, top: 32, bottom: 44 },
    tooltip: { ...tooltip(t), formatter: (p: { dataIndex: number }) => {
      const row = rows[p.dataIndex];
      return tipHtml(row.label, [["Принёс", formatInt(row.brought)], ["Прошло «Отбор»", formatInt(row.accepted)],
        ["Доля", formatShare(share(row.accepted, row.brought))], ["В витринах", formatInt(row.shown)],
        ["В дайджесте", formatInt(row.digest)]], METHOD_GROUPS[methodGroup(row.method)]);
    } },
    xAxis: { type: "log", name: "принёс сигналов", nameLocation: "middle", nameGap: 28, min: 1,
      axisLabel: { color: t.muted, formatter: (value: number) => formatInt(value) }, axisLine: { lineStyle: { color: t.axis } },
      splitLine: { lineStyle: { color: t.grid } } },
    yAxis: { type: "value", name: "прошло «Отбор», %", nameTextStyle: { color: t.muted, align: "left" }, nameGap: 10, min: 0, max: 100,
      axisLabel: { color: t.muted }, splitLine: { lineStyle: { color: t.grid } } },
    series: [{
      type: "scatter",
      data: rows.map((row) => ({
        value: [row.brought, Math.round((row.accepted / row.brought) * 1000) / 10],
        symbolSize: 10 + 34 * Math.sqrt(row.shown / maxShown),
        itemStyle: { color: colors[methodGroup(row.method)], opacity: 0.85, borderColor: t.surface, borderWidth: 1.5 },
        label: { show: width > 440 && labeled.has(row.label), formatter: cut(row.label, 20), color: t.ink2, fontSize: 12 },
      })),
      emphasis: { scale: 1.15, itemStyle: { opacity: 1 } },
      labelLine: { show: true, length2: 4, lineStyle: { color: t.axis, width: 1 } },
      labelLayout: () => ({ x: width - 8, align: "right", moveOverlap: "shiftY" }),
    }],
  });
  return { option, height: 340, empty: !rows.length, drill: (click) => (rows[click.dataIndex] ? drillOf(rows[click.dataIndex]) : null),
    choices: rows.map((row) => ({ label: `${row.label} · ${formatInt(row.brought)}`, drill: drillOf(row) })) };
}

export function themesChart(data: StatsAnalysis, t: ChartTheme): ChartSpec {
  const { names, cells } = data.themes;
  const max = Math.max(1, ...cells.map(([, , n]) => n));
  const drillOf = (theme: number, bucket: number): Drill => ({
    element: { cell_theme: names[theme], bucket: data.buckets[bucket] },
    title: `Тема «${names[theme]}», ${bucketTitle(data.buckets[bucket], data.unit)}` });
  const option = (width: number): ChartOption => ({
    ...base(t),
    grid: { left: width < 560 ? 112 : 250, right: 12, top: 8, bottom: 52 },
    tooltip: { ...tooltip(t), formatter: (p: { value: [number, number, number] }) => tipHtml(names[p.value[1]], [
      [bucketTitle(data.buckets[p.value[0]], data.unit), formatInt(p.value[2])]]) },
    xAxis: { type: "category", data: data.buckets.map((key) => bucketLabel(key, data.unit)), splitArea: { show: false },
      axisLabel: { color: t.muted, hideOverlap: true }, axisLine: { lineStyle: { color: t.axis } }, axisTick: { show: false } },
    yAxis: { type: "category", data: names, inverse: true, axisTick: { show: false }, axisLine: { show: false },
      axisLabel: { color: t.ink, width: width < 560 ? 104 : 240, overflow: "truncate" } },
    visualMap: { min: 0, max, show: true, orient: "horizontal", left: "center", bottom: 0, itemWidth: 10, itemHeight: 140,
      calculable: false, text: [formatInt(max), "0"], textStyle: { color: t.muted }, inRange: { color: t.seq } },
    series: [{ type: "heatmap", data: cells.map(([theme, bucket, n]) => [bucket, theme, n]),
      itemStyle: { borderColor: t.surface, borderWidth: 2, borderRadius: 2 },
      emphasis: { itemStyle: { borderColor: t.ink, borderWidth: 1.5 } } }],
  });
  const top = cells.slice().sort((a, b) => b[2] - a[2]).slice(0, 15);
  return { option, height: Math.max(220, names.length * 28 + 70), empty: !cells.length,
    drill: (click) => {
      const value = click.value as [number, number, number] | undefined;
      return value ? drillOf(value[1], value[0]) : null;
    },
    choices: top.map(([theme, bucket, n]) => ({ label: `${names[theme]}, ${bucketTitle(data.buckets[bucket], data.unit)} · ${formatInt(n)}`,
      drill: drillOf(theme, bucket) })) };
}

export function techChart(data: StatsAnalysis, t: ChartTheme): ChartSpec {
  const { classes, maturities, cells } = data.tech;
  const max = Math.max(1, ...cells.map(([, , n]) => n));
  const ringColors = maturities.map((name, index) => (name === "не определено" ? t.context
    : t.seq[Math.min(3, 1 + Math.round((index / Math.max(1, maturities.length - 1)) * 2))]));
  const drillOf = (cls: number, maturity: number): Drill => ({ element: { tech_class: classes[cls], maturity: maturities[maturity] },
    title: `${classes[cls]}, ${maturities[maturity]}` });
  const option = (width: number): ChartOption => ({
    ...base(t),
    polar: { radius: ["18%", width < 560 ? "60%" : "66%"], center: ["50%", "52%"] },
    tooltip: { ...tooltip(t), formatter: (p: { value: [number, number, number] }) => tipHtml(classes[p.value[1]], [
      [maturities[p.value[0]], formatInt(p.value[2])]]) },
    angleAxis: { type: "category", data: classes, boundaryGap: true, startAngle: 90 + 180 / Math.max(1, classes.length),
      axisLine: { lineStyle: { color: t.grid } },
      splitLine: { show: true, lineStyle: { color: t.grid, type: "dashed" } },
      axisLabel: { color: t.ink2, fontSize: 11, hideOverlap: true, formatter: (name: string) => cut(name, width < 560 ? 10 : 14) } },
    radiusAxis: { type: "category", data: maturities, axisLine: { show: false }, axisTick: { show: false },
      axisLabel: { show: false }, splitLine: { show: true, lineStyle: { color: t.grid } } },
    series: [{ type: "scatter", coordinateSystem: "polar",
      data: cells.map(([cls, maturity, n]) => ({ value: [maturity, cls, n], symbolSize: 8 + 26 * Math.sqrt(n / max),
        itemStyle: { color: ringColors[maturity], borderColor: t.surface, borderWidth: 1.5 } })),
      emphasis: { scale: 1.2 } }],
  });
  return { option, height: 420, empty: !cells.length,
    drill: (click) => {
      const value = click.value as [number, number, number] | undefined;
      return value ? drillOf(value[1], value[0]) : null;
    },
    choices: cells.slice().sort((a, b) => b[2] - a[2]).map(([cls, maturity, n]) => ({
      label: `${classes[cls]}, ${maturities[maturity]} · ${formatInt(n)}`, drill: drillOf(cls, maturity) })) };
}

export function agreementChart(data: StatsAnalysis, t: ChartTheme): ChartSpec {
  const groups = GROUPS.filter((group) => data.agreement.cells.some(([g]) => g === group));
  const steps = STEPS;
  const max = Math.max(1, ...data.agreement.cells.map(([, , n]) => n));
  const drillOf = (group: VerdictGroup, step: ScoreStep): Drill => ({ element: { verdict_group: group, step },
    title: `Оценки «${GROUP_LABELS[group]}» у ступени «${STEP_LABELS[step]}»`, note: "отметки людей за период" });
  const option = (width: number): ChartOption => ({
    ...base(t),
    grid: { left: width < 560 ? 92 : 120, right: 12, top: 8, bottom: 48 },
    tooltip: { ...tooltip(t), formatter: (p: { value: [number, number, number] }) => tipHtml(GROUP_LABELS[groups[p.value[1]]], [
      [STEP_LABELS[steps[p.value[0]]], formatInt(p.value[2])]]) },
    xAxis: { type: "category", data: steps.map((step) => STEP_LABELS[step]), axisTick: { show: false },
      axisLine: { lineStyle: { color: t.axis } },
      axisLabel: { color: t.ink2, interval: 0, fontSize: 11, lineHeight: 14, formatter: (label: string) => label.replace(" ", "\n") } },
    yAxis: { type: "category", data: groups.map((group) => GROUP_LABELS[group]), inverse: true, axisTick: { show: false },
      axisLine: { show: false }, axisLabel: { color: t.ink } },
    visualMap: { min: 0, max, show: false, inRange: { color: t.seq } },
    series: [{ type: "heatmap",
      // Число в клетке: на тёмной клетке светлым, на светлой тёмным.
      data: data.agreement.cells.map(([group, step, n]) => ({ value: [steps.indexOf(step), groups.indexOf(group), n],
        label: { color: n > max * 0.45 ? t.onColor : t.ink } })),
      label: { show: true, fontSize: 12, formatter: (p: { value: [number, number, number] }) => formatInt(p.value[2]) },
      itemStyle: { borderColor: t.surface, borderWidth: 2, borderRadius: 2 },
      emphasis: { itemStyle: { borderColor: t.ink, borderWidth: 1.5 } } }],
  });
  return { option, height: Math.max(200, groups.length * 44 + 60), empty: !data.agreement.cells.length,
    drill: (click) => {
      const value = click.value as [number, number, number] | undefined;
      return value ? drillOf(groups[value[1]], steps[value[0]]) : null;
    },
    choices: data.agreement.cells.map(([group, step, n]) => ({
      label: `${GROUP_LABELS[group]}, ${STEP_LABELS[step]} · ${formatInt(n)}`, drill: drillOf(group, step) })) };
}
