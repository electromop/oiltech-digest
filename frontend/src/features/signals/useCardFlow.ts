import { useEffect, useRef, useState } from "react";
import type { SignalSummary } from "../../api/signals";
import type { Signal } from "../../api/types";
import { queueInterest } from "../../cabinet/interestQueue";
import { inTelegram, shareCard } from "../../telegram/webApp";
import type { GroupState } from "./useShowcaseData";

// Раскрытые карточки витрины и ход по ним: раскрыть и свернуть (на узком экране одна за раз, своим экраном), открыть
// карточку из ссылки в кабинет, следующая неоценённая после отметки в режиме «Не оценено мной», «Отправить коллеге».
// Каждое открытие карточки и отправка коллеге пишутся событием интереса.

type Options = {
  summary: SignalSummary | null;
  groups: Record<string, GroupState>;
  dropCard: (signalId: number) => void;
  narrow: boolean;
  unrated: boolean;
  openCard: number | null;
  // Карточку openCard закрыли: её открыли из другого раздела, он ждёт возврата.
  onCardClosed?: () => void;
  botUsername: string | null;
  showToast: (text: string, tone?: "default" | "error") => void;
};

export function useCardFlow({ summary, groups, dropCard, narrow, unrated, openCard, onCardClosed, botUsername, showToast }: Options) {
  const [expanded, setExpanded] = useState<Set<number>>(new Set());
  // Карточку по номеру экран раскрывает один раз, дальше её открывает и закрывает человек.
  const opened = useRef<number | null>(null);
  // Человек пошёл от карточки дальше по ленте: в раздел, откуда её открыли, сам экран уже не возвращается.
  const staying = useRef(false);

  // Карточки в порядке экрана: группы тем сводки, в каждой загруженные строки.
  function orderedCards(): Signal[] {
    return (summary?.themes ?? []).flatMap((item) => groups[item.theme]?.rows ?? []);
  }

  // Отметка сохранена в режиме «Не оценено мной»: карточка уходит из выборки, открывается следующая неоценённая;
  // хвост сообщения называет, сколько осталось (без движения это единственный знак, что открылась другая карточка).
  function openNextUnrated(signalId: number): string | undefined {
    if (!unrated) return undefined;
    const cards = orderedCards();
    const remaining = Math.max(0, (summary?.unrated ?? cards.length) - 1);
    const index = cards.findIndex((card) => card.id === signalId);
    const next = cards.slice(index + 1).find((card) => card.id !== signalId)
      ?? cards.slice(0, Math.max(0, index)).find((card) => card.id !== signalId);
    dropCard(signalId);
    if (!next) {
      setExpanded(new Set());
      return "В выборке всё оценено.";
    }
    queueInterest({ kind: "open_card", signal_id: next.id });
    setExpanded((current) => {
      if (narrow) return new Set([next.id]);
      const updated = new Set(current);
      updated.delete(signalId);
      updated.add(next.id);
      return updated;
    });
    if (!narrow) {
      window.requestAnimationFrame(() => document.querySelector(`.signalCard[data-signal-id="${next.id}"]`)
        ?.scrollIntoView({ block: "start" }));
    }
    return `Осталось не оценённых: ${remaining}.`;
  }

  // Карточка из ссылки в кабинет: открыть её экран, как только она загрузилась.
  useEffect(() => {
    if (!openCard || opened.current === openCard) return;
    if (orderedCards().some((card) => card.id === openCard)) {
      opened.current = openCard;
      setExpanded(new Set([openCard]));
      queueInterest({ kind: "open_card", signal_id: openCard });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [openCard, groups]);

  function back(signalId: number) {
    if (signalId === openCard && !staying.current) onCardClosed?.();
  }

  // Карточка ушла из ленты отметкой: показывать под ней нечего, раздел, откуда её открыли, возвращается.
  function drop(signalId: number) {
    dropCard(signalId);
    back(signalId);
  }

  function toggleExpanded(signalId: number) {
    if (!expanded.has(signalId)) queueInterest({ kind: "open_card", signal_id: signalId });
    else back(signalId);
    setExpanded((current) => {
      // На узком экране карточка открывается своим экраном: раскрыта одна за раз.
      if (narrow) return current.has(signalId) ? new Set() : new Set([signalId]);
      const next = new Set(current);
      if (next.has(signalId)) next.delete(signalId);
      else next.add(signalId);
      return next;
    });
  }

  // «Отправить коллеге»: в Telegram окно выбора чата, в браузере окно «поделиться» Telegram.
  const canShare = inTelegram() || Boolean(botUsername);
  function share(signal: Signal) {
    if (shareCard(signal.id, signal.title_ru || signal.title, botUsername)) {
      queueInterest({ kind: "share_card", signal_id: signal.id });
    } else {
      showToast("Бот кабинета не настроен: отправить в Telegram пока нельзя", "error");
    }
  }

  return { expanded, toggleExpanded, openNextUnrated, dropCard: drop, stay: () => { staying.current = true; }, canShare, share };
}
