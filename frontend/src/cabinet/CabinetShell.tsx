import { Fragment, useEffect, useRef, useState, type ReactNode } from "react";
import { updateProfile, type Profile } from "../api/cabinet";
import type { User } from "../api/types";
import { useSettingsButton } from "../telegram/buttons";
import { haptic } from "../telegram/webApp";
import { deviceTimezone } from "./deviceTimezone";
import { FeedbackJournalPage } from "../features/feedbackJournal/FeedbackJournalPage";
import { leaveAddress } from "../app/address";
import { FeedTab, type Segment } from "./FeedTab";
import { IssuesTab } from "./IssuesTab";
import { MaterialsPage } from "../features/materials/MaterialsPage";
import { Notifications } from "../features/notifications/Notifications";
import { MineTab } from "./MineTab";
import { flushInterest, queueInterest } from "./interestQueue";
import { screenLabel } from "../app/screens";

// Кабинет: платформа в телефонной раскладке. Внизу вкладки «Лента», «Материалы», «Профиль», «Выпуски», у администратора ещё
// «Решения» (раздел «Обратная связь»); остальных разделов для компьютера здесь нет. Смена вкладки без движения
// содержимого, вкладка подсвечивается.

export type CabinetTab = "feed" | "materials" | "mine" | "issues" | "decisions";

// segment: что открыто в «Ленте» (бизнес-лента, радар или «Конференции»).
export type CabinetStart = { tab: CabinetTab; card: number | null; unrated: boolean; form: boolean; segment?: Segment };

// Адрес раздела сайта в телефонной раскладке (ссылка, кнопка уведомления): та же вкладка. «Открыть платформу» из Telegram
// ведёт в «Профиль».
const SCREEN_TABS = new Map([["mine", "mine"], ["colleague-materials", "materials"], ["my-materials", "materials"],
  ["documents", "materials"], ["issues", "issues"], ["digest", "issues"], ["feedback-journal", "decisions"],
  ["industry-events", "events"], ["signal-radar", "radar"]]);

export function screenStart(search = typeof window !== "undefined" ? window.location.search : ""): string | null {
  return SCREEN_TABS.get(new URLSearchParams(search).get("screen") ?? "") ?? null;
}

// Параметр запуска из ссылки в кабинет: «s123» карточка, «f123» карточка сразу с формой оценки (кнопка «Ещё» под
// постом канала сигналов), «unrated» режим «Не оценено мной», «radar» радар и «events» «Конференции» в «Ленте», имя вкладки.
export function startFrom(param: string | null): CabinetStart {
  const card = param?.match(/^([sf])(\d{1,12})$/);
  if (card) return { tab: "feed", card: Number(card[2]), unrated: false, form: card[1] === "f" };
  if (param === "unrated") return { tab: "feed", card: null, unrated: true, form: false };
  if (param === "radar") return { tab: "feed", card: null, unrated: false, form: false, segment: "technology" };
  if (param === "events") return { tab: "feed", card: null, unrated: false, form: false, segment: "events" };
  if (param === "materials" || param === "mine" || param === "issues" || param === "decisions") {
    return { tab: param, card: null, unrated: false, form: false };
  }
  return { tab: "feed", card: null, unrated: false, form: false };
}

// Подписи вкладок те же, что у этих разделов в меню сайта: одно имя у одного места. Имя раздела «Обратная связь» в пятую
// вкладку узкого экрана не помещается: вкладка названа по делу, которое там ждёт.
const TABS: Array<{ id: CabinetTab; label: string; adminOnly?: boolean }> = [
  { id: "feed", label: "Лента" },
  { id: "materials", label: screenLabel("colleague-materials") },
  { id: "mine", label: screenLabel("mine") },
  { id: "issues", label: "Выпуски" },
  { id: "decisions", label: "Решения", adminOnly: true },
];

type Props = {
  user: User;
  isAdmin: boolean;
  hypothesisEnabled: boolean;
  start: CabinetStart;
  onUnauthorized: () => void;
  onLogout: () => void;
  onProfile: (profile: Profile) => void;
  showToast: (text: string, tone?: "default" | "error") => void;
  toastRegion: ReactNode;
};

export function CabinetShell({ user, isAdmin, hypothesisEnabled, start: entry, onUnauthorized, onLogout, onProfile, showToast,
  toastRegion }: Props) {
  const tabs = TABS.filter((item) => isAdmin || !item.adminOnly);
  // С чего начата вкладка: вход в кабинет или последний переход из уведомления (visit: сколько их было, вкладка с каждым
  // показывается заново).
  const [start, setStart] = useState(entry);
  const [visit, setVisit] = useState(0);
  // Сколько раз сменили вкладку, в том числе «Настройками» в меню Telegram.
  const [moves, setMoves] = useState(0);
  const [tab, setTab] = useState<CabinetTab>(tabs.some((item) => item.id === start.tab) ? start.tab : "feed");
  const [openCard, setOpenCard] = useState<number | null>(start.card);
  const mainRef = useRef<HTMLElement>(null);
  useSettingsButton(() => switchTab("mine"));

  useEffect(() => {
    queueInterest({ kind: "open_cabinet" });
    void flushInterest();
    // Тихие часы бота по поясу человека: пояс берётся с устройства и сохраняется молча, если он другой.
    const zone = deviceTimezone();
    if (zone && zone !== user.timezone) {
      updateProfile({ timezone: zone }).then((body) => onProfile(body.profile)).catch(() => undefined);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function switchTab(next: CabinetTab) {
    if (next !== tab) haptic.selection();
    // Человек ушёл сам: место из адреса и лента, с которой начат заход, больше не действуют.
    leaveAddress();
    setStart((now) => ({ ...now, segment: undefined }));
    setMoves((times) => times + 1);
    setTab(next);
    window.requestAnimationFrame(() => mainRef.current?.focus({ preventScroll: true }));
  }

  function openNotice(url: string) {
    const next = startFrom(screenStart(url));
    switchTab(next.tab);
    // Данные запуска Telegram лежат в адресе после решётки: адрес меняется без них.
    window.history.replaceState(null, "", `${url}${window.location.hash}`);
    setStart(next);
    setOpenCard(next.card);
    setVisit((times) => times + 1);
    window.scrollTo(0, 0);
  }

  let content: ReactNode = null;
  if (tab === "decisions") {
    content = <FeedbackJournalPage onUnauthorized={onUnauthorized} showToast={showToast} />;
  } else if (tab === "feed") {
    content = (
      <FeedTab key={openCard ?? "feed"} user={user} isAdmin={isAdmin} hypothesisEnabled={hypothesisEnabled}
        onUnauthorized={onUnauthorized} showToast={showToast} openCard={openCard}
        startUnrated={start.unrated && openCard === start.card} startForm={start.form && openCard === start.card}
        startSegment={openCard === start.card ? start.segment : undefined} />
    );
  } else if (tab === "materials") {
    content = (
      <MaterialsPage isAdmin={isAdmin} onUnauthorized={onUnauthorized} showToast={showToast}
        onOpenCard={(signalId) => {
          setOpenCard(signalId);
          switchTab("feed");
        }} />
    );
  } else if (tab === "mine") {
    content = (
      <MineTab onUnauthorized={onUnauthorized} onLogout={onLogout} onProfile={onProfile} showToast={showToast}
        botUsername={user.bot_username ?? null} channelUrl={user.signal_channel_url ?? null} />
    );
  } else {
    content = <IssuesTab onUnauthorized={onUnauthorized} showToast={showToast} />;
  }

  return (
    <div className={user.notifications ? "cabinet cabinetWithBell" : "cabinet"}>
      <a className="skipLink" href="#main-content">Перейти к содержимому</a>
      {user.notifications ? (
        <div className="cabinetBell">
          <Notifications phone isAdmin={isAdmin} moves={moves} onGo={openNotice} onUnauthorized={onUnauthorized} showToast={showToast} />
        </div>
      ) : null}
      <main id="main-content" ref={mainRef} className="cabinetContent" tabIndex={-1}><Fragment key={visit}>{content}</Fragment></main>
      <nav className="cabinetTabs" aria-label="Разделы кабинета">
        {tabs.map((item) => (
          <button key={item.id} type="button" className={item.id === tab ? "cabinetTab active" : "cabinetTab"}
            aria-current={item.id === tab ? "page" : undefined} onClick={() => switchTab(item.id)}>
            <TabIcon tab={item.id} />
            <span>{item.label}</span>
          </button>
        ))}
      </nav>
      {toastRegion}
    </div>
  );
}

function TabIcon({ tab }: { tab: CabinetTab }) {
  const common = { width: 22, height: 22, viewBox: "0 0 22 22", fill: "none", stroke: "currentColor", strokeWidth: 1.7,
    "aria-hidden": true, strokeLinecap: "round" as const, strokeLinejoin: "round" as const };
  if (tab === "feed") {
    return <svg {...common}><rect x="3.5" y="4" width="15" height="5" /><rect x="3.5" y="12" width="15" height="6" /></svg>;
  }
  if (tab === "materials") {
    return <svg {...common}><path d="M6 3.5h7l4 4v11H6z" /><path d="M13 3.5v4h4M9 12h5M9 15h5" /></svg>;
  }
  if (tab === "decisions") {
    return <svg {...common}><path d="M4 5.5h14v10H11l-4 3v-3H4z" /><path d="m8 10.5 2 2 4-4" /></svg>;
  }
  if (tab === "mine") {
    return <svg {...common}><circle cx="11" cy="8" r="3.5" /><path d="M4.5 18.5c.6-3.3 3.2-5 6.5-5s5.9 1.7 6.5 5" /></svg>;
  }
  return <svg {...common}><path d="M5 3.5h12v15l-6-3.5-6 3.5z" /></svg>;
}
