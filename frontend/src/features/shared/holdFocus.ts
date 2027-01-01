import type { KeyboardEvent } from "react";

// Окно во весь экран: клавиша Tab ходит по его кнопкам и полям кругом и не уходит на страницу под ним.

export const FOCUSABLE = "a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled])";

export function holdFocus(event: KeyboardEvent, scope: HTMLElement | null) {
  if (event.key !== "Tab" || !scope) return;
  const items = [...scope.querySelectorAll<HTMLElement>(FOCUSABLE)];
  if (!items.length) return;
  const first = items[0];
  const last = items[items.length - 1];
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first.focus();
  } else if (!scope.contains(document.activeElement)) {
    event.preventDefault();
    first.focus();
  }
}
