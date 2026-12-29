import { useEffect, useRef, useState } from "react";

// Кнопка «Показать ещё» пропадает вместе с фокусом: он переходит на первое из открывшегося.
export function useRevealed<Box extends HTMLElement>(selector: string) {
  const box = useRef<Box>(null);
  const [first, setFirst] = useState<number | null>(null);
  useEffect(() => {
    if (first === null) return;
    box.current?.querySelectorAll<HTMLElement>(selector)[first]?.focus();
    setFirst(null);
  }, [first, selector]);
  return { box, focusFrom: setFirst };
}
