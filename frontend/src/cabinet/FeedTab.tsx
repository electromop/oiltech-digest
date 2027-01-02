import { lazy, Suspense, useEffect, useLayoutEffect, useRef, useState } from "react";
import { leaveAddress } from "../app/address";
import { ErrorBoundary } from "../app/ErrorBoundary";
import { listSignals } from "../api/signals";
import type { User } from "../api/types";
import { LoadingState } from "../features/shared/ScreenState";
import { SignalRadarPage } from "../features/signals/SignalRadarPage";
import { haptic } from "../telegram/webApp";

// «Лента» кабинета: обе витрины и «Конференции» переключателем сверху; экран витрины тот же, что на сайте, в телефонной
// раскладке. «Конференции» грузятся отдельным куском: в нём карты.
const PhoneIndustryEvents = lazy(() => import("../features/industryEvents/PhoneIndustryEvents").then((module) => ({
  default: module.PhoneIndustryEvents })));

type Props = {
  user: User;
  isAdmin: boolean;
  hypothesisEnabled: boolean;
  onUnauthorized: () => void;
  showToast: (text: string, tone?: "default" | "error") => void;
  openCard?: number | null;
  startUnrated?: boolean;
  startForm?: boolean;
  startSegment?: Segment;
};

export type Segment = "business" | "technology" | "events";

// Полное имя радара рядом с двумя другими не помещается: на экране короткое, диктору полное.
const SEGMENTS: { id: Segment; label: string; name?: string }[] = [
  { id: "business", label: "Бизнес-лента" },
  { id: "technology", label: "Радар", name: "Технологический радар" },
  { id: "events", label: "Конференции" },
];

export function FeedTab({ user, isAdmin, hypothesisEnabled, onUnauthorized, showToast, openCard = null,
  startUnrated = false, startForm = false, startSegment = "business" }: Props) {
  const [segment, setSegment] = useState<Segment>(startSegment);
  // Карточка сигнала, открытая из «Конференций». Раздел под ней не закрывается: «Назад» возвращает к той же строке.
  const [fromEvents, setFromEvents] = useState<number | null>(null);
  const place = useRef<{ top: number; focus: Element | null } | null>(null);
  const inEvents = segment === "events";

  useLayoutEffect(() => {
    if (!inEvents || !place.current) return;
    const { top, focus } = place.current;
    place.current = null;
    window.scrollTo(0, top);
    if (focus instanceof HTMLElement) focus.focus({ preventScroll: true });
  }, [inEvents]);

  function turn(next: Segment) {
    leaveAddress();
    if (next !== "events") place.current = null;
    setSegment(next);
    setFromEvents(null);
  }

  // Ссылка в кабинет на карточку: в какой она витрине, говорит выборка бизнес-ленты по номеру.
  useEffect(() => {
    if (!openCard) return;
    let cancelled = false;
    listSignals({ showcase: "business", q: `#${openCard}`, month: "all", limit: 1, evidenceLimit: 0 })
      .then((rows) => {
        if (!cancelled && !rows.some((row) => row.id === openCard)) setSegment((now) => (now === "business" ? "technology" : now));
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [openCard]);

  return (
    <div className="cabinetFeed">
      <div className="cabinetSegment cabinetSegmentFit" role="group" aria-label="Витрина">
        {SEGMENTS.map((item) => (
          <button key={item.id} type="button" aria-pressed={segment === item.id} aria-label={item.name}
            className={segment === item.id ? "cabinetSegmentButton active" : "cabinetSegmentButton"}
            onClick={() => {
              if (segment === item.id) return;
              haptic.selection();
              turn(item.id);
            }}>
            {item.label}
          </button>
        ))}
      </div>
      {inEvents || fromEvents ? (
        <div hidden={!inEvents}>
          <ErrorBoundary title="Раздел «Конференции» не загрузился. Обновите страницу">
            <Suspense fallback={<LoadingState label="Загружаем конференции" onRetry={() => window.location.reload()} />}>
              <PhoneIndustryEvents onUnauthorized={onUnauthorized} showToast={showToast}
                onOpenCard={(signal) => {
                  place.current = { top: window.scrollY, focus: document.activeElement };
                  setFromEvents(signal.id);
                  setSegment(signal.showcase);
                }} />
            </Suspense>
          </ErrorBoundary>
        </div>
      ) : null}
      {inEvents ? null : (
        <SignalRadarPage
          key={fromEvents ?? segment}
          showcase={segment}
          cabinet
          isAdmin={isAdmin}
          hypothesisEnabled={hypothesisEnabled}
          onUnauthorized={onUnauthorized}
          showToast={showToast}
          botUsername={user.bot_username}
          openCard={fromEvents ?? openCard}
          onCardClosed={fromEvents ? () => turn("events") : undefined}
          openForm={startForm && !fromEvents}
          startUnrated={startUnrated && !fromEvents}
        />
      )}
    </div>
  );
}
