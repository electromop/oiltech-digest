import { useState } from "react";
import { ApiError } from "../../api/client";
import { createSignalFeedback, editIssueMaterial, restoreSignal, returnSignal, updateSignal } from "../../api/signals";
import type { SignalFeedbackResult, SignalReturnPayload } from "../../api/signals";
import type { Signal } from "../../api/types";
import type { FeedbackControls } from "./SignalCardDetail";
import { EMPTY_FEEDBACK_DRAFT, draftAttributes, duplicateMainId } from "./SignalFeedbackForm";
import type { FeedbackDraft } from "./SignalFeedbackForm";
import { haptic } from "../../telegram/webApp";

// Действия с карточкой витрины: «в дайджест», оценка, возврат отклонённого, «Вернуть» убранное людьми, гипотеза.
// Карточку на экране меняют patchCard и dropCard; числа над списком и раскрытые группы перечитывает витрина.

type Showcase = {
  patchCard: (signalId: number, patch: (card: Signal) => Signal) => void;
  dropCard: (signalId: number) => void;
  reload: () => void;
  refreshSummary: () => void;
  busy: () => boolean;
};

type ToastWriter = (text: string, tone?: "default" | "error") => void;

// Что ждёт модели после отметки администратора: словами для сообщения.
const PENDING_TEXT: Record<string, string> = {
  fit: "текст ушёл «Сути и переводу» на подгонку, на карточке появится после неё",
  scores: "баллы пересчитываются с учётом оценки",
  agent: "агент ОС переносит атрибуты из рекомендаций",
};

// Сообщение после отметки: что легло на карточку, что ждёт модели и что не применено; у участника: что отметка видна
// на карточке, а меняет её администратор.
export function feedbackToast(result: SignalFeedbackResult, signalId: number): string {
  const parts: string[] = [];
  let refusal: string | null = null;
  if (result.recategorized) {
    const target = result.recategorized === "technology" ? "технологический радар" : "бизнес-ленту";
    parts.push(`карточка перешла в ${target}, баллы пересчитываются`);
  }
  if (result.recategorize_refused) refusal = `категория не сменилась: ${result.recategorize_refused}`;
  if (result.merged) {
    parts.push(result.merged_signal && result.merged_signal !== signalId
      ? `с карточкой склеена №${result.merged_signal}: та поступила позже`
      : "карточка склеена с главной, её ссылки в главной карточке");
  }
  if (result.merge_refused) refusal = `карточка не склеена: ${result.merge_refused}`;
  if (result.removed) parts.push("карточка убрана в «Убрано людьми», вернуть её можно в «Отклонённых»");
  if (result.remove_refused) refusal = `карточка не убрана: ${result.remove_refused}`;
  if (result.attributes) parts.push(`атрибутов на карточке изменено: ${result.attributes}`);
  for (const part of result.pending ?? []) parts.push(PENDING_TEXT[part] ?? part);
  if (!refusal && !parts.length && result.refused?.length) {
    refusal = `не применено: ${result.refused[0].label}: ${result.refused[0].reason}`;
  }
  if (refusal) return parts.length ? `Отметка сохранена: ${parts.join("; ")}; ${refusal}` : `Отметка сохранена, ${refusal}`;
  if (parts.length) return `Отметка сохранена: ${parts.join("; ")}`;
  if (!result.applied) {
    if (result.edit_refused) return `Отметка сохранена и видна на карточке; правка не заведена: ${result.edit_refused}`;
    return result.participant_edit
      ? "Отметка сохранена и видна на карточке; карточку она не меняет: правка ждёт решения администратора"
      : "Отметка сохранена и видна на карточке; карточку она не меняет";
  }
  return "Отметка сохранена";
}

// Карточка уходит из выборки: фокус переходит на соседнюю строку (или шапку её группы), а не теряется вместе с ней.
function moveFocusFrom(signalId: number) {
  const article = document.querySelector<HTMLElement>(`.signalCard[data-signal-id="${signalId}"]`);
  if (!article) return;
  const toggleOf = (node: Element | null) =>
    node?.matches(".signalCard") ? node.querySelector<HTMLElement>(".expandButtonReact") : null;
  const target = toggleOf(article.nextElementSibling) ?? toggleOf(article.previousElementSibling)
    ?? article.closest(".articleGroupCard")?.querySelector<HTMLElement>(".articleGroupToggle") ?? null;
  window.requestAnimationFrame(() => target?.focus());
}

function toggled(current: Set<number>, signalId: number): Set<number> {
  const next = new Set(current);
  if (next.has(signalId)) next.delete(signalId);
  else next.add(signalId);
  return next;
}

// После сохранённой отметки: витрина в режиме «Не оценено мной» открывает следующую неоценённую карточку и отдаёт
// хвост сообщения («Осталось не оценённых: N.»), вне режима ничего.
// openFeedbackFor: у этой карточки форма оценки открыта сразу (ссылка «Ещё» под постом канала сигналов).
type ActionOptions = { onFeedbackSaved?: (signalId: number) => string | undefined; openFeedbackFor?: number | null };

function withTail(text: string, tail: string | undefined): string {
  return tail ? `${text.replace(/[.!]?$/, ".")} ${tail}` : text;
}

export function useSignalCardActions(showcase: Showcase, showToast: ToastWriter,
  onError: (error: unknown, fallback: string) => void, options: ActionOptions = {}) {
  const [saving, setSaving] = useState<Record<number, boolean>>({});
  const [drafts, setDrafts] = useState<Record<number, FeedbackDraft>>({});
  const [feedbackOpen, setFeedbackOpen] = useState<Set<number>>(
    () => new Set(options.openFeedbackFor ? [options.openFeedbackFor] : []));
  const [returnOpen, setReturnOpen] = useState<Set<number>>(new Set());
  // Отметка «В дайджест» только что поставлена: короткая подсветка кнопки и плашки «В дайджесте».
  const [digestFlash, setDigestFlash] = useState<number | null>(null);

  async function guarded(signalId: number, fallback: string, action: () => Promise<void>, reloadOn409 = false) {
    try {
      setSaving((current) => ({ ...current, [signalId]: true }));
      await action();
    } catch (error) {
      haptic.error();
      onError(error, fallback);
      // 409: месяц карточки закрылся, пока экран был открыт: выборка заново, кнопка сменится текстом по серверу.
      if (reloadOn409 && error instanceof ApiError && error.status === 409) showcase.reload();
    } finally {
      setSaving((current) => ({ ...current, [signalId]: false }));
    }
  }

  // Отметка легла, пока в пути новая выборка: её ответ собран до отметки и откатил бы её; перечитываем.
  function afterListChange() {
    if (showcase.busy()) showcase.reload();
    else showcase.refreshSummary();
  }

  function setDigest(signal: Signal, selected: boolean) {
    return guarded(signal.id, "Не удалось обновить статус сигнала", async () => {
      await updateSignal(signal.id, { selected_for_digest: selected });
      showcase.patchCard(signal.id, (card) => ({ ...card, selected_for_digest: selected, user_status: selected ? "digest" : "watch" }));
      haptic.impact();
      showToast(selected ? "Сигнал добавлен в дайджест" : "Сигнал убран из дайджеста");
      if (selected) {
        setDigestFlash(signal.id);
        window.setTimeout(() => setDigestFlash((current) => (current === signal.id ? null : current)), 1200);
      }
      afterListChange();
    }, true);
  }

  // «Гипотеза для Компании» с карточки: та же правка, что на экране «Дайджест»; поле на сигнале.
  function saveHypothesis(signal: Signal, text: string) {
    return guarded(signal.id, "Не удалось сохранить гипотезу", async () => {
      const saved = await editIssueMaterial(signal.id, { hypothesis: text });
      const now = new Date().toISOString();
      showcase.patchCard(signal.id, (card) => ({
        ...card, hypothesis: text || null, hypothesis_set_at: now, hypothesis_author: saved.author ?? null,
        card_set_by: { ...(card.card_set_by || {}), hypothesis: "human" },
      }));
      showToast(text ? "Гипотеза сохранена" : "Гипотеза стёрта");
    }, true);
  }

  function toggleReturn(signalId: number) {
    setReturnOpen((current) => toggled(current, signalId));
  }

  // Возврат отклонённого: поля «Отбора» вписывает человек; публикация пройдёт суть, карточку и баллы.
  function returnRejected(signal: Signal, payload: SignalReturnPayload) {
    return guarded(signal.id, "Не удалось вернуть публикацию", async () => {
      await returnSignal(signal.id, payload);
      toggleReturn(signal.id);
      moveFocusFrom(signal.id);
      showcase.dropCard(signal.id);
      showToast("Публикация возвращена: она пройдёт суть, карточку и баллы с пометкой «спорное»");
      showcase.reload();
    });
  }

  // «Вернуть» в «Убрано людьми»: прежнее решение «Отбора» одним нажатием.
  function restoreRemoved(signal: Signal) {
    return guarded(signal.id, "Не удалось вернуть карточку", async () => {
      await restoreSignal(signal.id);
      moveFocusFrom(signal.id);
      showcase.dropCard(signal.id);
      showToast("Карточка возвращена: прежнее решение «Отбора» восстановлено");
      showcase.reload();
    });
  }

  function closeFeedback(signalId: number) {
    setFeedbackOpen((current) => {
      const next = new Set(current);
      next.delete(signalId);
      return next;
    });
  }

  // Отметка ОС: одна форма у любой карточки, сервер пишет её одним путём; карточку сразу меняет только отметка
  // администратора, что стало с карточкой и что ждёт модели, говорит ответ сервера.
  function submitFeedback(signal: Signal) {
    const draft = drafts[signal.id] || EMPTY_FEEDBACK_DRAFT;
    const comment = draft.comment.trim();
    const reason = draft.reason.trim();
    const correctedTitle = draft.correctedTitle.trim();
    const correctedThesis = draft.correctedThesis.trim();
    const attributes = draftAttributes(draft);
    const duplicate = duplicateMainId(draft);
    if (duplicate === "words") {
      showToast("Выберите главную карточку из подсказок или впишите её номер", "error");
      return Promise.resolve();
    }
    if (!comment && !draft.verdict && !reason && !correctedTitle && !correctedThesis && !duplicate
        && !Object.keys(attributes).length) {
      showToast("Заполни вердикт, причину или комментарий по сигналу", "error");
      return Promise.resolve();
    }
    const primary = signal.evidence?.[0];
    return guarded(signal.id, "Не удалось сохранить обратную связь по сигналу", async () => {
      const result = await createSignalFeedback({
        signal_id: signal.id,
        signal_evidence_id: primary?.id,
        source_url: primary?.source_url,
        signal_title: signal.title_ru || signal.title,
        source: primary?.publisher,
        comment,
        verdict: draft.verdict || null,
        reason: reason || null,
        corrected_title: correctedTitle || null,
        corrected_thesis: correctedThesis || null,
        duplicate_of_signal_id: duplicate,
        ...(Object.keys(attributes).length ? { attributes } : {}),
      });
      setDrafts((current) => ({ ...current, [signal.id]: EMPTY_FEEDBACK_DRAFT }));
      closeFeedback(signal.id);
      // Сохранённый блок ложится в «Оценки людей». Текст администратора идёт подгонкой «Сути и перевода»: на карточке
      // он появится после неё, поэтому здесь карточка прежняя.
      const block = result.block;
      if (block) {
        showcase.patchCard(signal.id, (card) => ({
          ...card, feedback_count: (card.feedback_count || 0) + 1, feedback_blocks: [...(card.feedback_blocks || []), block],
        }));
      }
      haptic.success();
      const away = result.recategorized || result.removed || (result.merged && (result.merged_signal ?? signal.id) === signal.id);
      // Режим «Не оценено мной»: карточка ушла из выборки, следующую откроет витрина; списки она перечитает сама.
      const tail = options.onFeedbackSaved?.(signal.id);
      showToast(withTail(feedbackToast(result, signal.id), tail));
      if (away) {
        // Карточка ушла из выборки: в другую витрину, в главную карточку или в «Убрано людьми».
        moveFocusFrom(signal.id);
        showcase.dropCard(signal.id);
        showcase.reload();
      } else if (result.merged || result.attributes) {
        if (result.merged_signal) showcase.dropCard(result.merged_signal);
        showcase.reload();
      } else {
        afterListChange();
      }
    });
  }

  function feedbackFor(signal: Signal): FeedbackControls {
    return {
      open: feedbackOpen.has(signal.id),
      draft: drafts[signal.id] || EMPTY_FEEDBACK_DRAFT,
      onToggle: () => setFeedbackOpen((current) => toggled(current, signal.id)),
      onChange: (patch) => setDrafts((current) => ({
        ...current, [signal.id]: { ...(current[signal.id] || EMPTY_FEEDBACK_DRAFT), ...patch },
      })),
      // «Отмена»: форма закрывается, черновик не сохраняется.
      onCancel: () => {
        setDrafts((current) => ({ ...current, [signal.id]: EMPTY_FEEDBACK_DRAFT }));
        closeFeedback(signal.id);
      },
      onSubmit: () => void submitFeedback(signal),
    };
  }

  return {
    saving, digestFlash, returnOpen, feedbackFor, toggleReturn,
    setDigest, saveHypothesis, returnRejected, restoreRemoved,
  };
}
