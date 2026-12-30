import type { Profile } from "../api/cabinet";
import { MaterialsTab } from "../cabinet/MaterialsTab";
import { MineTab } from "../cabinet/MineTab";
import { CompanyDescriptionPage } from "../features/companies/CompanyDescriptionPage";
import { CompanyParentsPage } from "../features/companies/CompanyParentsPage";
import { DigestPage } from "../features/digest/DigestPage";
import { ExchangeJournalPage } from "../features/exchangeJournal/ExchangeJournalPage";
import { FeedbackJournalPage } from "../features/feedbackJournal/FeedbackJournalPage";
import { JobsPage } from "../features/jobs/JobsPage";
import { MaintenancePage } from "../features/maintenance/MaintenancePage";
import { MaterialsPage } from "../features/materials/MaterialsPage";
import { ScoringPage } from "../features/scoring/ScoringPage";
import { SignalRadarPage } from "../features/signals/SignalRadarPage";
import { SourcesPage } from "../features/sources/SourcesPage";
import { TagsPage } from "../features/tags/TagsPage";
import { SocietiesPage } from "../features/users/SocietiesPage";
import { UsersPage } from "../features/users/UsersPage";
import { ADMIN_SCREENS, type ScreenId } from "./screens";
import { lazy, Suspense } from "react";
import { LoadingState } from "../features/shared/ScreenState";
import { ErrorBoundary } from "./ErrorBoundary";

// «Статистика» грузится отдельным куском: в нём библиотека графиков и карта мира, остальным экранам они не нужны.
const StatisticsPage = lazy(() => import("../features/statistics/StatisticsPage").then((module) => ({
  default: module.StatisticsPage })));

// «Конференции» тоже отдельным куском: в нём карты России по регионам и мира.
const IndustryEventsPage = lazy(() => import("../features/industryEvents/IndustryEventsPage").then((module) => ({
  default: module.IndustryEventsPage })));

type Props = {
  screen: ScreenId;
  isAdmin: boolean;
  hypothesisEnabled: boolean;
  userId: number;
  email: string;
  onUnauthorized: () => void;
  onLogout: () => void;
  onProfile: (profile: Profile) => void;
  onSessionChange: () => void;
  botUsername: string | null;
  channelUrl: string | null;
  showToast: (text: string, tone?: "default" | "error") => void;
};

// Экран сайта по пункту меню. Участнику экраны администратора не открываются и по прямой ссылке ?screen=.
export function ScreenContent(props: Props) {
  const { screen, isAdmin, hypothesisEnabled, onUnauthorized, showToast } = props;
  const common = { onUnauthorized, showToast };
  if (!isAdmin && ADMIN_SCREENS.has(screen)) {
    return (
      <section className="screenStack">
        <header className="screenHeader">
          <div><h1>Нет доступа</h1></div>
        </header>
        <section className="panel">
          <div className="emptyState">Раздел доступен только администратору. Обратитесь к администратору системы.</div>
        </section>
      </section>
    );
  }
  switch (screen) {
    case "sources":
      return <SourcesPage {...common} />;
    case "colleague-materials":
    case "documents":
      return <MaterialsPage {...common} isAdmin={isAdmin} />;
    // Лента и радар: один экран в двух витринах. Ключ, экран: при переходе между ними состояние (фильтры, выборка)
    // не переезжает из одной витрины в другую.
    case "signal-radar":
    case "business-feed":
      return (
        <SignalRadarPage key={screen} {...common} isAdmin={isAdmin} hypothesisEnabled={hypothesisEnabled}
          showcase={screen === "business-feed" ? "business" : "technology"} />
      );
    case "digest":
      return <DigestPage {...common} isAdmin={isAdmin} hypothesisEnabled={hypothesisEnabled} />;
    case "feedback-journal":
      return <FeedbackJournalPage {...common} />;
    case "exchange-journal":
      return <ExchangeJournalPage {...common} />;
    case "scoring":
      return <ScoringPage {...common} />;
    case "tags":
      return <TagsPage {...common} />;
    case "company-parents":
      return <CompanyParentsPage {...common} />;
    case "company-description":
      return hypothesisEnabled ? <CompanyDescriptionPage {...common} /> : null;
    case "jobs":
      return <JobsPage {...common} />;
    case "maintenance":
      return <MaintenancePage {...common} />;
    case "users":
      return <UsersPage {...common} currentUserId={props.userId} onOwnRoleChange={props.onSessionChange} />;
    case "statistics":
      return (
        // Кусок экрана после выката может смениться: старая вкладка получит понятный отказ, а не белый экран.
        <ErrorBoundary title="Статистика не загрузилась. Обновите страницу">
          <Suspense fallback={<LoadingState label="Загружаем статистику" onRetry={() => window.location.reload()} />}>
            <StatisticsPage {...common} />
          </Suspense>
        </ErrorBoundary>
      );
    case "industry-events":
      return (
        <ErrorBoundary title="Раздел «Конференции» не загрузился. Обновите страницу">
          <Suspense fallback={<LoadingState label="Загружаем конференции" onRetry={() => window.location.reload()} />}>
            <IndustryEventsPage {...common} email={props.email} />
          </Suspense>
        </ErrorBoundary>
      );
    case "mine":
      return (
        <MineTab {...common} onLogout={props.onLogout} onProfile={props.onProfile} botUsername={props.botUsername}
          channelUrl={props.channelUrl} />
      );
    case "my-materials":
      return <MaterialsTab {...common} isAdmin={isAdmin} />;
    case "societies":
      return <SocietiesPage {...common} />;
  }
  return null;
}
