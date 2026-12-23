import { useEffect, useId, useRef } from "react";
import type { ReactNode } from "react";
import { createPortal } from "react-dom";
import type { SignalDictionaries, SignalReturnPayload } from "../../api/signals";
import type { Signal } from "../../api/types";
import { SignalCardLine } from "./SignalCardChips";
import { SignalCardDetail } from "./SignalCardDetail";
import type { FeedbackControls } from "./SignalCardDetail";
import { disputedWhy, digestClosedText, formatArrival, scoreStep, scoreTitle, scoreTone } from "./signalCardFormat";
import { SignalConsumerReactions } from "./SignalConsumerReactions";
import { SignalReturnForm } from "./SignalReturnForm";
import { usePresence } from "./usePresence";
import { useBackButton, useMainButton, useNativeButtonSet, useSecondaryButton } from "../../telegram/buttons";

// Карточка сигнала: одна у витрин сайта и кабинета. Строка: заголовок ведёт на главную публикацию, под ним кто, где и
// когда; справа номер, балл числом и ступенью и «в дайджест». На компьютере раскрывается в строке, на узком экране
// открывается своим экраном с нижними «Оценить» и «В дайджест».

export type SignalCardProps = {
  signal: Signal;
  business: boolean;
  isAdmin: boolean;
  hypothesisEnabled: boolean;
  narrow: boolean;
  expanded: boolean;
  onToggle: () => void;
  saving: boolean;
  // Отметка «в дайджест» только что поставлена: короткая подсветка кнопки.
  digestFlash: boolean;
  dictionaries: SignalDictionaries | null;
  feedback: FeedbackControls;
  onDigest: (selected: boolean) => void;
  onCompany: (name: string) => void;
  onSaveHypothesis: (text: string) => void;
  onRestore: () => void;
  returnOpen: boolean;
  onToggleReturn: () => void;
  onReturn: (payload: SignalReturnPayload) => void;
  // «В подборку» и «Отправить коллеге»: места в полосе действий, их подключает кабинет.
  actions?: ReactNode;
};

const CHEVRON = (
  <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
    <path d="M4 6.5 8 10l4-3.5" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);

function capitalized(text: string): string {
  return text ? `${text.charAt(0).toUpperCase()}${text.slice(1)}` : text;
}

function ScoreBadge({ signal }: { signal: Signal }) {
  // «Не тот блок»: до ответа второго вызова баллы прежнего профиля не показываются.
  if (signal.scores_pending) {
    return <span className="miniPill muted" title="Категория сменилась: баллы пересчитываются по её профилю">пересчитываются</span>;
  }
  // Без баллов: «другое», отклонённое, сбой «Отбора», отсеянное поиском; «0» и «слабый» солгали бы.
  if (signal.unscored) {
    return (
      <span className="miniPill muted" title="Баллов нет: их ставят только принятым «Отбором» бизнесу и технологии, после карточки">
        без баллов
      </span>
    );
  }
  return (
    <span className={`scoreBadge ${scoreTone(signal)}`} title={scoreTitle(signal)}>
      <strong>{Math.round(Number(signal.score || 0))}</strong>
      <span>{capitalized(scoreStep(signal))}</span>
    </span>
  );
}

// «В дайджест»: в открытом месяце кнопка, в закрытом для отметок строка текста; отклонённое «Отбором» и сбой «Отбора»
// в выпуск не выбирают.
function DigestControl({ signal, saving, flash, onDigest, bottom = false }: {
  signal: Signal; saving: boolean; flash: boolean; onDigest: (selected: boolean) => void; bottom?: boolean;
}) {
  const offered = signal.otbor_decision !== "reject" && !(signal.otbor_failure && !signal.otbor_decision);
  if (!offered) return null;
  if (signal.digest_locked) return <span className="signalDigestClosed">{digestClosedText(signal)}</span>;
  const selected = Boolean(signal.selected_for_digest);
  // Снять выбор можно и вернуть одной кнопкой: это не удаление, красной кнопка не бывает.
  const tone = selected ? "ghostButton" : "primaryButton";
  return (
    <button
      type="button"
      className={`${tone} ${bottom ? "" : "compactButton "}signalDigestButton${flash ? " justAdded" : ""}`}
      disabled={saving}
      onClick={() => onDigest(!selected)}
    >
      {selected ? (bottom ? "✓ В дайджесте" : "Убрать из дайджеста") : "В дайджест"}
    </button>
  );
}

export function SignalCard(props: SignalCardProps) {
  const { signal, isAdmin, narrow, expanded, onToggle, saving, dictionaries } = props;
  const toggleRef = useRef<HTMLButtonElement>(null);
  const detailId = useId();
  // Экран карточки уходит назад с анимацией (каталог анимаций кабинета), при «уменьшить движение» сразу.
  const screen = usePresence(expanded && narrow, "--ot-duration-pop");
  const title = signal.title_ru || signal.title;
  const primaryUrl = signal.evidence?.[0]?.source_url;
  const returnable = isAdmin && !signal.human_removal && (signal.otbor_decision === "reject" || Boolean(signal.section_reason))
    && Boolean(dictionaries?.otbor_return);
  const detail = (
    <SignalCardDetail
      signal={signal}
      business={props.business}
      isAdmin={isAdmin}
      hypothesisEnabled={props.hypothesisEnabled}
      narrow={narrow}
      saving={saving}
      dictionaries={dictionaries}
      feedback={props.feedback}
      onCompany={props.onCompany}
      onSaveHypothesis={props.onSaveHypothesis}
      actions={props.actions}
    />
  );
  return (
    <article className="articleCardReact signalCard" data-signal-id={signal.id}>
      <div className="articleCardTop signalCardRow">
        <button
          ref={toggleRef}
          type="button"
          className={expanded ? "expandButtonReact open" : "expandButtonReact"}
          onClick={onToggle}
          aria-expanded={expanded}
          aria-controls={expanded && !narrow ? detailId : undefined}
          aria-label={expanded ? "Свернуть сигнал" : "Раскрыть сигнал"}
        >
          {CHEVRON}
        </button>
        <div className="articleCardMain">
          {primaryUrl ? (
            <a href={primaryUrl} target="_blank" rel="noreferrer" className="articleTitleReact">{title}</a>
          ) : (
            <span className="articleTitleReact">{title}</span>
          )}
          <SignalCardLine signal={signal} onCompany={props.onCompany} arrival={formatArrival(signal)} />
          {signal.otbor_disputed ? (
            <div className="signalCardStatus signalDisputed">Спорный сигнал: {disputedWhy(signal.otbor_disputed)}</div>
          ) : null}
          {/* Правка участника ждёт решения администратора: значок только у него, ведёт на её строку в журнале. */}
          {signal.feedback_pending ? (
            <a className="signalCardStatus journalBadge"
              href={`?screen=feedback-journal&tab=proposed&signal=${signal.id}&action=${signal.feedback_pending}`}>
              Правка участника ждёт решения
            </a>
          ) : null}
          {isAdmin ? <SignalConsumerReactions counts={signal.consumer_reactions} /> : null}
        </div>
        <div className="articleCardMetrics signalCardMetrics">
          {/* Номер виден всем: без него не сослаться на дубль в поле «ID дубля». */}
          <span className="signalIdText">№{signal.id}</span>
          <ScoreBadge signal={signal} />
          <DigestControl signal={signal} saving={saving} flash={props.digestFlash} onDigest={props.onDigest} />
          {/* Убранное людьми возвращает «Вернуть» одним нажатием: прежнее решение «Отбора». */}
          {isAdmin && signal.human_removal ? (
            <button type="button" className="ghostButton compactButton" disabled={saving} onClick={props.onRestore}>
              Вернуть
            </button>
          ) : null}
          {/* Отклонённое возвращает человек, вписав поля «Отбора»: из любого раздела «Отклонённых». */}
          {returnable ? (
            <button type="button" className="ghostButton compactButton" aria-expanded={props.returnOpen} disabled={saving}
              onClick={props.onToggleReturn}>
              Вернуть
            </button>
          ) : null}
        </div>
      </div>
      {props.returnOpen && dictionaries?.otbor_return ? (
        <SignalReturnForm signal={signal} choices={dictionaries.otbor_return} saving={saving} onSubmit={props.onReturn}
          onCancel={props.onToggleReturn} />
      ) : null}
      {expanded && !narrow ? <div className="signalCardExpanded revealIn" id={detailId}>{detail}</div> : null}
      {screen.mounted ? (
        <CardScreen
          signal={signal}
          leaving={screen.leaving}
          saving={saving}
          onSubmitSheet={props.feedback.onSubmit}
          onDigest={props.onDigest}
          sheetOpen={props.feedback.open}
          onCloseSheet={props.feedback.onToggle}
          onCompany={(name) => {
            onToggle();
            props.onCompany(name);
          }}
          onBack={() => {
            onToggle();
            window.requestAnimationFrame(() => toggleRef.current?.focus());
          }}
          rate={
            <button type="button" className="primaryButton" aria-expanded={props.feedback.open} onClick={props.feedback.onToggle}>
              Оценить
            </button>
          }
          digest={<DigestControl signal={signal} saving={saving} flash={props.digestFlash} onDigest={props.onDigest} bottom />}
        >
          {detail}
        </CardScreen>
      ) : null}
    </article>
  );
}

const FOCUSABLE = "a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled])";

// Экран карточки на узком экране: переход вглубь; «Назад» (и Esc) возвращает к строке и фокусу на ней. Фокус не уходит
// из окна, страница под ним не прокручивается; форма оценки листом снизу: фокус в неё, Esc закрывает только её.
function CardScreen({ signal, leaving, saving, onSubmitSheet, onDigest, sheetOpen, onCloseSheet, onBack, onCompany,
  rate, digest, children }: {
  signal: Signal; leaving: boolean; saving: boolean; onSubmitSheet: () => void; onDigest: (selected: boolean) => void;
  sheetOpen: boolean; onCloseSheet: () => void; onBack: () => void;
  onCompany: (name: string) => void; rate: ReactNode; digest: ReactNode; children: ReactNode;
}) {
  // В Telegram «Назад» в шапке Telegram, «Оценить» и «Сохранить оценку» главной кнопкой, «В дайджест» второй; свои
  // кнопки экрана рисуются только там, где клиент Telegram такой кнопки не умеет. Лист оценки открыт: «Назад»
  // закрывает его.
  const native = useNativeButtonSet();
  const digestOffered = signal.otbor_decision !== "reject" && !(signal.otbor_failure && !signal.otbor_decision)
    && !signal.digest_locked;
  const selected = Boolean(signal.selected_for_digest);
  useBackButton(native.back ? (sheetOpen ? onCloseSheet : onBack) : null);
  useMainButton(native.main ? (sheetOpen
    ? { text: "Сохранить оценку", onClick: onSubmitSheet, progress: saving }
    : { text: "Оценить", onClick: onCloseSheet }) : null);
  useSecondaryButton(native.secondary && digestOffered && !sheetOpen
    ? { text: selected ? "✓ В дайджесте" : "В дайджест", onClick: () => onDigest(!selected), enabled: !saving }
    : null);
  const ownRate = !native.main;
  const ownDigest = !native.secondary;
  const rootRef = useRef<HTMLDivElement>(null);
  const backRef = useRef<HTMLButtonElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const sheetWasOpen = useRef(false);
  const headingId = useId();
  useEffect(() => {
    // В Telegram своей «Назад» нет: фокус на заголовок карточки, чтение с экрана начинается с него.
    if (backRef.current) backRef.current.focus();
    else headingRef.current?.focus();
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = overflow;
    };
  }, []);
  useEffect(() => {
    const root = rootRef.current;
    if (sheetOpen) root?.querySelector(".signalSheet")?.querySelector<HTMLElement>(FOCUSABLE)?.focus();
    else if (sheetWasOpen.current) {
      (root?.querySelector<HTMLElement>(".signalCardScreenBottom button") ?? headingRef.current)?.focus();
    }
    sheetWasOpen.current = sheetOpen;
  }, [sheetOpen]);

  function keepFocus(event: React.KeyboardEvent) {
    if (event.key === "Escape") {
      event.stopPropagation();
      if (sheetOpen) onCloseSheet();
      else onBack();
      return;
    }
    if (event.key !== "Tab" || !rootRef.current) return;
    const scope = (sheetOpen && rootRef.current.querySelector<HTMLElement>(".signalSheet")) || rootRef.current;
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
  const title = signal.title_ru || signal.title;
  // Поверх всего экрана: в портале, иначе анимация раскрытия группы (transform) зажала бы его в группе.
  return createPortal(
    <div
      ref={rootRef}
      className={leaving ? "signalCardScreen leaving" : "signalCardScreen"}
      role="dialog"
      aria-modal="true"
      aria-labelledby={headingId}
      onKeyDown={keepFocus}
    >
      <div className="signalCardScreenBar">
        {native.back ? null : (
          <button ref={backRef} type="button" className="signalCardScreenBack" onClick={onBack}>
            <span aria-hidden="true">‹</span> Назад
          </button>
        )}
        <span className="signalCardScreenTitle">Карточка</span>
      </div>
      <div className="signalCardScreenBody">
        <h2 ref={headingRef} className="signalCardScreenHeading" id={headingId} tabIndex={-1}>{title}</h2>
        <SignalCardLine signal={signal} onCompany={onCompany} arrival={formatArrival(signal)} />
        <div className="signalCardScreenScore">
          <span className="signalIdText">№{signal.id}</span>
          <ScoreBadge signal={signal} />
        </div>
        {children}
      </div>
      {ownRate || ownDigest ? (
        <div className="signalCardScreenBottom">{ownRate ? rate : null}{ownDigest ? digest : null}</div>
      ) : null}
    </div>,
    document.body,
  );
}
