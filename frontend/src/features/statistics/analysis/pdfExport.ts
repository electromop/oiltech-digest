import { CanvasRenderer } from "echarts/renderers";
import type { StatsAnalysis } from "../../../api/statsAnalysis";
import type { PeriodStats } from "../../../api/types";
import { formatInt, formatRub, formatShare, plural, share } from "../analytics";
import { echarts } from "./chartsCore";
import type { ChartOption } from "./chartsCore";
import { lightChartTheme } from "./chartTheme";
import type { ChartTheme } from "./chartTheme";
import { egoHeight, egoLayout } from "./egoLayout";
import { drawItem, network } from "./InteractionsTab";
import { agreementChart, funnelChart, sourcesChart, techChart, themesChart } from "./signalCharts";
import { costParts, costsOption } from "./WorkTab";

// Выгрузка «Статистики» в PDF без окна печати: каждый график рисуется в браузере картинкой высокого разрешения и
// ложится на лист A4, подписи тоже рисуются в браузере шрифтом экрана. Так кириллица выходит без встраивания шрифта.
// Лист всегда светлый. Библиотека PDF и этот файл грузятся только по нажатию кнопки.
echarts.use([CanvasRenderer]);

export type PdfInput = {
  since: string;
  until: string;
  caption: string;
  filters: string;
  analysis: StatsAnalysis;
  stats: PeriodStats;
};

const PAGE = { width: 297, height: 210, margin: 12 };
const PX_PER_MM = 4;
const SCALE = 2;

type Line = { text: string; size: number; bold?: boolean; color?: string };
type Image = { url: string; height: number };

// Строки текста картинкой: перенос по словам на ширину width (мм), размер шрифта в мм.
function textImage(lines: Line[], width: number, theme: ChartTheme): Image {
  const canvas = document.createElement("canvas");
  const context = canvas.getContext("2d");
  if (!context) return { url: "", height: 0 };
  const px = PX_PER_MM * SCALE;
  const maxWidth = width * px;
  const laid: { text: string; font: string; color: string; size: number }[] = [];
  for (const line of lines) {
    const size = line.size * px;
    const font = `${line.bold ? "700 " : ""}${size}px ${theme.font}`;
    context.font = font;
    let current = "";
    for (const word of line.text.split(" ")) {
      const next = current ? `${current} ${word}` : word;
      if (current && context.measureText(next).width > maxWidth) {
        laid.push({ text: current, font, color: line.color ?? theme.ink, size });
        current = word;
      } else current = next;
    }
    laid.push({ text: current, font, color: line.color ?? theme.ink, size });
  }
  const height = laid.reduce((sum, line) => sum + line.size * 1.4, 0);
  canvas.width = Math.ceil(maxWidth);
  canvas.height = Math.max(1, Math.ceil(height));
  context.fillStyle = "#ffffff";
  context.fillRect(0, 0, canvas.width, canvas.height);
  let y = 0;
  for (const line of laid) {
    context.font = line.font;
    context.fillStyle = line.color;
    context.textBaseline = "top";
    context.fillText(line.text, 0, y + line.size * 0.15);
    y += line.size * 1.4;
  }
  return { url: canvas.toDataURL("image/png"), height: height / px };
}

function chartImage(option: ChartOption | ((width: number) => ChartOption), width: number, height: number): string {
  const pixelWidth = Math.round(width * PX_PER_MM);
  const pixelHeight = Math.round(height * PX_PER_MM);
  const host = document.createElement("div");
  host.style.cssText = `position:fixed;left:-20000px;top:0;width:${pixelWidth}px;height:${pixelHeight}px;`;
  document.body.appendChild(host);
  try {
    const chart = echarts.init(host, undefined, { renderer: "canvas", width: pixelWidth, height: pixelHeight });
    chart.setOption({ ...(typeof option === "function" ? option(pixelWidth) : option), animation: false });
    const url = chart.getDataURL({ type: "png", pixelRatio: SCALE, backgroundColor: "#ffffff" });
    chart.dispose();
    return url;
  } finally {
    host.remove();
  }
}

function egoOption(data: StatsAnalysis, theme: ChartTheme, width: number): { option: ChartOption; center: string; height: number } | null {
  const net = network(data.network);
  const center = [...net.partners.keys()].sort((a, b) => (net.partners.get(b)?.length ?? 0) - (net.partners.get(a)?.length ?? 0)
    || (net.signals.get(b) ?? 0) - (net.signals.get(a) ?? 0) || a.localeCompare(b))[0];
  if (!center) return null;
  const partners = net.partners.get(center) ?? [];
  const fonts = { regular: `13px ${theme.font}`, bold: `700 13px ${theme.font}`, center: `700 15px ${theme.font}`, small: `12px ${theme.font}` };
  const pixelWidth = Math.round(width * PX_PER_MM);
  const items = egoLayout({ center, centerSub: plural(net.signals.get(center) ?? 0, "сигнал", "сигнала", "сигналов"), partners,
    width: pixelWidth, selected: null, active: false, fonts });
  return {
    center,
    height: egoHeight(partners.length, pixelWidth) / PX_PER_MM,
    option: { series: [{ type: "custom", coordinateSystem: "none", data: items.map((_, index) => [index]),
      renderItem: (params: { dataIndex: number }) => drawItem(items[params.dataIndex], theme, fonts) }] },
  };
}

export async function exportStatisticsPdf(input: PdfInput): Promise<void> {
  const [{ jsPDF }, mapModule] = await Promise.all([import("jspdf"), import("./MapTab")]);
  const theme = lightChartTheme();
  const { analysis: a, stats } = input;
  const doc = new jsPDF({ orientation: "landscape", unit: "mm", format: "a4", compress: true });
  const width = PAGE.width - PAGE.margin * 2;
  let y = PAGE.margin;
  const place = (image: Image, x = PAGE.margin, w = width) => {
    if (image.url) doc.addImage(image.url, "PNG", x, y, w, image.height, undefined, "FAST");
  };
  const room = (height: number) => {
    if (y + height > PAGE.height - PAGE.margin) {
      doc.addPage();
      y = PAGE.margin;
    }
  };
  type Chart = { title: string; note: string; option: ChartOption | ((w: number) => ChartOption); height: number };
  // Один график во всю ширину или два рядом; заголовок и подпись над каждым.
  const row = (charts: Chart[]) => {
    const gap = 8;
    const w = (width - gap * (charts.length - 1)) / charts.length;
    const heads = charts.map((chart) => textImage([{ text: chart.title, size: 4.6, bold: true },
      { text: chart.note, size: 3.2, color: theme.muted }], w, theme));
    const headHeight = Math.max(...heads.map((head) => head.height));
    const height = Math.max(...charts.map((chart) => chart.height));
    room(headHeight + 2 + height);
    heads.forEach((head, index) => place(head, PAGE.margin + index * (w + gap), w));
    y += headHeight + 2;
    charts.forEach((chart, index) => place({ url: chartImage(chart.option, w, chart.height), height: chart.height },
      PAGE.margin + index * (w + gap), w));
    y += height + 8;
  };

  const c = a.conveyor;
  const t = stats.signals.total;
  const people = stats.people;
  const header = textImage([
    { text: "Статистика OilTech Digest", size: 7, bold: true },
    { text: input.caption, size: 3.6, color: theme.ink2 },
    { text: input.filters, size: 3.6, color: theme.ink2 },
    { text: "Вывод за период", size: 5.2, bold: true },
    { text: `пришло ${formatInt(c.arrived)} → отобрано ${formatInt(c.selected)} (${formatShare(share(c.selected, c.arrived))}) → `
      + `оценено ${formatInt(c.rated)} (${formatShare(share(c.rated, c.selected))}) → в дайджесте ${formatInt(c.digest)}`, size: 5.2, bold: true },
    { text: `Пришло сигналов ${formatInt(t.arrived)} (лента ${formatInt(t.feed)}, поиск радара ${formatInt(t.radar)}, материалы коллег `
      + `${formatInt(t.material)}) · отобрано в ленты ${formatInt(t.technology + t.business)} · в дайджесте `
      + `${formatInt(t.digest_technology + t.digest_business)} · работали ${formatInt(people.worked)} из ${formatInt(people.admitted)} `
      + `(${plural(people.totals.total, "действие", "действия", "действий")}) · затраты ${formatRub(stats.costs.total_rub)}`, size: 3.6 },
  ], width, theme);
  place(header);
  y += header.height + 6;
  row([{ title: "Воронка", note: "сколько дошло до каждого этапа", option: funnelChart(a, theme).option, height: 95 },
    { title: "Источники", note: "кто приносит много и что проходит «Отбор» · весь поток",
      option: sourcesChart(a, theme).option, height: 95 }]);
  const themes = themesChart(a, theme);
  row([{ title: "Темы по интервалам", note: "чем темнее клетка, тем больше сигналов", option: themes.option,
    height: Math.min(150, themes.height / PX_PER_MM + 10) }]);
  const agreement = agreementChart(a, theme);
  row([{ title: "Радар технологий", note: "классы технологий, зрелость растёт от центра к краю", option: techChart(a, theme).option,
    height: 120 }, { title: "Согласие людей с платформой", note: "оценки людей по ступеням балла платформы",
    option: agreement.option, height: Math.min(120, agreement.height / PX_PER_MM + 12) }]);
  row([{ title: "Карта мира", note: `сигналы о событиях по странам; без страны события ${formatInt(c.no_country)}`,
    option: mapModule.worldMapOption(a, theme), height: 140 }]);
  const ego = egoOption(a, theme, width);
  if (ego) row([{ title: `Связи компании ${ego.center}`, note: "у неё больше всего партнёров, число в рамке показывает общие сигналы",
    option: ego.option, height: Math.min(170, ego.height) }]);
  const parts = costParts(stats, theme);
  if (parts.length) row([{ title: "Куда ушли деньги", note: parts.map((part) => `${part.label} ${formatRub(part.value)}`).join(" · "),
    option: costsOption(parts, stats.costs.total_rub, theme), height: 80 }]);
  const rows = people.rows.filter((row) => row.total > 0).slice(0, 20);
  if (rows.length) {
    const table = textImage([{ text: "Кто и сколько сделал", size: 4.6, bold: true },
      ...rows.map((row) => ({ text: `${row.person} · всего ${formatInt(row.total)} · обратная связь ${formatInt(row.feedback)} · `
        + `«в дайджест» ${formatInt(row.digest)} · решения ${formatInt(row.decisions)} · материалы ${formatInt(row.materials)}`, size: 3.4 }))],
    width, theme);
    room(table.height);
    place(table);
  }
  doc.save(`statistika_${input.since}_${input.until}.pdf`);
}
