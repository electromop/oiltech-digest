import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { IndustryEvent } from "../../api/industryEvents";
import { Toolbar } from "../feedbackJournal/Toolbar";
import { longRange } from "./dates";
import { answersFor, areaOf, frameOf, SHEETS, spot, type Frame } from "./geo";
import { Icon } from "./icons";
import { CAPTION, dotRadius, isBig, labelSize, layTowns, townsOf, type Look, type Town } from "./mapTowns";
import { useWidth } from "./measure";
import { cityOf, countEvents, countSignals, HOME, isHome, listed, PLACES, type Scope } from "./model";
import { CLOSEST, useMapView, type View } from "./useMapView";

// Карта целиком, с приближением. Любая область отвечает на наведение; подписан всегда город, число в круге всегда число
// мероприятий.

export const MAP_HEAD = 44;

type Props = {
  // Имя блока на странице: на большую карту переходит фокус.
  id?: string;
  scope: Scope;
  list: IndustryEvent[];
  // Высота вместе с шапкой, у маленькой карты без шапки.
  height: number;
  picked: string | null;
  onPick: (area: string | null) => void;
  lit: number[];
  onLit: (ids: number[]) => void;
  // compact: маленькая карта без подписей и кнопок. touch: телефон, вместо подсказки сразу выбор области. large: большой экран,
  // мелкий текст на ступень крупнее.
  compact?: boolean;
  touch?: boolean;
  large?: boolean;
  extra?: ReactNode;
  // Сколько мероприятий на карте России: для наведения на Россию на карте мира, нажатие открывает её карту.
  home?: number;
  onHome?: () => void;
};

export function AreaMap({ id, scope, list, height: full, picked, onPick, lit, onLit, compact = false, touch = false, large = false, extra,
  home = 0, onHome }: Props) {
  const [box, width] = useWidth<HTMLDivElement>(700);
  // Название, счёт и кнопки стоят над картой: на самой карте ничего не закрыто.
  const height = compact ? full : full - MAP_HEAD;
  const [over, setOver] = useState<{ area: string; x: number; y: number } | null>(null);
  // Ширина подписей верна только с загруженным шрифтом.
  const [ready, setReady] = useState(false);
  useEffect(() => { void document.fonts?.ready.then(() => setReady(true)); }, []);
  const sheet = SHEETS[scope];
  const frame = useMemo(() => (picked ? withTowns(frameOf(scope, picked), list.filter((e) => areaOf(e) === picked), scope) : null), [scope, picked, list]);
  const map = useMapView({ sheet, width, height, pad: compact ? 4 : 10, box, frozen: compact, frame, nearest: scope === "ru" ? 5 : 6 });
  const { view, base } = map;
  // Раскладка подписей дороже кадра: пока карту двигают, они едут готовыми, а раскладываются, когда карта встала.
  const calm = useRef(view);
  if (!map.moving) calm.current = view;
  const still = calm.current;
  const past = list.length > 0 && list.every((e) => e.past);
  const look: Look = { width, height, compact, touch, large, past, zoomed: still.k > 1.35, scope };
  const at = (town: Town, v: View) => ({ x: (town.u * base.scale + base.x) * v.k + v.x, y: (town.v * base.scale + base.y) * v.k + v.y });
  const towns = useMemo(() => townsOf(list, scope, base.scale * still.k), [list, scope, base.scale, still.k]);
  const layout = useMemo(() => layTowns(towns, (town) => at(town, still), look),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [towns, still, base, width, height, compact, touch, large, past, ready]);
  const { note } = layout;
  const laid = view === still ? layout.laid : layout.laid.map((p) => {
    const [from, to] = [at(p.town, still), at(p.town, view)];
    return { ...p, x: p.x + to.x - from.x, y: p.y + to.y - from.y };
  });

  const inArea = (area: string) => list.filter((e) => answersFor(area, areaOf(e)));
  const abroad = scope === "world";
  const named = new Set(list.map(areaOf));
  const has = (area: string) => [...named].some((name) => answersFor(area, name));
  const show = (area: string, x: number, y: number) => {
    setOver({ area, x, y });
    onLit(inArea(area).map((e) => e.id));
  };
  const hide = () => {
    setOver(null);
    onLit([]);
  };

  function pick(area: string) {
    if (map.dragged.current) return;
    if (abroad && area === HOME) {
      onHome?.();
      return;
    }
    const found = inArea(area);
    if (found.length) onPick(picked && answersFor(area, picked) ? null : areaOf(found[0]));
    else if (picked) onPick(null);
  }

  // «Плюс» на целой карте ведёт к городам, а не в середину листа: для России середина это пустая Сибирь.
  function closer() {
    if (view.k > 1 || !towns.length) {
      map.zoomAt(1.7);
      return;
    }
    const middle = (values: number[]) => [...values].sort((a, b) => a - b)[Math.floor(values.length / 2)];
    const at = towns.flatMap((town) => town.events.map(() => [town.u * base.scale + base.x, town.v * base.scale + base.y]));
    map.centreOn(middle(at.map((p) => p[0])), middle(at.map((p) => p[1])), 1.7);
  }

  const radius = dotRadius(look);
  const body = (
    <div ref={box} className={["cvMap", map.moving ? "cvMoving" : "", view.k > 1 ? "cvGrab" : ""].join(" ")}
      style={{ height, ["--cv-small" as string]: `${isBig(width) ? 14 : 12}px` }}
      onPointerDown={map.onPointerDown} onPointerUp={map.onPointerUp}
      onPointerMove={(event) => { map.onPointerMove(event); if (map.isDragging()) setOver(null); }}
      onPointerLeave={() => { map.onPointerUp(); hide(); }}
      onDoubleClick={compact ? undefined : (event) => {
        const r = event.currentTarget.getBoundingClientRect();
        map.zoomAt(2, event.clientX - r.left, event.clientY - r.top);
      }}>
      <svg width={width} height={height} role="img" aria-label={scope === "ru" ? "Карта России по регионам" : "Карта мира"}
        onClick={(event) => { if (event.target === event.currentTarget && picked && !map.dragged.current) onPick(null); }}>
        <g style={{ transform: `translate(${view.x + base.x * view.k}px, ${view.y + base.y * view.k}px) scale(${view.k * base.scale})` }}>
          {sheet.shapes.map((shape) => (
            <path key={shape.key} d={shape.d}
              className={["cvLand", has(shape.name) ? "cvLandOn" : "", abroad && shape.name === HOME ? "cvLandHome" : "",
                over?.area === shape.name ? "cvLandOver" : "", picked === shape.name ? "cvLandPicked" : ""].filter(Boolean).join(" ")}
              onPointerMove={compact || touch ? undefined : (event) => {
                if (map.isDragging()) return;
                const r = box.current!.getBoundingClientRect();
                show(shape.name, event.clientX - r.left, event.clientY - r.top);
              }}
              onPointerLeave={compact || touch ? undefined : hide} onClick={compact ? undefined : () => pick(shape.name)} />
          ))}
        </g>
      </svg>
      {compact ? laid.map((p) => (
        <i key={p.town.key} className={isHome(p.town.events[0]) ? "cvMini cvHome" : "cvMini cvAway"} style={{ transform: `translate(${p.x}px, ${p.y}px)` }} />
      )) : (
        <Toolbar label="Города на карте" className="cvSpots">
          {laid.map(({ town, x, y, lines, at: label }) => {
            const ids = town.events.map((e) => e.id);
            return (
              <button key={town.key} type="button" aria-pressed={picked === town.area}
                aria-label={`${town.names.join(", ")}, ${countEvents(ids.length)}: ${town.events.map((e) => e.name).join(", ")}`}
                className={["cvSpot", abroad ? "cvAway" : "cvHome", ids.some((id) => lit.includes(id)) ? "cvLit" : "",
                  picked && picked !== town.area ? "cvOff" : ""].filter(Boolean).join(" ")}
                style={{ transform: `translate(${x}px, ${y}px)`, fontSize: labelSize(look) }}
                onPointerMove={(event) => {
                  // Карту тянут, начав с подписи города: движение нужно карте.
                  if (map.isPressed()) return;
                  event.stopPropagation();
                  if (!touch) show(town.area, x + radius, y + radius);
                }}
                onFocus={touch ? undefined : () => show(town.area, x + radius, y + radius)} onBlur={hide}
                onClick={() => { if (!map.dragged.current) onPick(picked === town.area ? null : town.area); }}>
                {label && label.line && !label.hide ? (
                  <i className="cvLeader" style={{ width: label.line, transform: `rotate(${label.angle}rad) translateX(${radius}px)` }} />
                ) : null}
                <span className="cvDot" style={{ width: radius * 2, height: radius * 2 }}>{ids.length}</span>
                {label && !label.hide ? (
                  <span className={`cvLabel cvLabel-${label.side}`} style={{ transform: `translate(calc(${label.dx}px - 50%), calc(${label.dy}px - 50%))` }}>
                    <b>{listed(town.names)}</b>{lines.map((line) => <small key={line}>{line}</small>)}</span>
                ) : null}
              </button>
            );
          })}
        </Toolbar>
      )}
      {note && laid.length ? <p className="cvCaption" style={{ fontSize: large ? 14 : 12 }}>{CAPTION}</p> : null}
      {over && !map.moving ? (
        <AreaTip area={over.area} list={inArea(over.area)} home={abroad && over.area === HOME ? home : 0} x={over.x} y={over.y} width={width}
          height={height} />
      ) : null}
      {map.hint && !compact && view.k === 1 ? <p key={map.hint} className="cvHintWheel">Чтобы приблизить, держите ⌘ или Ctrl и крутите колесо</p> : null}
    </div>
  );
  if (compact) return body;
  const whole = view.k <= 1 && !picked;
  return (
    <section id={id} tabIndex={id ? -1 : undefined} className="cvMapCard" aria-label={`Карта, ${PLACES[scope]}`}>
      <header>
        <p className="cvTitle"><b>{picked ?? PLACES[scope]}</b><span>{countEvents(picked ? inArea(picked).length : list.length)}</span></p>
        <div className="cvZoom" role="group" aria-label="Приближение">
          {touch ? null : (
            <>
              <button type="button" aria-label="Приблизить" title="Приблизить, ещё можно щипком или колесом с ⌘ или Ctrl" disabled={view.k >= CLOSEST}
                onClick={closer}><Icon name="plus" /></button>
              <button type="button" aria-label="Отдалить" title="Отдалить" disabled={view.k <= 1} onClick={() => map.zoomAt(1 / 1.7)}><Icon name="minus" /></button>
            </>
          )}
          {touch && whole ? null : (
            <button type="button" aria-label="Показать целиком" disabled={whole} onClick={() => { if (picked) onPick(null); map.whole(); }}>
              <Icon name="whole" size={16} />целиком</button>
          )}
          {extra}
        </div>
      </header>
      {body}
    </section>
  );
}

// Рамка области вместе с её городами: приморский город может стоять за прореженным берегом.
function withTowns(frame: Frame | null, list: IndustryEvent[], scope: Scope): Frame | null {
  if (!frame) return null;
  const at = list.map((e) => spot(e, scope)).filter((p): p is [number, number] => p !== null);
  return { x0: Math.min(frame.x0, ...at.map((p) => p[0])), x1: Math.max(frame.x1, ...at.map((p) => p[0])),
    y0: Math.min(frame.y0, ...at.map((p) => p[1])), y1: Math.max(frame.y1, ...at.map((p) => p[1])) };
}

function AreaTip({ area, list, home, x, y, width, height }: { area: string; list: IndustryEvent[]; home: number; x: number; y: number;
  width: number; height: number }) {
  const right = x > width / 2;
  const low = y + 60 + list.length * 22 > height;
  return (
    <div className="cvTip" role="tooltip" style={{ ...(right ? { right: width - x + 14 } : { left: x + 14 }),
      ...(low ? { bottom: Math.max(8, height - y + 14) } : { top: y + 14 }) }}>
      <b>{area}</b>
      {home ? <p>{countEvents(home)} на карте России</p> : list.length ? (
        <ul>{list.map((e) => (
          <li key={e.id}><span>{longRange(e)}</span><b>{e.short}</b><em>{e.past ? countSignals(e.signals) : cityOf(e)}</em></li>
        ))}</ul>
      ) : <p>мероприятий нет</p>}
    </div>
  );
}
