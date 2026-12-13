import { useEffect, useState } from "react";
import { listSignals } from "../api/signals";
import type { User } from "../api/types";
import { SignalRadarPage } from "../features/signals/SignalRadarPage";
import { haptic } from "../telegram/webApp";

// «Лента» кабинета: обе витрины с теми же названиями, что на сайте, переключателем сверху; экран витрины тот же, что
// на сайте, в телефонной раскладке.

type Props = {
  user: User;
  isAdmin: boolean;
  hypothesisEnabled: boolean;
  onUnauthorized: () => void;
  showToast: (text: string, tone?: "default" | "error") => void;
  openCard?: number | null;
  startUnrated?: boolean;
  startForm?: boolean;
};

const SHOWCASES = [
  { id: "business", label: "Бизнес-лента" },
  { id: "technology", label: "Технологический радар" },
] as const;

export function FeedTab({ user, isAdmin, hypothesisEnabled, onUnauthorized, showToast, openCard = null,
  startUnrated = false, startForm = false }: Props) {
  const [showcase, setShowcase] = useState<"business" | "technology">("business");

  // Ссылка в кабинет на карточку: в какой она витрине, говорит выборка бизнес-ленты по номеру.
  useEffect(() => {
    if (!openCard) return;
    let cancelled = false;
    listSignals({ showcase: "business", q: `#${openCard}`, month: "all", limit: 1, evidenceLimit: 0 })
      .then((rows) => {
        if (!cancelled && !rows.some((row) => row.id === openCard)) setShowcase("technology");
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [openCard]);

  return (
    <div className="cabinetFeed">
      <div className="cabinetSegment" role="group" aria-label="Витрина">
        {SHOWCASES.map((item) => (
          <button key={item.id} type="button" aria-pressed={showcase === item.id}
            className={showcase === item.id ? "cabinetSegmentButton active" : "cabinetSegmentButton"}
            onClick={() => {
              if (showcase === item.id) return;
              haptic.selection();
              setShowcase(item.id);
            }}>
            {item.label}
          </button>
        ))}
      </div>
      <SignalRadarPage
        key={showcase}
        showcase={showcase}
        cabinet
        isAdmin={isAdmin}
        hypothesisEnabled={hypothesisEnabled}
        onUnauthorized={onUnauthorized}
        showToast={showToast}
        botUsername={user.bot_username}
        openCard={openCard}
        openForm={startForm}
        startUnrated={startUnrated}
      />
    </div>
  );
}
