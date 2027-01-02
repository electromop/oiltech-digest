import { useEffect, useRef } from "react";
import { inTelegram, webApp } from "./webApp";
import type { TelegramBottomButton } from "./webApp";

// Кнопки Telegram для экранов кабинета: «Назад» в шапке, «Настройки» в меню, главная и вторая нижние кнопки. Вне
// Telegram хуки ничего не делают, а экран рисует такие же свои кнопки (useNativeButtons() даёт знать, какие рисовать).
// Обработчик держится в ref: смена функции при каждой отрисовке не переподписывает кнопку.

// Какие кнопки рисует сам Telegram: «Назад» с Bot API 6.1, главная нижняя с 6.0, вторая нижняя с 7.10. Чего клиент
// Telegram не умеет, экран рисует своей кнопкой: на старом клиенте «В дайджест» не пропадает.
export type NativeButtons = { back: boolean; main: boolean; secondary: boolean };

export function useNativeButtonSet(): NativeButtons {
  const telegram = inTelegram();
  return {
    back: telegram && versionAtLeast("6.1"),
    main: telegram && Boolean(webApp()?.MainButton),
    secondary: telegram && versionAtLeast("7.10"),
  };
}

// Главная нижняя кнопка Telegram есть: экран не рисует своей кнопки отправки.
export function useNativeButtons(): boolean {
  return useNativeButtonSet().main;
}

function versionAtLeast(version: string): boolean {
  try {
    return Boolean(webApp()?.isVersionAtLeast?.(version));
  } catch {
    return false;
  }
}

// «Назад» в Telegram одна, а экранов поверх друг друга бывает несколько: нажатие получает верхний, и кнопка видна, пока
// открыт хоть один. Верхний тот, чей слой выше, а не тот, кто открылся позже: материал догружается и под списком
// уведомлений. Слои: 0 экран вкладки, 1 список уведомлений, 2 карточка сигнала.
type Back = { layer: number; press: () => void };
const backs: Back[] = [];
const goBack = () => backs.reduce<Back | null>((top, one) => (top && top.layer > one.layer ? top : one), null)?.press();

export function useBackButton(onBack: (() => void) | null, layer = 0) {
  const handler = useRef(onBack);
  handler.current = onBack;
  const active = Boolean(onBack);
  useEffect(() => {
    const button = inTelegram() && versionAtLeast("6.1") ? webApp()?.BackButton : null;
    if (!button || !active) return;
    const own = { layer, press: () => handler.current?.() };
    if (!backs.length) {
      button.onClick(goBack);
      button.show();
    }
    backs.push(own);
    return () => {
      backs.splice(backs.indexOf(own), 1);
      if (backs.length) return;
      button.offClick(goBack);
      button.hide();
    };
  }, [active, layer]);
}

export function useSettingsButton(onOpen: (() => void) | null) {
  const handler = useRef(onOpen);
  handler.current = onOpen;
  const active = Boolean(onOpen);
  useEffect(() => {
    const button = inTelegram() && versionAtLeast("7.0") ? webApp()?.SettingsButton : null;
    if (!button || !active) return;
    const click = () => handler.current?.();
    button.onClick(click);
    button.show();
    return () => {
      button.offClick(click);
      button.hide();
    };
  }, [active]);
}

export type BottomButtonSpec = {
  text: string;
  onClick: () => void;
  enabled?: boolean;
  progress?: boolean;
};

function useBottomButton(pick: () => TelegramBottomButton | null | undefined, spec: BottomButtonSpec | null) {
  const handler = useRef(spec?.onClick);
  handler.current = spec?.onClick;
  const text = spec?.text ?? null;
  const enabled = spec?.enabled !== false;
  const progress = Boolean(spec?.progress);
  useEffect(() => {
    const button = inTelegram() ? pick() : null;
    if (!button || text === null) return;
    const click = () => handler.current?.();
    button.onClick(click);
    return () => {
      button.offClick(click);
      button.hideProgress();
      button.hide();
    };
    // pick: функция модуля, одна на кнопку
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [text === null]);
  useEffect(() => {
    const button = inTelegram() ? pick() : null;
    if (!button || text === null) return;
    button.setParams({ text, is_visible: true, is_active: enabled && !progress });
    if (progress) button.showProgress(false);
    else button.hideProgress();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [text, enabled, progress]);
}

export function useMainButton(spec: BottomButtonSpec | null) {
  useBottomButton(() => webApp()?.MainButton, spec);
}

export function useSecondaryButton(spec: BottomButtonSpec | null) {
  useBottomButton(() => (versionAtLeast("7.10") ? webApp()?.SecondaryButton : null), spec);
}
