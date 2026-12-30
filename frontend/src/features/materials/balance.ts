import { useEffect, useLayoutEffect, useRef, useState } from "react";

// Текст и сведения о материале стоят рядом. Чтобы столбцы кончались почти вровень, часть разделов переходит из сведений
// под текст: строка там длиннее, и раздел занимает примерно 0,6 прежней высоты. Белое место под текстом заметнее
// серого под сведениями, поэтому его цена вдвое больше.
const UNDER = 0.6;

// Какие разделы поставить под текст: номера по порядку. text и path: высоты текста и пути, loose: разделов сбоку.
export function sectionsUnder(text: number, path: number, loose: number[]): number[] {
  let best: { cost: number; under: number[] } | null = null;
  for (let mask = 0; mask < 2 ** loose.length; mask += 1) {
    const under = loose.map((_, index) => index).filter((index) => mask & (1 << index));
    const height = (indexes: number[]) => indexes.reduce((sum, index) => sum + loose[index], 0);
    const moved = height(under);
    const empty = path + height(loose.map((_, index) => index)) - moved - (text + moved * UNDER);
    const cost = empty > 0 ? empty * 2 : -empty;
    if (!best || cost < best.cost) best = { cost, under };
  }
  return best!.under;
}

// Разделы под текстом сейчас. Высоты меряются, только пока все разделы стоят сбоку (under пуст, null): под текстом у
// раздела другая высота, и пересчёт от неё давал бы другую раскладку на тех же данных. Новая ширина или догрузившийся
// шрифт возвращают разделы вбок и меряют заново, всё до отрисовки.
export function useSectionsUnder() {
  const box = useRef<HTMLDivElement>(null);
  const width = useRef(0);
  const [under, setUnder] = useState<number[] | null>(null);
  useLayoutEffect(() => {
    const root = box.current;
    const [main, side] = [root?.querySelector(".mlMain"), root?.querySelector(".mlSide")];
    if (under || !root || !main || !side) return;
    const beside = side.getBoundingClientRect().left >= main.getBoundingClientRect().right;
    const [path, ...loose] = [...side.querySelectorAll("section")].map((one) => one.offsetHeight);
    width.current = root.offsetWidth;
    setUnder(beside ? sectionsUnder(main.querySelector<HTMLElement>(".mlText")?.offsetHeight ?? 0, path, loose) : []);
  }, [under]);
  useEffect(() => {
    const root = box.current;
    if (!root) return;
    let gone = false;
    if (document.fonts?.status === "loading") void document.fonts.ready.then(() => { if (!gone) setUnder(null); });
    const watch = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(() => {
      if (Math.abs(root.offsetWidth - width.current) >= 1) setUnder(null);
    });
    watch?.observe(root);
    return () => {
      gone = true;
      watch?.disconnect();
    };
  }, []);
  return [box, under ?? []] as const;
}
