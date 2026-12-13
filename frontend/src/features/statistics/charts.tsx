// Графики экрана «Статистика»: SVG без библиотек, в пикселях контейнера, поэтому подписи не растут вместе с
// шириной экрана. Правила: столбец не толще 24px с закруглённым верхом и прямым основанием, зазор 2px
// цвета фона между сегментами стопки, сетка сплошным волоском, опорная линия пунктиром 1,5px с подписью, легенда при
// двух сериях и больше, подписи оси через интервал, подсказка по наведению и с клавиатуры (стрелки), таблица-двойник
// для читалки экрана.
import { useEffect, useRef, useState } from "react";
import type { KeyboardEvent, ReactNode } from "react";
import { labelStep, niceTicks } from "./analytics";
import type { Delta } from "./analytics";
import styles from "./charts.module.css";

export type Category = { key: string; label: string; title: string };
export type Series = { key: string; label: string; color: string; values: number[] };
type Format = (value: number | null) => string;

const H = 220;
const M = { top: 18, right: 12, bottom: 28, left: 48 };
const FALLBACK_WIDTH = 560;

/** Ширина контейнера в пикселях: график рисуется в ней, а не растягивается картинкой. */
function useWidth<T extends HTMLElement>() {
  const ref = useRef<T | null>(null);
  const [width, setWidth] = useState(FALLBACK_WIDTH);
  useEffect(() => {
    const node = ref.current;
    if (!node || typeof ResizeObserver === "undefined") return undefined;
    const observer = new ResizeObserver(([entry]) => {
      const next = Math.round(entry.contentRect.width);
      if (next > 0) setWidth(next);
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, []);
  return [ref, width] as const;
}

function roundedTop(x: number, y: number, w: number, h: number, r = 4): string {
  const rr = Math.max(0, Math.min(r, w / 2, h));
  return `M${x},${y + h}L${x},${y + rr}Q${x},${y} ${x + rr},${y}L${x + w - rr},${y}Q${x + w},${y} ${x + w},${y + rr}L${x + w},${y + h}Z`;
}

export function Legend({ items }: { items: { label: string; color: string }[] }) {
  if (items.length < 2) return null;
  return (
    <div className={styles.legend}>
      {items.map((item) => (
        <span key={item.label} className={styles.legendItem}>
          <span className={styles.legendBox} style={{ background: item.color }} aria-hidden="true" />
          {item.label}
        </span>
      ))}
    </div>
  );
}

function TableTwin({ title, categories, series, format }: {
  title: string; categories: Category[]; series: Series[]; format: Format;
}) {
  return (
    <table className={styles.srOnly}>
      <caption>{title}</caption>
      <thead>
        <tr><th scope="col">Интервал</th>{series.map((s) => <th key={s.key} scope="col">{s.label}</th>)}</tr>
      </thead>
      <tbody>
        {categories.map((c, i) => (
          <tr key={c.key}>
            <th scope="row">{c.title}</th>
            {series.map((s) => <td key={s.key}>{format(s.values[i] ?? 0)}</td>)}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

type ChartProps = {
  title: string;
  categories: Category[];
  series: Series[];
  format: Format;
  axisFormat?: Format;
  /** Опорная линия (бюджет, цель): пунктир с подписью. */
  reference?: { value: number; label: string };
  /** Ось счёта: деления только целые. */
  integerAxis?: boolean;
  /** Пустой период: вместо графика короткая строка. */
  empty?: ReactNode;
};

/** Столбцы, при нескольких сериях стопкой: часть целого за интервал. */
export function ColumnChart({ title, categories, series, format, axisFormat, reference, integerAxis = false, empty }: ChartProps) {
  const [plotRef, width] = useWidth<HTMLDivElement>();
  const [active, setActive] = useState<number | null>(null);
  const totals = categories.map((_, i) => series.reduce((sum, s) => sum + (s.values[i] ?? 0), 0));
  const nothing = totals.every((value) => value === 0);
  const ticks = niceTicks(Math.max(...totals, reference?.value ?? 0, 1), 4, integerAxis);
  const top = ticks[ticks.length - 1];
  const plotW = Math.max(width - M.left - M.right, 40);
  const plotH = H - M.top - M.bottom;
  const y = (v: number) => M.top + plotH - (v / top) * plotH;
  const band = plotW / Math.max(categories.length, 1);
  const bw = Math.max(2, Math.min(24, band * 0.6));
  // Шаг подписей по самой длинной подписи: около 6,6 px на знак при 12 px и зазор между подписями.
  const longest = Math.max(...categories.map((c) => c.label.length), 1);
  const step = labelStep(categories.length, plotW, longest * 6.6 + 10);
  const last = categories.length - 1;
  const center = (i: number) => M.left + band * i + band / 2;

  function onKey(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    const shift = event.key === "ArrowLeft" ? -1 : 1;
    setActive((current) => Math.min(last, Math.max(0, (current ?? last) + shift)));
  }

  return (
    <figure className={styles.chart}>
      <figcaption className={styles.chartTitle}>{title}</figcaption>
      {nothing && empty ? <p className={styles.chartEmpty}>{empty}</p> : (
        <>
          <Legend items={series.map((s) => ({ label: s.label, color: s.color }))} />
          <div ref={plotRef} className={styles.plot} tabIndex={0} onKeyDown={onKey}
            onFocus={() => setActive((current) => current ?? last)} onBlur={() => setActive(null)}
            aria-label={`${title}. Стрелки влево и вправо показывают значения по интервалам.`}>
            <svg width={width} height={H} viewBox={`0 0 ${width} ${H}`} aria-hidden="true">
              {ticks.map((t) => (
                <g key={t}>
                  <line x1={M.left} x2={width - M.right} y1={y(t)} y2={y(t)} className={t === 0 ? styles.axis : styles.grid} />
                  <text x={M.left - 8} y={y(t) + 4} textAnchor="end" className={styles.tick}>{(axisFormat ?? format)(t)}</text>
                </g>
              ))}
              {categories.map((c, i) => {
                const x = center(i) - bw / 2;
                let base = 0;
                let topIndex = -1;
                series.forEach((s, si) => { if ((s.values[i] ?? 0) > 0) topIndex = si; });
                const lastLabel = i === last && band < 64;
                return (
                  <g key={c.key} className={active === i ? styles.barActive : undefined}>
                    {series.map((s, si) => {
                      const v = s.values[i] ?? 0;
                      if (v <= 0) return null;
                      const y0 = y(base);
                      const y1 = y(base + v);
                      const gap = base > 0 ? 2 : 0;
                      base += v;
                      const h = Math.max(1, y0 - y1 - gap);
                      return si === topIndex
                        ? <path key={s.key} d={roundedTop(x, y0 - gap - h, bw, h)} fill={s.color} />
                        : <rect key={s.key} x={x} y={y0 - gap - h} width={bw} height={h} fill={s.color} />;
                    })}
                    {(last - i) % step === 0 && (
                      <text x={lastLabel ? M.left + band * (i + 1) : center(i)} y={H - 8}
                        textAnchor={lastLabel ? "end" : "middle"} className={styles.tick}>
                        {c.label}
                      </text>
                    )}
                    {i === last && totals[i] > 0 && (
                      <text x={center(i)} y={y(totals[i]) - 6} textAnchor={band < 64 ? "end" : "middle"}
                        className={styles.valueLabel}>
                        {format(totals[i])}
                      </text>
                    )}
                  </g>
                );
              })}
              {reference && reference.value > 0 && (() => {
                // У правого края стоит и подпись последнего столбца: если они рядом по высоте, подпись линии слева.
                const crowded = totals[last] > 0 && Math.abs(y(totals[last]) - y(reference.value)) < 18;
                return (
                  <g>
                    <line x1={M.left} x2={width - M.right} y1={y(reference.value)} y2={y(reference.value)}
                      className={styles.reference} />
                    <text x={crowded ? M.left + 4 : width - M.right - 2} y={y(reference.value) - 6}
                      textAnchor={crowded ? "start" : "end"} className={styles.referenceLabel}>
                      {reference.label}
                    </text>
                  </g>
                );
              })()}
              {categories.map((c, i) => (
                <rect key={c.key} x={M.left + band * i} y={M.top} width={band} height={plotH} fill="transparent"
                  onMouseEnter={() => setActive(i)} onMouseLeave={() => setActive(null)} />
              ))}
            </svg>
            {active != null && categories[active] && (
              <Tooltip x={center(active)} width={width} title={categories[active].title}
                rows={series.map((s) => ({ label: s.label, value: format(s.values[active] ?? 0), color: s.color }))}
                total={series.length > 1 ? format(totals[active]) : null} />
            )}
          </div>
          <TableTwin title={title} categories={categories} series={series} format={format} />
        </>
      )}
    </figure>
  );
}

function Tooltip({ x, width, title, rows, total }: {
  x: number; width: number; title: string; rows: { label: string; value: string; color: string }[]; total: string | null;
}) {
  // Справа от столбца, у правого края: слева от него; подсказка не уходит за край и не закрывает ось.
  const side = x > width * 0.6 ? { right: width - x + 14 } : { left: x + 14 };
  return (
    <div className={styles.tooltip} style={side} role="status">
      <span className={styles.tooltipTitle}>{title}</span>
      {rows.map((row) => (
        <span key={row.label} className={styles.tooltipRow}>
          <span className={styles.tooltipKey} style={{ background: row.color }} aria-hidden="true" />
          <b>{row.value}</b> {row.label}
        </span>
      ))}
      {total != null && <span className={styles.tooltipRow}><b>{total}</b> всего</span>}
    </div>
  );
}

export type BarRow = { key: string; label: string; value: number; note?: ReactNode };

/** Горизонтальные полосы: путь статьи, оценки, темы. Одна серия: один цвет. */
export function BarList({ rows, color, format, max }: { rows: BarRow[]; color: string; format: Format; max?: number }) {
  const top = max ?? Math.max(...rows.map((r) => r.value), 1);
  return (
    <ul className={styles.barList}>
      {rows.map((row) => (
        <li key={row.key} className={styles.barRow}>
          <span className={styles.barLabel} title={row.label}>{row.label}</span>
          <span className={styles.barTrack} aria-hidden="true">
            {row.value > 0 && <span className={styles.barFill} style={{ width: `${Math.max(1, (row.value / top) * 100)}%`, background: color }} />}
          </span>
          <span className={styles.barValue}>{format(row.value)}</span>
          {row.note != null && <span className={styles.barNote}>{row.note}</span>}
        </li>
      ))}
    </ul>
  );
}

/** Одна полоса «часть целого» (затраты): 2px зазор между частями, имена и суммы в легенде под ней. */
export function SegmentBar({ parts, format, label }: {
  parts: { label: string; value: number; color: string }[]; format: Format; label: string;
}) {
  const shown = parts.filter((part) => part.value > 0);
  const total = shown.reduce((sum, part) => sum + part.value, 0);
  if (!total) return null;
  return (
    <div className={styles.segmentWrap}>
      <div className={styles.segments} role="img"
        aria-label={`${label}: ${shown.map((part) => `${part.label} ${format(part.value)}`).join(", ")}`}>
        {shown.map((part) => (
          <span key={part.label} style={{ flexGrow: part.value / total, background: part.color }}
            title={`${part.label}: ${format(part.value)}`} />
        ))}
      </div>
      <div className={styles.legend}>
        {shown.map((part) => (
          <span key={part.label} className={styles.legendItem}>
            <span className={styles.legendBox} style={{ background: part.color }} aria-hidden="true" />
            {part.label} <b className={styles.legendValue}>{format(part.value)}</b>
          </span>
        ))}
      </div>
    </div>
  );
}

/** Тренд по интервалам периода: приглушённая линия, последняя точка акцентом. */
export function Sparkline({ values }: { values: number[] }) {
  if (values.length < 2 || values.every((value) => value === 0)) return null;
  const w = 96;
  const h = 28;
  const max = Math.max(...values, 1);
  const min = Math.min(...values, 0);
  const px = (i: number) => 2 + (i / (values.length - 1)) * (w - 4);
  const py = (v: number) => h - 3 - ((v - min) / (max - min || 1)) * (h - 6);
  const last = values.length - 1;
  return (
    <svg className={styles.spark} viewBox={`0 0 ${w} ${h}`} aria-hidden="true">
      <polyline points={values.map((v, i) => `${px(i)},${py(v)}`).join(" ")} fill="none"
        stroke="var(--viz-context-ink)" strokeWidth={1.5} strokeLinejoin="round" strokeLinecap="round" />
      <circle cx={px(last)} cy={py(values[last])} r={3} fill="var(--viz-s1)" stroke="var(--viz-surface)" strokeWidth={1.5} />
    </svg>
  );
}

/** Плитка показателя: подпись · значение · дельта к прошлому периоду · тренд. */
export function StatTile({ label, value, sub, change, base, spark }: {
  label: string;
  value: string;
  sub?: ReactNode;
  change?: Delta | null;
  base?: string;
  spark?: number[];
}) {
  return (
    <article className={styles.tile}>
      <span className={styles.tileLabel}>{label}</span>
      <span className={styles.tileValue}>{value}</span>
      {sub && <span className={styles.tileSub}>{sub}</span>}
      {(change !== undefined || spark) && (
        <span className={styles.tileFoot}>
          {change ? (
            <span className={styles[`delta_${change.tone}`]} title={base ? `Сравнение ${base}` : undefined}>
              <span aria-hidden="true">{change.arrow}</span> {change.text}
              {base && <span className={styles.srOnly}> {base}</span>}
            </span>
          ) : change === null ? <span className={styles.deltaBase}>не с чем сравнить</span> : <span />}
          {spark && <Sparkline values={spark} />}
        </span>
      )}
    </article>
  );
}
