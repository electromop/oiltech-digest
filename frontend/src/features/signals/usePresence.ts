import { useEffect, useState } from "react";

// Элемент остаётся на экране на время анимации ухода (экран карточки, лист оценки); при «уменьшить движение» уходит
// сразу. Длительность ухода берётся из токена движения (tokens.css), а не числом в коде.

export function prefersReducedMotion(): boolean {
  return typeof window.matchMedia !== "function" || window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

function tokenMs(token: string): number {
  const value = getComputedStyle(document.documentElement).getPropertyValue(token).trim();
  const ms = value.endsWith("ms") ? Number.parseFloat(value) : Number.parseFloat(value) * 1000;
  return Number.isFinite(ms) ? ms : 0;
}

export function usePresence(open: boolean, exitToken: string): { mounted: boolean; leaving: boolean } {
  const [mounted, setMounted] = useState(open);
  useEffect(() => {
    if (open) {
      setMounted(true);
      return undefined;
    }
    const exit = prefersReducedMotion() ? 0 : tokenMs(exitToken);
    if (!exit) {
      setMounted(false);
      return undefined;
    }
    const timer = window.setTimeout(() => setMounted(false), exit);
    return () => window.clearTimeout(timer);
  }, [open, exitToken]);
  return { mounted: open || mounted, leaving: !open && mounted };
}
