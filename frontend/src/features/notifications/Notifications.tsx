import { useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";
import type { Notice } from "../../api/notifications";
import { haptic } from "../../telegram/webApp";
import { useBackButton, useNativeButtonSet } from "../../telegram/buttons";
import { Icon } from "../feedbackJournal/icons";
import { plural } from "../feedbackJournal/wording";
import { holdFocus } from "../shared/holdFocus";
import { lockScroll } from "../shared/lockScroll";
import { LoadingState } from "../shared/ScreenState";
import { useDoublePress } from "../shared/useDoublePress";
import { usePresence } from "../signals/usePresence";
import { NoticeRow } from "./NoticeRow";
import { useNotices } from "./useNotices";
import "./notifications.css";

// Колокольчик в шапке сайта и на вкладках кабинета. Число на нём: сколько строк горит и сколько новых. Список открывается
// справа под шапкой, в кабинете во весь экран. Новое гаснет, когда список посмотрели и закрыли; дело со сроком горит, пока
// его не сделают, не уберут или не выйдет срок.

type Props = {
  phone?: boolean;
  isAdmin: boolean;
  // Сколько раз сменили раздел под колокольчиком: сменили без списка («Настройки» в меню Telegram), и список закрывается.
  moves?: number;
  onOpen?: () => void;
  onGo: (url: string) => void;
  onUnauthorized: () => void;
  showToast: (text: string, tone?: "default" | "error") => void;
};

const FAILED = "Не вышло. Проверьте связь и попробуйте ещё раз";

const idsOf = (items: Notice[]) => items.map((one) => one.id);

export function Notifications({ phone = false, isAdmin, moves = 0, onOpen, onGo, onUnauthorized, showToast }: Props) {
  const { data, received, failed, rise, load, act, forgetFailure } = useNotices(onUnauthorized);
  const [open, setOpen] = useState(false);
  // Что убрали, пока список открыт: «Вернуть» возвращает последнее, потом предыдущее.
  const [undo, setUndo] = useState<number[][]>([]);
  const [cleared, setCleared] = useState(false);
  const bell = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  // Строки, которые человек увидел, открыв список: пришедшее позже остаётся новым. awaited: первый список после открытия
  // ещё не пришёл; его приносит само открытие, «Повторить» или опрос.
  const shown = useRef(new Set<number>());
  const awaited = useRef(false);
  const panelId = useId();
  const titleId = useId();
  const presence = usePresence(open, phone ? "--ot-duration-pop" : "--ot-duration-moderate-01");
  const nativeBack = useNativeButtonSet().back;
  const items = data?.items ?? [];
  const count = data?.count ?? 0;

  // Список открылся под пальцем, строки сдвинулись или раздел под закрытым списком уже свой: повтор нажатия гасится.
  useDoublePress((target) => Boolean(bell.current?.contains(target) || panel.current?.contains(target)));

  function openList() {
    shown.current = new Set(idsOf(items));
    awaited.current = true;
    setUndo([]);
    setCleared(false);
    forgetFailure();
    setOpen(true);
    onOpen?.();
    void load(true);
    if (phone) haptic.selection();
  }

  useEffect(() => {
    if (!open || !awaited.current) return;
    awaited.current = false;
    received?.items.forEach((one) => shown.current.add(one.id));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [received]);

  function close(toBell = true) {
    if (!open) return;
    setOpen(false);
    setUndo([]);
    const seen = idsOf(items.filter((one) => one.state === "new" && shown.current.has(one.id)));
    if (seen.length) void act("seen", seen);
    if (toBell) bell.current?.focus({ preventScroll: true });
  }
  const closing = useRef(close);
  closing.current = close;
  useBackButton(open && phone ? close : null, 1);

  const moved = useRef(moves);
  useEffect(() => {
    if (moved.current === moves) return;
    moved.current = moves;
    closing.current(false);
  }, [moves]);

  useEffect(() => {
    if (!open) return undefined;
    heading.current?.focus({ preventScroll: true });
    const onKey = (event: globalThis.KeyboardEvent) => { if (event.key === "Escape") closing.current(); };
    document.addEventListener("keydown", onKey);
    const stop = phone ? holdScreen() : leaveOutside();
    return () => {
      document.removeEventListener("keydown", onKey);
      stop();
    };
  }, [open, phone]);

  // Кабинет: под списком ничего не прокручивается и фокуса не берёт. Материал догрузился под ним, и фокус остаётся в
  // списке; карточка сигнала встаёт поверх списка, ей можно, и колокольчику тоже: на нём фокус, когда список закрыли.
  function holdScreen() {
    const unlock = lockScroll();
    const onFocus = (event: FocusEvent) => {
      const target = event.target as Element;
      if (target !== bell.current && !target.closest('[aria-modal="true"]')) heading.current?.focus({ preventScroll: true });
    };
    document.addEventListener("focusin", onFocus);
    return () => {
      document.removeEventListener("focusin", onFocus);
      unlock();
    };
  }

  // Сайт: нажатие мимо закрывает список. Сообщение внизу не мимо: оно и о списке. Нажатие в рамку с PDF до страницы не
  // доходит, о нём говорит окно, которое потеряло фокус.
  function leaveOutside() {
    const onDown = (event: PointerEvent) => {
      const target = event.target as Element;
      if (!panel.current?.contains(target) && !bell.current?.contains(target) && !target.closest(".toastRegion")) closing.current(false);
    };
    // Кому ушёл фокус, не все браузеры знают в самый момент потери.
    const onBlur = () => window.setTimeout(() => { if (document.activeElement instanceof HTMLIFrameElement) closing.current(false); });
    document.addEventListener("pointerdown", onDown);
    window.addEventListener("blur", onBlur);
    return () => {
      document.removeEventListener("pointerdown", onDown);
      window.removeEventListener("blur", onBlur);
    };
  }

  // Убирает сразу, ответа не ждёт; сервер отказал, и строки встают на место.
  function remove(ids: number[]) {
    const at = [...due, ...rest].findIndex((one) => one.id === ids[0]);
    setCleared(true);
    setUndo((now) => [...now, ids]);
    void act("remove", ids).then((done) => {
      if (done) return;
      setUndo((now) => now.filter((one) => one !== ids));
      showToast(FAILED, "error");
    });
    // Строки больше нет: фокус на той, что встала на её место, а не в никуда.
    window.requestAnimationFrame(() => {
      const buttons = [...(panel.current?.querySelectorAll<HTMLButtonElement>(".ntRemove") ?? [])];
      (buttons[Math.min(at, buttons.length - 1)] ?? heading.current)?.focus({ preventScroll: true });
    });
  }

  // Кнопка «Повторить» уходит вместе с полосой сбоя: фокус ждёт ответа на заголовке.
  function retry() {
    heading.current?.focus({ preventScroll: true });
    void load(true);
  }

  function putBack() {
    const ids = undo[undo.length - 1];
    if (!ids) return;
    setUndo((now) => now.slice(0, -1));
    if (undo.length === 1) heading.current?.focus({ preventScroll: true });
    void act("restore", ids).then((done) => {
      if (done) return;
      setUndo((now) => [...now, ids]);
      showToast(FAILED, "error");
    });
  }

  function go(url: string) {
    close(false);
    onGo(url);
  }

  const due = items.filter((one) => one.state === "due");
  const rest = items.filter((one) => one.state !== "due");
  const fresh = rest.filter((one) => one.state === "new").length;
  const nearest = [...due].sort((a, b) => (a.deadline ?? "").localeCompare(b.deadline ?? ""))[0]?.until;
  const grouped = due.length > 0 && rest.length > 0;
  const rows = (list: Notice[]) => (
    <ul>
      {list.map((one) => (
        <NoticeRow key={one.id} notice={one} now={data?.now ?? one.at} phone={phone} grouped={grouped} onGo={go} onRemove={() => remove([one.id])} />
      ))}
    </ul>
  );
  const last = undo[undo.length - 1];
  const removed = last ? (last.length > 1 ? "Список очищен" : "Уведомление убрано") : "";
  const named = (number: number) => (number ? `Уведомления, ждут внимания ${number}` : "Уведомления, новых нет");

  const list = (
    <section ref={panel} id={panelId} role={phone ? "dialog" : "region"} aria-modal={phone || undefined} aria-labelledby={titleId}
      className={["ntPanel", phone ? "ntPanelPhone" : "", presence.leaving ? "leaving" : ""].filter(Boolean).join(" ")}
      onKeyDown={phone ? (event) => holdFocus(event, panel.current) : undefined}>
      <header className="ntHead">
        {/* В Telegram «Назад» своя, в его шапке. */}
        {phone && !nativeBack ? (
          <button type="button" className="ntIconButton" aria-label="Назад" title="Назад" onClick={() => close()}><Icon name="left" /></button>
        ) : null}
        <h2 id={titleId} ref={heading} tabIndex={-1}>Уведомления</h2>
        {items.length ? (
          <button type="button" className="ntTextButton" onClick={() => remove(idsOf(items))}>Очистить список</button>
        ) : null}
        {phone ? null : (
          <button type="button" className="ntIconButton" aria-label="Закрыть уведомления" title="Закрыть" onClick={() => close()}><Icon name="cross" /></button>
        )}
      </header>
      <div className="ntBody">
        {failed ? (
          <div className="ntFailed" role="alert">
            <span>Не удалось загрузить уведомления</span>
            <button type="button" className="ghostButton compactButton" onClick={retry}>Повторить</button>
          </div>
        ) : null}
        {!data && !failed ? <LoadingState label="Загружаем уведомления" onRetry={retry} /> : null}
        {grouped ? <h3>Нужно сделать<span>{due.length > 1 ? "ближайший срок" : "срок"} {nearest}</span></h3> : null}
        {due.length ? rows(due) : null}
        {grouped ? <h3>К сведению<span>{fresh ? `${fresh} ${plural(fresh, "новое", "новых", "новых")}` : "новых нет"}</span></h3> : null}
        {rest.length ? rows(rest) : null}
        {data && !items.length ? <Empty cleared={cleared} isAdmin={isAdmin} /> : null}
      </div>
      {/* Место для диктора стоит в списке заранее: слова, которые пришли вместе с ним, он может пропустить. */}
      <span className="srOnly" role="status">{removed ? <span key={undo.length}>{removed}</span> : null}</span>
      {removed ? (
        <footer className="ntUndo">
          <span>{removed}</span>
          <button type="button" className="ntTextButton" onClick={putBack}>Вернуть</button>
        </footer>
      ) : null}
    </section>
  );

  return (
    <>
      <button ref={bell} type="button" className={phone ? "ntBell ntBellPhone" : "ntBell"} aria-label={named(count)} title="Уведомления"
        aria-expanded={open} aria-controls={open ? panelId : undefined} onClick={() => (open ? close() : openList())}>
        <span key={rise.times} className={rise.times ? "ntGlyph ntRing" : "ntGlyph"}>
          <Icon name="bell" />
          {count ? <span className="ntCount" aria-hidden="true">{count}</span> : null}
        </span>
      </button>
      {/* Диктор объявляет число, когда оно выросло; уменьшение видно по самой кнопке. */}
      <span className="srOnly ntSaid" role="status">{rise.times ? <span key={rise.times}>{named(rise.count)}</span> : null}</span>
      {presence.mounted ? (phone ? createPortal(list, document.body) : list) : null}
    </>
  );
}

function Empty({ cleared, isAdmin }: { cleared: boolean; isAdmin: boolean }) {
  return (
    <div className="ntEmpty">
      <b>{cleared ? "Список пуст" : "Уведомлений пока нет"}</b>
      <p>
        {isAdmin
          ? "Сюда придут срок закрытия выпуска, предложения правил, неполадки источников, новые выпуски и решения по\u00a0вашим материалам."
          : "Сюда придут новый выпуск, решение по вашему материалу и срок закрытия выпуска, если вы отмечаете карточки."}
      </p>
    </div>
  );
}
