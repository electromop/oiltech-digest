import { useEffect, useMemo, useRef, useState } from "react";
import type { RefObject } from "react";
import type { StatsAnalysis } from "../../../api/statsAnalysis";
import { formatInt, plural } from "../analytics";
import pageStyles from "../Statistics.module.css";
import type { ChartOption } from "./chartsCore";
import { EChart } from "./EChart";
import { base, tipHtml, tooltip } from "./chartTheme";
import type { ChartTheme } from "./chartTheme";
import type { Drill } from "./drill";
import { egoHeight, egoLayout } from "./egoLayout";
import type { EgoItem, Partner } from "./egoLayout";
import styles from "./analysis.module.css";

export type Mode = "all" | "deal";
type Network = { signals: Map<string, number>; tech: Map<string, number>; partners: Map<string, Partner[]>; pairs: [string, string, number, boolean][] };

export function network(raw: StatsAnalysis["network"], mode: Mode): Network {
  const signals = new Map(raw.companies.map(([name, n]) => [name, n]));
  const tech = new Map(raw.companies.map(([name, , t]) => [name, t]));
  const partners = new Map<string, Partner[]>();
  const pairs: Network["pairs"] = [];
  for (const [a, b, n, deal] of raw.pairs) {
    if (mode === "deal" && !deal) continue;
    const nameA = raw.companies[a][0];
    const nameB = raw.companies[b][0];
    pairs.push([nameA, nameB, n, deal]);
    for (const [x, y] of [[nameA, nameB], [nameB, nameA]]) {
      const list = partners.get(x) ?? [];
      list.push({ name: y, n, deal, tech: (tech.get(y) ?? 0) * 2 > (signals.get(y) ?? 0) });
      partners.set(x, list);
    }
  }
  partners.forEach((list) => list.sort((p, q) => q.n - p.n || p.name.localeCompare(q.name)));
  return { signals, tech, partners, pairs };
}

function useWidth(ref: RefObject<HTMLElement>): number {
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const element = ref.current;
    if (!element) return undefined;
    setWidth(element.clientWidth);
    if (typeof ResizeObserver === "undefined") return undefined;
    const observer = new ResizeObserver(() => setWidth(element.clientWidth));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  return width;
}

// «Взаимодействия»: компания в центре, партнёры по общим сигналам. Нажатие на партнёра переносит его в центр (прежний
// центр подсвечен, есть «Назад») и открывает справа их общие сигналы; нажатие на центр открывает сигналы компании.
export function InteractionsTab({ data, theme, onDrill }: { data: StatsAnalysis; theme: ChartTheme; onDrill: (drill: Drill) => void }) {
  const [mode, setMode] = useState<Mode>("all");
  const [center, setCenter] = useState<string | null>(null);
  const [trail, setTrail] = useState<string[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [allPartners, setAllPartners] = useState(false);
  const wrap = useRef<HTMLDivElement>(null);
  const width = useWidth(wrap) || 800;
  const net = useMemo(() => network(data.network, mode), [data.network, mode]);
  const ranked = useMemo(() => [...net.partners.keys()].sort((a, b) => (net.partners.get(b)?.length ?? 0)
    - (net.partners.get(a)?.length ?? 0) || (net.signals.get(b) ?? 0) - (net.signals.get(a) ?? 0) || a.localeCompare(b)), [net]);
  const current = center && net.partners.has(center) ? center : ranked[0] ?? null;
  const partners = current ? net.partners.get(current) ?? [] : [];
  const items = useRef<EgoItem[]>([]);
  const height = egoHeight(partners.length, width);
  const fonts = useMemo(() => ({ regular: `13px ${theme.font}`, bold: `700 13px ${theme.font}`, center: `700 15px ${theme.font}`,
    small: `12px ${theme.font}` }), [theme]);

  const pairDrill = (a: string, b: string): Drill => ({ element: { company: a, partner: b }, title: `${a} и ${b}`,
    note: "общие сигналы" });
  const move = (partner: string) => {
    if (!current) return;
    setTrail((list) => [...list, current]);
    setSelected(current);
    setCenter(partner);
    setAllPartners(false);
    onDrill(pairDrill(partner, current));
  };

  const option = useMemo(() => (w: number): ChartOption => {
    if (!current) return {};
    const sub = plural(net.signals.get(current) ?? 0, "сигнал", "сигнала", "сигналов");
    items.current = egoLayout({ center: current, centerSub: sub, partners, width: w, selected, active: false, fonts });
    return {
      ...base(theme),
      tooltip: { ...tooltip(theme), formatter: (p: { dataIndex: number }) => {
        const item = items.current[p.dataIndex];
        if (!item) return "";
        if (item.kind === "center") return tipHtml(item.name, [["Сигналов", formatInt(net.signals.get(item.name) ?? 0)],
          ["Партнёров", formatInt(partners.length)]], "Нажмите, чтобы открыть сигналы компании");
        return tipHtml(`${current} и ${item.name}`, [["Общих сигналов", formatInt(item.n)],
          ["Связь", item.deal ? "сделка или контракт" : "совместное упоминание"]], `Нажмите: ${item.name} перейдёт в центр`);
      } },
      series: [{ type: "custom", coordinateSystem: "none", data: items.current.map((_, index) => [index]),
        renderItem: (params: { dataIndex: number }) => drawItem(items.current[params.dataIndex], theme, fonts) }],
    };
  }, [current, partners, selected, theme, fonts, net, height]);

  const prev = trail[trail.length - 1];
  const list = allPartners ? partners : partners.slice(0, 8);
  const topPairs = net.pairs.slice().sort((p, q) => q[2] - p[2] || p[0].localeCompare(q[0])).slice(0, 6);
  return (
    <div className={styles.tabGrid}>
      <section className={`${pageStyles.card} ${styles.wide}`} aria-label="Взаимодействия компаний">
        <div className={styles.graphTools}>
          <div className="periodSwitch" role="group" aria-label="Связи">
            {(["all", "deal"] as Mode[]).map((value) => (
              <button key={value} type="button" className={mode === value ? "primaryButton" : "ghostButton"} aria-pressed={mode === value}
                onClick={() => { setMode(value); setSelected(null); }}>
                {value === "all" ? "Все совместные" : "Сделки и контракты"}
              </button>
            ))}
          </div>
          <label className={styles.picker}>
            <span>Компания в центре</span>
            <select value={current ?? ""} onChange={(event) => { setCenter(event.target.value); setTrail([]); setSelected(null); }}>
              {(current && !ranked.slice(0, 200).includes(current) ? [current, ...ranked.slice(0, 199)] : ranked.slice(0, 200)).map((name) => (
                <option key={name} value={name}>{name} · {plural(net.partners.get(name)?.length ?? 0, "партнёр", "партнёра", "партнёров")}</option>
              ))}
            </select>
          </label>
          {prev && <button type="button" className="ghostButton" onClick={() => { setCenter(prev); setTrail(trail.slice(0, -1)); setSelected(null); }}>
            ← Назад: {prev}</button>}
        </div>
        <ul className={styles.legend} aria-hidden="true">
          <li><i className={styles.legendBox} style={{ color: theme.technology }} />больше техрадара</li>
          <li><i className={styles.legendBox} style={{ color: theme.business }} />больше бизнес-ленты</li>
          <li><i className={styles.legendLine} />сделка или контракт</li>
          <li><i className={`${styles.legendLine} ${styles.legendDash}`} />совместное упоминание</li>
        </ul>
        <div className={styles.graphWrap}>
          <div ref={wrap} className={styles.graphChart}>
            {current ? (
              <EChart option={option} height={height} label={`Партнёры компании ${current}`} onClick={(click) => {
                const item = items.current[click.dataIndex];
                if (!item || !current) return;
                if (item.kind === "center") onDrill({ element: { company: current }, title: `Сигналы компании ${current}` });
                else move(item.name);
              }} />
            ) : <p className={pageStyles.chartEmpty}>В выборке нет сигналов, где названы две компании.</p>}
          </div>
          <aside className={styles.pairs} aria-label="Партнёры и частые пары">
            {current && <h4 className={styles.pairsTitle}>Партнёры: {current}</h4>}
            {list.map((partner) => (
              <button key={partner.name} type="button" className={styles.pair} onClick={() => move(partner.name)}>
                <span>{partner.name}<small>{partner.deal ? "сделка или контракт" : "совместное упоминание"}</small></span>
                <b>{formatInt(partner.n)}</b>
              </button>
            ))}
            {partners.length > list.length && (
              <button type="button" className="ghostButton compactButton" onClick={() => setAllPartners(true)}>
                Все партнёры ({formatInt(partners.length)})</button>
            )}
            {topPairs.length > 0 && <h4 className={styles.pairsTitle}>Частые пары в выборке</h4>}
            {topPairs.map(([a, b, n, deal]) => (
              <button key={`${a}|${b}`} type="button" className={styles.pair} onClick={() => {
                if (current && current !== a) setTrail((items) => [...items, current]);
                setCenter(a);
                setSelected(b);
                onDrill(pairDrill(a, b));
              }}>
                <span>{a} и {b}<small>{deal ? "сделка или контракт" : "совместное упоминание"}</small></span>
                <b>{formatInt(n)}</b>
              </button>
            ))}
          </aside>
        </div>
        <p className={pageStyles.muted}>
          Связь: общий сигнал двух компаний; число в рамке и толщина линии показывают, сколько общих сигналов. В выборке
          {" "}{plural(data.network.total_companies, "компания", "компании", "компаний")}, пар {formatInt(data.network.total_pairs)}.
        </p>
      </section>
    </div>
  );
}

export type Fonts = { regular: string; bold: string; center: string; small: string };

function text(x: number, y: number, value: string, fill: string, font: string, align: "left" | "center" | "right") {
  return { type: "text", silent: true, style: { x, y, text: value, fill, font, align, verticalAlign: "middle",
    textAlign: align, textVerticalAlign: "middle" } };
}

export function drawItem(item: EgoItem | undefined, theme: ChartTheme, fonts: Fonts) {
  if (!item) return null;
  const k = theme.reduced ? 0 : 1;
  if (item.kind === "center") {
    const tx = item.x0 + item.w / 2;
    const ty = item.y0 + item.h / 2;
    return { type: "group", enterFrom: { y: 10 * k }, enterAnimation: { duration: 520 * k, easing: "cubicOut" }, children: [
      { type: "rect", shape: { x: item.x0, y: item.y0, width: item.w, height: item.h, r: 6 },
        style: { fill: theme.inverse, shadowBlur: 10, shadowColor: "rgba(0,0,0,.22)", shadowOffsetY: 2 },
        enterFrom: { style: { opacity: 0 } }, enterAnimation: { duration: 400 * k } },
      text(tx, ty - 8, item.label, theme.onColor, fonts.center, "center"),
      text(tx, ty + 11, item.sub, theme.onColor, fonts.small, "center"),
    ] };
  }
  const delay = (140 + item.order * 32) * k;
  const slide = { x: -14 * item.dir * k, style: { opacity: 0 } };
  const appear = { duration: 380 * k, delay: delay + 220 * k };
  const curve = { x1: item.sx, y1: item.sy, x2: item.ex, y2: item.ey, cpx1: item.mx, cpy1: item.sy, cpx2: item.mx, cpy2: item.ey };
  const stroke = item.selected ? theme.ink : item.tech ? theme.technology : theme.business;
  return { type: "group", children: [
    { type: "bezierCurve", shape: { ...curve }, style: { stroke: "rgba(0,0,0,0)", lineWidth: 12, fill: null } },
    { type: "bezierCurve", silent: true, shape: { ...curve, percent: 1 },
      style: { stroke: item.selected ? theme.ink : theme.axis, lineWidth: item.selected ? Math.max(2.5, item.lw) : item.lw,
        fill: null, lineDash: item.deal ? null : [5, 4], lineCap: "round" },
      emphasis: { style: { stroke: theme.s1 } }, enterFrom: { shape: { percent: 0 } },
      enterAnimation: { duration: 560 * k, delay, easing: "cubicOut" } },
    { type: "rect", shape: { x: item.bx, y: item.by, width: item.bw, height: item.bh, r: 4 },
      style: { fill: item.selected ? theme.selected : theme.surface, stroke, lineWidth: item.selected ? 2 : 1.5 },
      emphasis: { style: { fill: theme.selected } }, enterFrom: slide, enterAnimation: appear },
    { ...text(item.bx + 10, item.by + item.bh / 2, item.label, theme.ink, fonts.regular, "left"), enterFrom: slide, enterAnimation: appear },
    { ...text(item.bx + item.bw - 9, item.by + item.bh / 2, String(item.n), theme.ink, fonts.bold, "right"), enterFrom: slide,
      enterAnimation: appear },
  ] };
}
