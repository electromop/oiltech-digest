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
  initDataUnsafe?: { start_param?: string; user?: { id: number; first_name?: string } };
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
};

declare global {
  interface Window {
    Telegram?: { WebApp?: TelegramWebApp };
  }
}

export function webApp(): TelegramWebApp | null {
  return typeof window !== "undefined" ? window.Telegram?.WebApp ?? null : null;
}

// Кабинет открыт внутри Telegram (на любой платформе, в том числе с пустыми данными запуска).
export function inTelegram(): boolean {
  const app = webApp();
  return Boolean(app && app.platform && app.platform !== "unknown");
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

// Шапка, фон и нижняя панель Telegram цветами платформы, а не темы Telegram.
export function paintTelegram(colors: { header: string; background: string; bottomBar: string }) {
  const app = webApp();
  if (!app || !inTelegram()) return;
  const hex = (value: string) => (/^#[0-9a-fA-F]{6}$/.test(value.trim()) ? value.trim() : null);
  if (supports("6.1")) {
    const header = hex(colors.header);
    const background = hex(colors.background);
    if (header) app.setHeaderColor?.(header);
    if (background) app.setBackgroundColor?.(background);
  }
  const bottom = hex(colors.bottomBar);
  if (bottom && supports("7.10")) app.setBottomBarColor?.(bottom);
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

// Подтверждение: в Telegram родное окно, в браузере своё (window.confirm как запасное).
export function confirmAction(message: string): Promise<boolean> {
  const app = webApp();
  if (app && inTelegram() && supports("6.2") && app.showConfirm) {
    return new Promise((resolve) => app.showConfirm?.(message, (ok) => resolve(Boolean(ok))));
  }
  return Promise.resolve(window.confirm(message));
}

// Скачивание: в Telegram системным окном по одноразовой ссылке, в браузере переходом по ней.
export function downloadFile(url: string, fileName: string): Promise<boolean> {
  const absolute = new URL(url, window.location.origin).toString();
  const app = webApp();
  if (app && inTelegram() && supports("8.0") && app.downloadFile) {
    return new Promise((resolve) => app.downloadFile?.({ url: absolute, file_name: fileName }, (accepted) => resolve(Boolean(accepted))));
  }
  window.location.assign(absolute);
  return Promise.resolve(true);
}

// «Отправить коллеге»: в Telegram окно выбора чата и инлайн-запрос боту; в браузере окно «поделиться» Telegram.
export function shareCard(signalId: number, title: string, botUsername: string | null | undefined): boolean {
  const app = webApp();
  if (app && inTelegram() && supports("6.7") && app.switchInlineQuery) {
    app.switchInlineQuery(`s${signalId}`, ["users", "groups"]);
    return true;
  }
  if (!botUsername) return false;
  const link = `https://t.me/${botUsername}?startapp=s${signalId}`;
  const share = `https://t.me/share/url?url=${encodeURIComponent(link)}&text=${encodeURIComponent(title)}`;
  window.open(share, "_blank", "noopener,noreferrer");
  return true;
}
