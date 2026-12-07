import { useEffect, useState } from "react";

// Узкий экран (телефон): карточка открывается своим экраном, а не в строке. Граница та же, что у раскладки экранов.
export const NARROW_QUERY = "(max-width: 720px)";

export function useNarrowScreen(): boolean {
  const [narrow, setNarrow] = useState(() => typeof window.matchMedia === "function" && window.matchMedia(NARROW_QUERY).matches);
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const query = window.matchMedia(NARROW_QUERY);
    const update = () => setNarrow(query.matches);
    update();
    query.addEventListener?.("change", update);
    return () => query.removeEventListener?.("change", update);
  }, []);
  return narrow;
}
