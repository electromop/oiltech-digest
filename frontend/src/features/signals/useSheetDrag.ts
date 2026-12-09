import { useRef, useState, type TouchEvent } from "react";

// Лист снизу тянется вниз пальцем за полоску сверху: отпущенный дальше CLOSE_PX или быстрым движением закрывается,
// иначе встаёт на место. Тянется только вниз; клавиатура и чтение с экрана закрывают его кнопкой и Esc, как раньше.

const CLOSE_PX = 96;
const CLOSE_SPEED = 0.6; // пикселей в миллисекунду

export function useSheetDrag(onClose: () => void) {
  const start = useRef<{ y: number; at: number } | null>(null);
  const [offset, setOffset] = useState(0);

  function onTouchStart(event: TouchEvent) {
    start.current = { y: event.touches[0].clientY, at: Date.now() };
  }

  function onTouchMove(event: TouchEvent) {
    if (!start.current) return;
    setOffset(Math.max(0, event.touches[0].clientY - start.current.y));
  }

  function onTouchEnd() {
    if (!start.current) return;
    const speed = offset / Math.max(1, Date.now() - start.current.at);
    start.current = null;
    setOffset(0);
    if (offset > CLOSE_PX || speed > CLOSE_SPEED) onClose();
  }

  return {
    grabber: { onTouchStart, onTouchMove, onTouchEnd, onTouchCancel: onTouchEnd },
    dragging: offset > 0,
    style: offset > 0 ? { transform: `translateY(${offset}px)` } : undefined,
  };
}
