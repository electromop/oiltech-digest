import { useEffect, useMemo, useRef, useState, type PointerEvent as Pointer, type RefObject } from "react";
import type { Frame, Sheet } from "./geo";

// Приближение и перетаскивание карты. k = 1: карта целиком, посередине своего места.

export type View = { k: number; x: number; y: number };
const WHOLE: View = { k: 1, x: 0, y: 0 };
export const CLOSEST = 9;
const DRAG_FROM = 5;

type Options = { sheet: Sheet; width: number; height: number; pad: number; box: RefObject<HTMLDivElement>; frozen: boolean;
  // Выбранная область и насколько близко к ней подходить; ничего не выбрано: карта целиком.
  frame: Frame | null; nearest: number };

export function useMapView({ sheet, width, height, pad, box, frozen, frame, nearest }: Options) {
  const [view, setView] = useState<View>(WHOLE);
  const [moving, setMoving] = useState(false);
  // Счёт прокруток без ⌘: подсказка, как приблизить.
  const [hint, setHint] = useState(0);
  const drag = useRef<{ x: number; y: number; view: View; far: boolean } | null>(null);
  const dragged = useRef(false);
  // Через сколько после последнего поворота колеса карта считается вставшей. Перерисовка этот счёт не сбивает.
  const calming = useRef(0);
  useEffect(() => () => window.clearTimeout(calming.current), []);
  const base = useMemo(() => {
    const scale = Math.max(0.001, Math.min((width - pad * 2) / sheet.width, (height - pad * 2) / sheet.height));
    return { scale, x: (width - sheet.width * scale) / 2, y: (height - sheet.height * scale) / 2 };
  }, [width, height, sheet, pad]);

  // Лист не уходит с экрана дальше своего края.
  function held(v: View): View {
    const k = Math.min(CLOSEST, Math.max(1, v.k));
    if (k === 1) return WHOLE;
    const limit = (at: number, from: number, size: number, room: number) => {
      const low = room - (from + size) * k - pad;
      const high = -from * k + pad;
      return low > high ? (low + high) / 2 : Math.min(high, Math.max(low, at));
    };
    return { k, x: limit(v.x, base.x, sheet.width * base.scale, width), y: limit(v.y, base.y, sheet.height * base.scale, height) };
  }

  const zoomAt = (factor: number, px = width / 2, py = height / 2) => setView((v) => {
    const k = Math.min(CLOSEST, Math.max(1, v.k * factor));
    return held({ k, x: px - ((px - v.x) * k) / v.k, y: py - ((py - v.y) * k) / v.k });
  });
  const centreOn = (px: number, py: number, k: number) => setView(held({ k, x: width / 2 - px * k, y: height / 2 - py * k }));

  useEffect(() => {
    if (!frame) {
      setView(WHOLE);
      return;
    }
    const near = 0.5 * Math.min(width / ((frame.x1 - frame.x0) * base.scale + 1), height / ((frame.y1 - frame.y0) * base.scale + 1));
    centreOn(((frame.x0 + frame.x1) / 2) * base.scale + base.x, ((frame.y0 + frame.y1) / 2) * base.scale + base.y,
      Math.min(nearest, Math.max(1.2, near)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [frame, width, height]);

  // Щипок и колесо с ⌘ или Ctrl приближают, обычная прокрутка листает страницу.
  useEffect(() => {
    const element = box.current;
    if (!element || frozen) return undefined;
    const onWheel = (event: WheelEvent) => {
      if (!event.ctrlKey && !event.metaKey) {
        if (hint < 2 && Math.abs(event.deltaY) > 30) setHint((n) => n + 1);
        return;
      }
      event.preventDefault();
      const r = element.getBoundingClientRect();
      setMoving(true);
      window.clearTimeout(calming.current);
      calming.current = window.setTimeout(() => setMoving(false), 160);
      zoomAt(Math.exp(-Math.max(-60, Math.min(60, event.deltaY)) * 0.012), event.clientX - r.left, event.clientY - r.top);
    };
    element.addEventListener("wheel", onWheel, { passive: false });
    return () => element.removeEventListener("wheel", onWheel);
  });

  const release = () => {
    const far = Boolean(drag.current?.far);
    drag.current = null;
    setMoving(false);
    dragged.current = far;
    // Нажатие, которым закончилось перетаскивание, область не выбирает.
    if (far) window.setTimeout(() => { dragged.current = false; }, 0);
  };

  return {
    view, base, moving, hint, zoomAt, centreOn, dragged,
    whole: () => setView(WHOLE),
    // Кнопка мыши нажата на карте и карту уже тянут.
    isPressed: () => drag.current !== null,
    isDragging: () => Boolean(drag.current?.far),
    onPointerDown(event: Pointer) {
      if (!frozen && view.k > 1 && !event.button) drag.current = { x: event.clientX, y: event.clientY, view, far: false };
    },
    onPointerMove(event: Pointer) {
      const from = drag.current;
      if (!from) return;
      const dx = event.clientX - from.x;
      const dy = event.clientY - from.y;
      if (!from.far && Math.hypot(dx, dy) < DRAG_FROM) return;
      from.far = true;
      setMoving(true);
      setView(held({ k: from.view.k, x: from.view.x + dx, y: from.view.y + dy }));
    },
    onPointerUp: release,
  };
}
