import { useEffect, useRef } from "react";

// Второе нажатие двойного. Первое успело открыть или закрыть окно либо сдвинуть строки, и под пальцем уже другая кнопка, а
// то и другой экран. Повтор в том же месте за полсекунды гасится, на что бы он ни пришёлся; нажатие в другом месте
// проходит сразу. own: кнопки, после которых повтор опасен.
const DOUBLE_PRESS_MS = 500;
const SAME_PLACE_PX = 32;

export function useDoublePress(own: (target: Node) => boolean) {
  const mine = useRef(own);
  mine.current = own;
  useEffect(() => {
    let last = { x: 0, y: 0, at: Number.NEGATIVE_INFINITY };
    const onClick = (event: MouseEvent) => {
      const at = performance.now();
      const again = at - last.at < DOUBLE_PRESS_MS && Math.hypot(event.clientX - last.x, event.clientY - last.y) < SAME_PLACE_PX;
      if (again) {
        event.preventDefault();
        event.stopPropagation();
      }
      if (again || mine.current(event.target as Node)) last = { x: event.clientX, y: event.clientY, at };
    };
    // До обработчиков страницы: погашенное нажатие не доходит ни до одного.
    document.addEventListener("click", onClick, true);
    return () => document.removeEventListener("click", onClick, true);
  }, []);
}
