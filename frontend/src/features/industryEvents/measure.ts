import { useLayoutEffect, useRef, useState } from "react";

// Ширина блока и текста: карта, лента и плашки раскладываются по настоящим размерам, а не по порогам экрана.

// До замера берётся ширина обычного окна: первый кадр не пустой, а замер приходит до его показа.
const USUAL_WIDTH = 1120;

export function useWidth<T extends HTMLElement>(usual = USUAL_WIDTH) {
  const ref = useRef<T>(null);
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    const box = ref.current;
    if (!box) return undefined;
    setWidth(box.clientWidth);
    if (typeof ResizeObserver === "undefined") return undefined;
    const observer = new ResizeObserver(([entry]) => setWidth(Math.round(entry.contentRect.width)));
    observer.observe(box);
    return () => observer.disconnect();
  }, []);
  return [ref, width || usual] as const;
}

let pen: CanvasRenderingContext2D | null | undefined;

export function textWidth(text: string, size: number, bold = false): number {
  if (pen === undefined) pen = document.createElement("canvas").getContext?.("2d") ?? null;
  if (!pen) return text.length * size * 0.56;
  pen.font = `${bold ? 700 : 400} ${size}px "Brand Sans", "Helvetica Neue", Arial, sans-serif`;
  // Разрядка текста интерфейса: 0,0115 кегля на знак.
  return pen.measureText(text).width + text.length * size * 0.0115;
}

// Прокрутка к строке или месяцу; без движения, если человек его отключил. focus: туда же переходит и фокус, иначе с
// клавиатуры следующий шаг вернул бы страницу обратно.
export function scrollToElement(id: string, block: ScrollLogicalPosition, focus = false) {
  const still = typeof window.matchMedia !== "function" || window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  // Строка появляется после перерисовки раскрытого месяца.
  window.setTimeout(() => {
    const element = document.getElementById(id);
    element?.scrollIntoView?.({ block, behavior: still ? "auto" : "smooth" });
    if (focus) element?.focus({ preventScroll: true });
  }, 90);
}

// Нажатая кнопка ушла вместе со своим блоком: фокус переходит на замену, а не в начало страницы.
export function keepFocus(id: string) {
  window.setTimeout(() => {
    if (!document.activeElement || document.activeElement === document.body) document.getElementById(id)?.focus({ preventScroll: true });
  }, 0);
}
