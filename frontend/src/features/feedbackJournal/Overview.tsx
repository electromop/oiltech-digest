// Статистика раздела, одна на все три: крупное число, главная фраза, полоска и плашки, которые служат фильтром. Верхняя
// строка и плашки стоят на одних и тех же колонках, поэтому линии совпадают при любом их числе.

import type { CSSProperties, ReactNode } from "react";
import { Icon, type IconName } from "./icons";
import type { Tone } from "./Chip";
import { Toolbar } from "./Toolbar";

export type TileItem<Key extends string> = { key: Key; title: string; icon: IconName; tone: Tone; count: number };

// Колонок в сетке, сколько из них занимают число, фраза и полоска, сколько последняя плашка (пустых клеток не остаётся).
type Grid = [columns: number, number: number, lead: number, strip: number, last: number];
const WIDE: Record<number, Grid> = { 1: [3, 1, 1, 1, 3], 2: [3, 1, 1, 1, 2], 3: [3, 1, 1, 1, 1], 4: [4, 1, 2, 1, 1], 5: [5, 1, 3, 1, 1],
  6: [6, 1, 3, 2, 1], 7: [7, 2, 3, 2, 1], 8: [8, 2, 4, 2, 1] };
const TABLET: Record<number, Grid> = { 1: [3, 1, 2, 3, 3], 2: [3, 1, 2, 3, 2], 3: [3, 1, 2, 3, 1], 4: [4, 2, 2, 4, 1], 5: [5, 2, 3, 5, 1],
  6: [3, 1, 2, 3, 1], 7: [4, 1, 3, 4, 2], 8: [4, 1, 3, 4, 1] };

// На большом экране фраза помещается и в две колонки из пяти, место отдано полоске.
const HUGE: Record<number, Grid> = { ...WIDE, 5: [5, 1, 2, 2, 1] };

function gridStyle(size: number): CSSProperties {
  const [w, wa, wb, wc, wl] = WIDE[Math.min(8, Math.max(1, size))];
  const [, ha, hb, hc] = HUGE[Math.min(8, Math.max(1, size))];
  const [t, ta, tb, tc, tl] = TABLET[Math.min(8, Math.max(1, size))];
  return { "--w": w, "--wa": wa, "--wb": wb, "--wc": wc, "--wl": wl, "--ha": ha, "--hb": hb, "--hc": hc,
    "--t": t, "--ta": ta, "--tb": tb, "--tc": tc, "--tl": tl, "--pl": size % 2 ? 2 : 1 } as CSSProperties;
}

export function Overview<Key extends string>({ number, label, lead, note, strip, tiles, tilesLabel, value, onPick }: {
  number: number;
  label: string;
  lead: string;
  note: string;
  strip: ReactNode;
  tiles: Array<TileItem<Key>>;
  tilesLabel: string;
  value: Key | null;
  onPick: (key: Key | null) => void;
}) {
  return (
    <section className="ovPanel" aria-label="Статистика раздела" style={gridStyle(tiles.length)}>
      <div className="ovTop">
        <p className="ovBig"><b>{number}</b><span>{label}</span></p>
        <p className="ovLead"><b>{lead}</b><span>{note}</span></p>
        <div className="ovStrip">{strip}</div>
      </div>
      <Toolbar label={tilesLabel} className="ovTiles">
        {tiles.map((one) => (
          <button key={one.key} type="button" aria-pressed={value === one.key} className={`fdTone-${one.tone}`}
            disabled={!one.count && value !== one.key} onClick={() => onPick(value === one.key ? null : one.key)}>
            <b>{one.count}<Icon name={one.icon} size={18} /></b><span>{one.title}</span>
          </button>
        ))}
      </Toolbar>
    </section>
  );
}

// Доли одной полосой: из чего состоит неделя или список правил.
export function Shares({ title, parts }: { title: string; parts: Array<{ key: string; tone: Tone; count: number; dim?: boolean }> }) {
  return (
    <>
      <span>{title}</span>
      <div className="ovShares" aria-hidden="true">
        {parts.filter((one) => one.count).map((one) => (
          <i key={one.key} className={`fdTone-${one.tone}${one.dim ? " ovDim" : ""}`} style={{ flexGrow: one.count }} />
        ))}
      </div>
    </>
  );
}
