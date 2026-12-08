import type { ThemePreference } from "../api/types";
import { lowPerformance, paintTelegram, telegramScheme } from "../telegram/webApp";

// Тема интерфейса: выбор человека («как в системе», светлая, тёмная), «как в системе» в Telegram значит тема Telegram,
// в браузере тема устройства. Ставится атрибутом data-theme на <html> до первой отрисовки (последний выбор хранит
// браузер, на сервере он в учётке). Смена темы без переходов цвета: класс theme-swap на два кадра.

const STORAGE_KEY = "oiltech-theme";
const PREFERENCES: ThemePreference[] = ["system", "light", "dark"];

export function storedPreference(): ThemePreference {
  try {
    const value = window.localStorage.getItem(STORAGE_KEY);
    return PREFERENCES.includes(value as ThemePreference) ? (value as ThemePreference) : "system";
  } catch {
    return "system";
  }
}

function systemDark(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(prefers-color-scheme: dark)").matches;
}

export function resolveTheme(preference: ThemePreference): "light" | "dark" {
  if (preference === "light" || preference === "dark") return preference;
  const telegram = telegramScheme();
  if (telegram) return telegram;
  return systemDark() ? "dark" : "light";
}

function cssValue(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

export function applyTheme(preference: ThemePreference = storedPreference()): "light" | "dark" {
  const theme = resolveTheme(preference);
  const root = document.documentElement;
  try {
    window.localStorage.setItem(STORAGE_KEY, preference);
  } catch {
    // хранилище закрыто (приватное окно): тема всё равно ставится, только не запоминается
  }
  if (root.dataset.theme !== theme) {
    root.classList.add("theme-swap");
    root.dataset.theme = theme;
    window.requestAnimationFrame(() => window.requestAnimationFrame(() => root.classList.remove("theme-swap")));
  }
  paintTelegram({
    header: cssValue("--ot-shell-bg"),
    background: cssValue("--ot-background"),
    bottomBar: cssValue("--ot-layer-01"),
  });
  return theme;
}

// Движение выключено: «уменьшить движение» в системе (base.css) или слабый Android в Telegram.
export function applyMotion() {
  document.documentElement.classList.toggle("reduce-motion", lowPerformance());
}

// Тема устройства сменилась, а выбор «как в системе»: перекрасить.
export function watchSystemTheme(onChange: () => void): () => void {
  if (typeof window.matchMedia !== "function") return () => undefined;
  const query = window.matchMedia("(prefers-color-scheme: dark)");
  query.addEventListener?.("change", onChange);
  return () => query.removeEventListener?.("change", onChange);
}
