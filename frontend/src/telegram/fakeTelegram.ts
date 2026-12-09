import { vi } from "vitest";
import type { TelegramWebApp } from "./webApp";

// Подставной Telegram.WebApp и мост приложения Telegram для тестов экранов: кнопки запоминают текст, видимость и
// обработчики, нажатие кнопки зовёт обработчики, как Telegram. Версия Bot API 10.4, платформа iOS, светлая тема.

export type FakeButton = {
  text: string;
  visible: boolean;
  active: boolean;
  progress: boolean;
  handlers: Set<() => void>;
  click: () => void;
};

function versionAtLeast(current: string, wanted: string): boolean {
  const a = current.split(".").map(Number);
  const b = wanted.split(".").map(Number);
  for (let i = 0; i < Math.max(a.length, b.length); i += 1) {
    if ((a[i] ?? 0) !== (b[i] ?? 0)) return (a[i] ?? 0) > (b[i] ?? 0);
  }
  return true;
}

function bottomButton() {
  const state: FakeButton = {
    text: "", visible: false, active: true, progress: false, handlers: new Set(),
    click: () => state.handlers.forEach((handler) => handler()),
  };
  const api = {
    get isVisible() {
      return state.visible;
    },
    setParams: vi.fn((params: { text?: string; is_visible?: boolean; is_active?: boolean }) => {
      if (params.text !== undefined) state.text = params.text;
      if (params.is_visible !== undefined) state.visible = params.is_visible;
      if (params.is_active !== undefined) state.active = params.is_active;
    }),
    onClick: vi.fn((handler: () => void) => state.handlers.add(handler)),
    offClick: vi.fn((handler: () => void) => state.handlers.delete(handler)),
    show: vi.fn(() => {
      state.visible = true;
    }),
    hide: vi.fn(() => {
      state.visible = false;
    }),
    showProgress: vi.fn(() => {
      state.progress = true;
    }),
    hideProgress: vi.fn(() => {
      state.progress = false;
    }),
  };
  return { state, api };
}

export type FakeTelegram = {
  app: TelegramWebApp;
  main: FakeButton;
  secondary: FakeButton;
  back: FakeButton;
  settings: FakeButton;
  emit: (event: string) => void;
};

export function installTelegram(overrides: Partial<TelegramWebApp> = {}): FakeTelegram {
  const events = new Map<string, Set<(...args: unknown[]) => void>>();
  const main = bottomButton();
  const secondary = bottomButton();
  const back = bottomButton();
  const settings = bottomButton();
  const app: TelegramWebApp = {
    initData: "auth_date=1765200000&user=%7B%22id%22%3A4242%7D&signature=abc&hash=0",
    initDataUnsafe: { user: { id: 4242 } },
    version: "10.4",
    platform: "ios",
    colorScheme: "light",
    isVersionAtLeast: (version: string) => versionAtLeast(app.version, version),
    ready: vi.fn(),
    expand: vi.fn(),
    disableVerticalSwipes: vi.fn(),
    setHeaderColor: vi.fn(),
    setBackgroundColor: vi.fn(),
    setBottomBarColor: vi.fn(),
    onEvent: (event, handler) => {
      events.set(event, new Set([...(events.get(event) ?? []), handler]));
    },
    offEvent: (event, handler) => {
      events.get(event)?.delete(handler);
    },
    BackButton: back.api,
    SettingsButton: settings.api,
    MainButton: main.api,
    SecondaryButton: secondary.api,
    HapticFeedback: { impactOccurred: vi.fn(), notificationOccurred: vi.fn(), selectionChanged: vi.fn() },
    showConfirm: vi.fn((_message: string, callback: (ok: boolean) => void) => callback(true)),
    switchInlineQuery: vi.fn(),
    downloadFile: vi.fn((_params: { url: string; file_name: string }, callback?: (accepted: boolean) => void) => callback?.(true)),
    openLink: vi.fn(),
    openTelegramLink: vi.fn(),
    close: vi.fn(),
    ...overrides,
  };
  window.Telegram = { WebApp: app };
  // Мост приложения Telegram: по нему кабинет узнаёт, что страница правда открыта в Telegram.
  window.TelegramWebviewProxy = { postEvent: vi.fn() };
  return {
    app, main: main.state, secondary: secondary.state, back: back.state, settings: settings.state,
    emit: (event) => events.get(event)?.forEach((handler) => handler()),
  };
}

export function uninstallTelegram() {
  delete window.Telegram;
  delete window.TelegramWebviewProxy;
}
