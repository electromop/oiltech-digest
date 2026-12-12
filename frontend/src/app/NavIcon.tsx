import { forwardRef, useImperativeHandle, useRef } from "react";
import { ScreenIcon } from "./icons";
import type { ScreenId } from "./screens";

// Значок пункта бокового меню с командой «проиграть»: движение в motion.css по классу iconPlay у обёртки. Проигрывает
// App при нажатии на раздел, и при повторном нажатии на открытый тоже.

export type NavIconHandle = { play: () => void };

export const NavIcon = forwardRef<NavIconHandle, { screenId: ScreenId }>(({ screenId }, ref) => {
  const wrap = useRef<HTMLSpanElement>(null);
  useImperativeHandle(ref, () => ({
    play() {
      const node = wrap.current;
      if (!node) return;
      // Снять и поставить класс заново: анимация начинается сначала и при повторном нажатии.
      node.classList.remove("iconPlay");
      void node.offsetWidth;
      node.classList.add("iconPlay");
    },
  }), []);
  return (
    <span ref={wrap} className="navIconWrap">
      <ScreenIcon screenId={screenId} />
    </span>
  );
});

NavIcon.displayName = "NavIcon";
