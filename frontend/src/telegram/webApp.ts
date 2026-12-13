import { askConfirm, type ConfirmWording } from "../features/shared/confirm";

// Мини-приложение Telegram: объект Telegram.WebApp из библиотеки Telegram (своя закреплённая копия с домена платформы,
// /vendor/telegram-web-app.js). Вне Telegram объекта нет или его платформа «unknown»: кабинет работает в браузере
// телефона со своими кнопками. Методы зовутся, только если версия Bot API в приложении человека их знает.

type BottomButtonParams = {
  text?: string;
  is_visible?: boolean;
  is_active?: boolean;
  color?: string;
  text_color?: string;
};

export type TelegramBottomButton = {
  isVisible: boolean;
  setParams: (params: BottomButtonParams) => void;
  onClick: (handler: () => void) => void;
  offClick: (handler: () => void) => void;
  show: () => void;
  hide: () => void;
  showProgress: (leaveActive?: boolean) => void;
  hideProgress: () => void;
};

type SimpleButton = {
  show: () => void;
  hide: () => void;
  onClick: (handler: () => void) => void;
  offClick: (handler: () => void) => void;
};

export type TelegramWebApp = {
  initData: string;
  // auth_date библиотека Telegram отдаёт строкой (разбирает данные запуска как адресную строку).
  initDataUnsafe?: {
    start_param?: string;
    auth_date?: string | number;
    user?: { id: number; first_name?: string; allows_write_to_pm?: boolean };
  };
  version: string;
  platform: string;
  colorScheme: "light" | "dark";
  isVersionAtLeast: (version: string) => boolean;
  ready: () => void;
  expand: () => void;
  disableVerticalSwipes?: () => void;
  setHeaderColor?: (color: string) => void;
  setBackgroundColor?: (color: string) => void;
  setBottomBarColor?: (color: string) => void;
  onEvent: (event: string, handler: (...args: unknown[]) => void) => void;
  offEvent: (event: string, handler: (...args: unknown[]) => void) => void;
  BackButton?: SimpleButton;
  SettingsButton?: SimpleButton;
  MainButton?: TelegramBottomButton;
  SecondaryButton?: TelegramBottomButton;
  HapticFeedback?: {
    impactOccurred: (style: "light" | "medium" | "heavy" | "rigid" | "soft") => void;
    notificationOccurred: (type: "error" | "success" | "warning") => void;
    selectionChanged: () => void;
  };
  showConfirm?: (message: string, callback: (ok: boolean) => void) => void;
  switchInlineQuery?: (query: string, chatTypes?: string[]) => void;
  downloadFile?: (params: { url: string; file_name: string }, callback?: (accepted: boolean) => void) => void;
  openTelegramLink?: (url: string) => void;
  requestWriteAccess?: (callback?: (allowed: boolean) => void) => void;
  openLink?: (url: string) => void;
  close?: () => void;
};

declare global {
  interface Window {
    Telegram?: { WebApp?: TelegramWebApp };
    TelegramWebviewProxy?: { postEvent: (eventType: string, eventData: string) => void };
  }
}

export function webApp(): TelegramWebApp | null {
  return typeof window !== "undefined" ? window.Telegram?.WebApp ?? null : null;
}

// Страница правда открыта в Telegram: мост приложения Telegram (телефон, компьютер) или рамка веб-версии Telegram.
// Данные запуска из адреса страницы библиотека Telegram берёт в любом браузере, поэтому её платформы мало: ссылка на
// платформу с чужими данными запуска в адресе не должна делать из обычного браузера «кабинет в Telegram».
function genuineTelegram(): boolean {
  if (typeof window === "undefined") return false;
  if (window.TelegramWebviewProxy !== undefined) return true;
  const external = (window as Window & { external?: { notify?: unknown } }).external;
  if (external && typeof external.notify === "function") return true;
  if (window.parent === window) return false;
  const ancestors = window.location.ancestorOrigins;
  const parent = ancestors && ancestors.length ? ancestors[0] : document.referrer;
  return /^https:\/\/web\.telegram\.org(\/|$)/.test(parent ?? "");
}

// Кабинет открыт внутри Telegram (на любой платформе, в том числе с пустыми данными запуска).
export function inTelegram(): boolean {
  const app = webApp();
  return Boolean(app && app.platform && app.platform !== "unknown" && genuineTelegram());
}

// Сколько секунд назад Telegram подписал данные запуска; не знаем: null. Время подписи приходит строкой.
export function launchAgeSeconds(now = Date.now()): number | null {
  const signed = Number(webApp()?.initDataUnsafe?.auth_date);
  return Number.isFinite(signed) && signed > 0 ? Math.max(0, now / 1000 - signed) : null;
}

// Сайт платформы из кабинета Telegram: внешним браузером (в Telegram), иначе новой вкладкой.
export function openPlatform(url: string) {
  const app = webApp();
  if (app && inTelegram() && app.openLink) {
    app.openLink(url);
    return;
  }
  window.open(url, "_blank", "noopener,noreferrer");
}

// Закрыть мини-приложение (чтобы Telegram открыл его заново со свежими данными запуска).
export function closeCabinet() {
  const app = webApp();
  if (app && inTelegram()) app.close?.();
}

function supports(version: string): boolean {
  const app = webApp();
  try {
    return Boolean(app?.isVersionAtLeast?.(version));
  } catch {
    return false;
  }
}

export function launchData(): string {
  return inTelegram() ? webApp()?.initData ?? "" : "";
}

// Параметр запуска: «s123» (карточка), «unrated», «materials», «mine», «issues»; данных он не несёт.
export function startParam(): string | null {
  const fromData = webApp()?.initDataUnsafe?.start_param;
  const fromUrl = typeof window !== "undefined" ? new URLSearchParams(window.location.search).get("tgWebAppStartParam") : null;
  const value = fromData || fromUrl || "";
  return /^[A-Za-z0-9_-]{1,64}$/.test(value) ? value : null;
}

export function telegramScheme(): "light" | "dark" | null {
  return inTelegram() ? webApp()?.colorScheme ?? null : null;
}

// Слабый Android (класс производительности LOW в строке агента Telegram): движение выключается, как при «уменьшить
// движение».
export function lowPerformance(userAgent = typeof navigator !== "undefined" ? navigator.userAgent : ""): boolean {
  return /Telegram-Android\/\S+ \([^)]*;\s*LOW\)/.test(userAgent);
}

// Старт в Telegram: показать приложение, развернуть, выключить жест сворачивания (у кабинета списки и формы) и следить
// за сменой темы Telegram.
export function setupTelegram(onTheme: () => void): () => void {
  const app = webApp();
  if (!app || !inTelegram()) return () => undefined;
  app.ready();
  app.expand();
  if (supports("7.7")) app.disableVerticalSwipes?.();
  const handler = () => onTheme();
  app.onEvent("themeChanged", handler);
  return () => app.offEvent("themeChanged", handler);
}

// Шапка, фон и нижняя панель Telegram цветами платформы, а не темы Telegram. Цвет шапки числом Telegram берёт с 6.9
// (раньше только ключи темы), фон с 6.1, нижнюю панель с 7.10; отказ клиента не роняет запуск.
export function paintTelegram(colors: { header: string; background: string; bottomBar: string }) {
  const app = webApp();
  if (!app || !inTelegram()) return;
  const hex = (value: string) => (/^#[0-9a-fA-F]{6}$/.test(value.trim()) ? value.trim() : null);
  const paint = (version: string, color: string | null, apply?: (value: string) => void) => {
    if (!color || !apply || !supports(version)) return;
    try {
      apply(color);
    } catch {
      // старый клиент не принял цвет: остаётся цвет Telegram
    }
  };
  paint("6.9", hex(colors.header), app.setHeaderColor);
  paint("6.1", hex(colors.background), app.setBackgroundColor);
  paint("7.10", hex(colors.bottomBar), app.setBottomBarColor);
}

// Тактильный отклик Telegram: выбор вкладки и фильтра, отметки, успех и ошибка сохранения.
export const haptic = {
  selection() {
    if (inTelegram() && supports("6.1")) webApp()?.HapticFeedback?.selectionChanged();
  },
  impact() {
    if (inTelegram() && supports("6.1")) webApp()?.HapticFeedback?.impactOccurred("light");
  },
  success() {
    if (inTelegram() && supports("6.1")) webApp()?.HapticFeedback?.notificationOccurred("success");
  },
  error() {
    if (inTelegram() && supports("6.1")) webApp()?.HapticFeedback?.notificationOccurred("error");
  },
};

// Подтверждение: в Telegram родное окно, в браузере окно платформы (askConfirm).
export function confirmAction(message: string, wording: ConfirmWording): Promise<boolean> {
  const app = webApp();
  if (app && inTelegram() && supports("6.2") && app.showConfirm) {
    return new Promise((resolve) => app.showConfirm?.(message, (ok) => resolve(Boolean(ok))));
  }
  return askConfirm(message, wording);
}

// Ошибки библиотеки Telegram при скачивании приходят кодом по-английски: человеку свой текст.
const DOWNLOAD_ERRORS: Record<string, string> = {
  WebAppDownloadFilePopupOpened: "Окно скачивания уже открыто: закончите скачивание в нём.",
};

// Скачивание: в Telegram системным окном по одноразовой ссылке (false: человек отказался в окне), в браузере
// переходом по ней.
export function downloadFile(url: string, fileName: string): Promise<boolean> {
  const absolute = new URL(url, window.location.origin).toString();
  const app = webApp();
  if (app && inTelegram() && supports("8.0") && app.downloadFile) {
    return new Promise((resolve, reject) => {
      try {
        app.downloadFile?.({ url: absolute, file_name: fileName }, (accepted) => resolve(Boolean(accepted)));
      } catch (error) {
        const code = error instanceof Error ? error.message : "";
        reject(new Error(DOWNLOAD_ERRORS[code] ?? "Telegram не смог начать скачивание. Попробуйте ещё раз."));
      }
    });
  }
  window.location.assign(absolute);
  return Promise.resolve(true);
}

// «Отправить коллеге»: в Telegram окно выбора чата и инлайн-запрос боту; в браузере окно «поделиться» Telegram.
export function shareCard(signalId: number, title: string, botUsername: string | null | undefined): boolean {
  const app = webApp();
  if (app && inTelegram() && supports("6.7") && app.switchInlineQuery) {
    try {
      app.switchInlineQuery(`s${signalId}`, ["users", "groups"]);
      return true;
    } catch {
      // инлайн-режим бота выключен: окно «Поделиться» Telegram со ссылкой в кабинет
    }
  }
  if (!botUsername) return false;
  const link = `https://t.me/${botUsername}?startapp=s${signalId}`;
  const share = `https://t.me/share/url?url=${encodeURIComponent(link)}&text=${encodeURIComponent(title)}`;
  if (app && inTelegram() && app.openTelegramLink) app.openTelegramLink(share);
  else window.open(share, "_blank", "noopener,noreferrer");
  return true;
}

// Может ли бот писать человеку в личный чат: в Telegram по данным запуска, вне Telegram неизвестно (null).
export function botMayWrite(): boolean | null {
  if (!inTelegram()) return null;
  return webApp()?.initDataUnsafe?.user?.allows_write_to_pm === true;
}

// Разрешение писать в личный чат родным окном Telegram; старый клиент без окна или отказ: false.
export function askWriteAccess(): Promise<boolean> {
  const app = webApp();
  if (!app || !inTelegram() || !app.requestWriteAccess) return Promise.resolve(false);
  return new Promise((resolve) => {
    try {
      app.requestWriteAccess?.((allowed) => resolve(Boolean(allowed)));
    } catch {
      resolve(false);
    }
  });
}

// Ссылка Telegram (канал, бот): в Telegram открывается внутри Telegram, иначе новой вкладкой.
export function openInTelegram(url: string) {
  const app = webApp();
  if (app && inTelegram() && app.openTelegramLink) {
    app.openTelegramLink(url);
    return;
  }
  window.open(url, "_blank", "noopener,noreferrer");
}
