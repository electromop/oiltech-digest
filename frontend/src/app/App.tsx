import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { ApiError, setCabinetToken, setClientPlace } from "../api/client";
import { getSession, logout } from "../api/auth";
import { telegramLogout } from "../api/cabinet";
import type { User } from "../api/types";
import { CabinetShell, screenStart, startFrom, type CabinetStart } from "../cabinet/CabinetShell";
import { IssuesTab } from "../cabinet/IssuesTab";
import { LinkScreen } from "../cabinet/LinkScreen";
import { ConfirmHost } from "../features/shared/confirm";
import { MaterialsTab } from "../cabinet/MaterialsTab";
import { MineTab } from "../cabinet/MineTab";
import { enableInterest } from "../cabinet/interestQueue";
import { SocietiesPage } from "../features/users/SocietiesPage";
import { useNarrowScreen } from "../features/signals/useNarrowScreen";
import { inTelegram, launchData, setupTelegram, startParam } from "../telegram/webApp";
import { enterFromTelegram, startOf, type TelegramGate } from "../cabinet/telegramEntry";
import { applyMotion, applyTheme, storedPreference, watchSystemTheme } from "../theme/theme";
import { CompanyDescriptionPage } from "../features/companies/CompanyDescriptionPage";
import { CompanyParentsPage } from "../features/companies/CompanyParentsPage";
import { DigestPage } from "../features/digest/DigestPage";
import { ExchangeJournalPage } from "../features/exchangeJournal/ExchangeJournalPage";
import { FeedbackJournalPage } from "../features/feedbackJournal/FeedbackJournalPage";
import { JobsPage } from "../features/jobs/JobsPage";
import { MaterialsPage } from "../features/materials/MaterialsPage";
import { StatisticsPage } from "../features/statistics/StatisticsPage";
import { MaintenancePage } from "../features/maintenance/MaintenancePage";
import { ScoringPage } from "../features/scoring/ScoringPage";
import { SignalRadarPage } from "../features/signals/SignalRadarPage";
import { SourcesPage } from "../features/sources/SourcesPage";
import { TagsPage } from "../features/tags/TagsPage";
import { UsersPage } from "../features/users/UsersPage";
import { ScreenIcon, MenuIcon, UtilityIcon } from "./icons";
import { ADMIN_SCREENS, initialScreenFromUrl, navGroups, screens, URL_ADDRESSABLE, type ScreenId } from "./screens";
import { AuthScreen } from "./AuthScreen";
import { ToastRegion } from "./ToastRegion";

export function App() {
  const [activeScreen, setActiveScreen] = useState<ScreenId>(initialScreenFromUrl);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  // Мобильное меню (до 1056px): кнопка в шапке раскрывает список разделов поверх экрана.
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const menuButtonRef = useRef<HTMLButtonElement>(null);
  const mainRef = useRef<HTMLElement>(null);
  const [user, setUser] = useState<User | null>(null);
  const [authLoading, setAuthLoading] = useState(true);
  const [toast, setToast] = useState<{ text: string; tone: "default" | "error" } | null>(null);
  // Кабинет в Telegram без сессии: почему (номер не связан, подпись устарела) и можно ли ввести код связки; с чего
  // начать после входа.
  const [gate, setGate] = useState<TelegramGate | null>(null);
  const relogging = useRef(false);
  const [cabinetStart, setCabinetStart] = useState<CabinetStart>(() => startFrom(startParam() ?? screenStart()));
  // Телефонная раскладка: в Telegram всегда, в браузере на узком экране.
  const narrowScreen = useNarrowScreen();
  const phone = inTelegram() || narrowScreen;
  const active = screens.find((screen) => screen.id === activeScreen) ?? screens[0];
  const isAdmin = (user?.role ?? "user") === "admin";
  // Раздел «Гипотеза для Компании» (сессия, hypothesis_enabled): выключен решением владельца 22.11, тогда нет ни экрана
  // «Описание Компании» (текст нужен только агенту гипотезы), ни гипотезы на карточке и в «Дайджесте».
  const hypothesisEnabled = user?.hypothesis_enabled === true;
  // Экран включён: одна проверка и для меню, и для показа.
  const screenEnabled = (screenId: ScreenId) => screenId !== "company-description" || hypothesisEnabled;
  // Пункт меню виден, если экран включён и роль пускает; «Обратную связь» участнику может закрыть настройка контура
  // ОС (16.11).
  const screenInMenu = (screenId: ScreenId) => screenEnabled(screenId) && (isAdmin
    || (!ADMIN_SCREENS.has(screenId) && (screenId !== "feedback-journal" || user?.feedback_tab !== false)));

  useEffect(() => {
    // Тема и движение до первого ответа сервера: последний выбор хранит браузер, в Telegram его тема. main.tsx ставит
    // их ещё до первой отрисовки; здесь повтор, чтобы приложение не зависело от точки входа (тесты отрисовывают App).
    applyTheme(storedPreference());
    applyMotion();
    const stopTelegram = setupTelegram(() => applyTheme(storedPreference()));
    const stopSystem = watchSystemTheme(() => applyTheme(storedPreference()));
    void loadSession();
    return () => {
      stopTelegram();
      stopSystem();
    };
  }, []);

  // Место событий интереса и тема из учётки. Эффекты раскладки идут раньше обычных эффектов всех экранов: первое
  // событие кабинета («открыл кабинет») уходит из эффекта его оболочки и должно застать очередь включённой и место
  // уже выставленным.
  useLayoutEffect(() => {
    setClientPlace(phone ? "cabinet" : "site");
  }, [phone]);
  useLayoutEffect(() => {
    enableInterest(Boolean(user));
    if (user?.theme) applyTheme(user.theme);
  }, [user?.id, user?.theme]);


  // Обычное уведомление уходит само через 2,8 с; ошибка остаётся, пока её не закроют:
  // за 2,8 с текст ошибки не всегда успевают прочитать.
  useEffect(() => {
    if (!toast || toast.tone === "error") return;
    const timer = window.setTimeout(() => setToast(null), 2800);
    return () => window.clearTimeout(timer);
  }, [toast]);

  // Заголовок вкладки браузера называет текущий экран.
  useEffect(() => {
    document.title = user ? `${active.label} · OilTech Digest` : "Вход · OilTech Digest";
  }, [user, active.label]);

  // Escape закрывает мобильное меню и возвращает фокус на кнопку меню.
  useEffect(() => {
    if (!mobileNavOpen) return;
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setMobileNavOpen(false);
        menuButtonRef.current?.focus();
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [mobileNavOpen]);

  // У каждого экрана своя ветка ниже; null только до первой из них.
  let currentScreen: ReactNode = null;

  if (activeScreen === "sources") {
    currentScreen = <SourcesPage onUnauthorized={resetSession} showToast={showToast} />;
  }

  if (activeScreen === "colleague-materials" || activeScreen === "documents") {
    currentScreen = <MaterialsPage onUnauthorized={resetSession} showToast={showToast} isAdmin={isAdmin} />;
  }

  // Лента и радар: один экран в двух витринах. Ключ, экран: при переходе между ними состояние
  // (фильтры, выборка) не переезжает из одной витрины в другую.
  if (activeScreen === "signal-radar" || activeScreen === "business-feed") {
    currentScreen = (
      <SignalRadarPage
        key={activeScreen}
        onUnauthorized={resetSession}
        showToast={showToast}
        isAdmin={isAdmin}
        showcase={activeScreen === "business-feed" ? "business" : "technology"}
        hypothesisEnabled={hypothesisEnabled}
      />
    );
  }

  if (activeScreen === "digest") {
    currentScreen = (
      <DigestPage onUnauthorized={resetSession} showToast={showToast} isAdmin={isAdmin}
        hypothesisEnabled={hypothesisEnabled} />
    );
  }

  if (activeScreen === "feedback-journal") {
    currentScreen = <FeedbackJournalPage onUnauthorized={resetSession} showToast={showToast} isAdmin={isAdmin} />;
  }

  if (activeScreen === "exchange-journal") {
    currentScreen = <ExchangeJournalPage onUnauthorized={resetSession} showToast={showToast} />;
  }

  if (activeScreen === "scoring") {
    currentScreen = <ScoringPage onUnauthorized={resetSession} showToast={showToast} />;
  }

  if (activeScreen === "tags") {
    currentScreen = <TagsPage onUnauthorized={resetSession} showToast={showToast} />;
  }

  if (activeScreen === "company-parents") {
    currentScreen = <CompanyParentsPage onUnauthorized={resetSession} showToast={showToast} />;
  }

  if (activeScreen === "company-description" && screenEnabled(activeScreen)) {
    currentScreen = <CompanyDescriptionPage onUnauthorized={resetSession} showToast={showToast} />;
  }

  if (activeScreen === "jobs") {
    currentScreen = <JobsPage onUnauthorized={resetSession} showToast={showToast} />;
  }

  if (activeScreen === "maintenance") {
    currentScreen = <MaintenancePage onUnauthorized={resetSession} showToast={showToast} />;
  }

  if (activeScreen === "users") {
    currentScreen = <UsersPage onUnauthorized={resetSession} showToast={showToast} currentUserId={Number(user?.id ?? 0)} />;
  }

  if (activeScreen === "statistics") {
    currentScreen = <StatisticsPage onUnauthorized={resetSession} showToast={showToast} />;
  }

  if (activeScreen === "mine") {
    currentScreen = (
      <MineTab onUnauthorized={resetSession} onLogout={() => void handleLogout()} showToast={showToast}
        onProfile={(profile) => setUser((current) => (current ? {
          ...current, display_name: profile.display_name, society_id: profile.society_id, theme: profile.theme,
        } : current))} />
    );
  }

  if (activeScreen === "my-materials") {
    currentScreen = <MaterialsTab isAdmin={isAdmin} onUnauthorized={resetSession} showToast={showToast} />;
  }

  if (activeScreen === "issues") {
    currentScreen = <IssuesTab onUnauthorized={resetSession} showToast={showToast} />;
  }

  if (activeScreen === "societies") {
    currentScreen = <SocietiesPage onUnauthorized={resetSession} showToast={showToast} />;
  }

  // Защита: не-админ не должен видеть админ-экраны даже по прямой ссылке ?screen=.
  if (!isAdmin && ADMIN_SCREENS.has(activeScreen)) {
    currentScreen = (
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

  function switchScreen(screenId: ScreenId) {
    setActiveScreen(screenId);
    setMobileNavOpen(false);
    // Переход по меню переносит фокус на экран: клавиатура и чтение с экрана начинают
    // с нового содержимого, а не с конца меню.
    window.requestAnimationFrame(() => mainRef.current?.focus({ preventScroll: true }));
    if (URL_ADDRESSABLE.includes(screenId)) {
      window.history.replaceState(null, "", `?screen=${screenId}`);
      return;
    }
    if (URL_ADDRESSABLE.some((id) => window.location.search.includes(`screen=${id}`))) {
      window.history.replaceState(null, "", window.location.pathname || "/");
    }
  }

  async function loadSession() {
    try {
      setAuthLoading(true);
      // В Telegram только вход по подписи данных запуска: номер связан, токен кабинета; нет, отказ с путём связки.
      // Входа почтой и паролем в Telegram нет. Подпись старше часа сервер всё равно не примет: её не шлём.
      if (inTelegram()) {
        const entry = await enterFromTelegram();
        if ("session" in entry) {
          setCabinetToken(entry.session.token);
          setCabinetStart(entry.start);
          setGate(null);
          setUser(entry.session.user);
        } else {
          setGate(entry.gate);
          setUser(null);
        }
        return;
      }
      const payload = await getSession();
      setUser(payload.user);
    } catch (error) {
      if (!(error instanceof ApiError) || error.status !== 401) {
        showToast(error instanceof Error ? error.message : "Не удалось загрузить сессию", "error");
      }
      setUser(null);
    } finally {
      setAuthLoading(false);
    }
  }


  // Сброс сессии при 401: данные экранов живут в самих экранах и уходят вместе с ними.
  function resetSession() {
    // Токен кабинета истёк (12 часов) или сессию закрыли: в Telegram входим заново по подписи, если она свежая. Пачка
    // ответов 401 с одного экрана даёт один повторный вход, а не по входу на каждый запрос.
    setCabinetToken(null);
    setUser(null);
    if (!inTelegram() || relogging.current) return;
    relogging.current = true;
    void loadSession().finally(() => {
      relogging.current = false;
    });
  }

  async function handleLogout() {
    try {
      if (user?.session_kind === "cabinet") {
        await telegramLogout();
        setCabinetToken(null);
        setUser(null);
        void loadSession();
        return;
      }
      await logout();
      setUser(null);
      showToast("Сессия завершена");
    } catch (error) {
      showToast(error instanceof Error ? error.message : "Не удалось выйти", "error");
    }
  }

  function showToast(text: string, tone: "default" | "error" = "default") {
    setToast({ text, tone });
  }

  // Уведомления и окно подтверждения платформы: одно на приложение, рядом с уведомлениями в любой раскладке.
  const toastRegion = (
    <>
      <ToastRegion toast={toast} onClose={() => setToast(null)} />
      <ConfirmHost />
    </>
  );

  if (authLoading) {
    return (
      <div className="splashScreen" role="status">
        <span className="spinnerReact" aria-hidden="true" />
        Проверяем сессию…
      </div>
    );
  }

  if (!user && gate !== null && inTelegram()) {
    return (
      <div className="authShellReact">
        <LinkScreen
          initData={launchData()}
          reason={gate.reason}
          reopen={gate.reopen}
          confirm={gate.confirm}
          code={gate.code}
          showToast={showToast}
          onLinked={(response) => {
            setCabinetToken(response.token);
            setCabinetStart(startOf(response));
            setGate(null);
            setUser(response.user);
            showToast("Telegram связан с учёткой");
          }}
        />
        {toastRegion}
      </div>
    );
  }

  if (user && phone) {
    return (
      <CabinetShell
        user={user}
        isAdmin={isAdmin}
        hypothesisEnabled={hypothesisEnabled}
        start={cabinetStart}
        onUnauthorized={resetSession}
        onLogout={() => void handleLogout()}
        onProfile={(profile) => setUser((current) => (current ? {
          ...current, display_name: profile.display_name, society_id: profile.society_id, theme: profile.theme,
        } : current))}
        showToast={showToast}
        toastRegion={toastRegion}
      />
    );
  }

  if (!user) {
    return (
      <AuthScreen
        showToast={showToast}
        toastRegion={toastRegion}
        onEnter={(entered, message) => {
          setUser(entered);
          showToast(message);
        }}
      />
    );
  }

  const shellClass = ["shell", sidebarCollapsed ? "sidebarCollapsed" : "", mobileNavOpen ? "mobileNavOpen" : ""].filter(Boolean).join(" ");

  return (
    <div className={shellClass}>
      <a className="skipLink" href="#main-content">Перейти к содержимому</a>
      <header className="shellHeader">
        <button
          ref={menuButtonRef}
          type="button"
          className="shellMenuButton"
          aria-label={mobileNavOpen ? "Закрыть меню разделов" : "Открыть меню разделов"}
          aria-expanded={mobileNavOpen}
          aria-controls="mobile-nav"
          onClick={() => setMobileNavOpen((value) => !value)}
        >
          <MenuIcon open={mobileNavOpen} />
        </button>
        <div className="brand">
          <span className="brandTitle">OilTech Digest</span>
          <span className="brandSubtitle">Админ-панель</span>
        </div>
        <div className="shellHeaderActions">
          <span className="shellUser" title={user.email}>{user.email}</span>
          <button type="button" className="shellHeaderButton" onClick={() => void handleLogout()}>
            <UtilityIcon kind="logout" collapsed={false} />
            Выйти
          </button>
        </div>
      </header>

      <aside className="sidebar" aria-label="Разделы">
        <div className="sidebarGroups">
          {navGroups.map((group) => {
            const visibleScreens = group.screens.filter(screenInMenu);
            if (!visibleScreens.length) return null;
            return (
            <section className="sidebarGroup" key={group.label}>
              <div className="sidebarSection">{group.label}</div>
              <nav className="nav">
                {visibleScreens.map((screenId) => {
                  const screen = screens.find((item) => item.id === screenId);
                  if (!screen) return null;
                  return (
                    <button
                      key={screen.id}
                      type="button"
                      className={screen.id === activeScreen ? "navButton active" : "navButton"}
                      onClick={() => switchScreen(screen.id)}
                      title={sidebarCollapsed ? screen.label : undefined}
                      aria-current={screen.id === activeScreen ? "page" : undefined}
                    >
                      <span className="navButtonIcon" aria-hidden="true">
                        <ScreenIcon screenId={screen.id} />
                      </span>
                      <span className="navButtonLabel">{screen.label}</span>
                    </button>
                  );
                })}
              </nav>
            </section>
            );
          })}
        </div>

        <div className="sidebarBottom">
          <div className="sidebarUtilityActions">
            <button
              type="button"
              className="navButton utilityButton"
              onClick={() => setSidebarCollapsed((value) => !value)}
              aria-label={sidebarCollapsed ? "Развернуть сайдбар" : "Свернуть сайдбар"}
              title={sidebarCollapsed ? "Развернуть сайдбар" : undefined}
            >
              <span className="navButtonIcon" aria-hidden="true">
                <UtilityIcon kind="toggle" collapsed={sidebarCollapsed} />
              </span>
              <span className="navButtonLabel">{sidebarCollapsed ? "Развернуть меню" : "Свернуть меню"}</span>
            </button>
          </div>
        </div>
      </aside>

      <main id="main-content" ref={mainRef} className="content" tabIndex={-1}>{currentScreen}</main>
      {/* Мобильное меню: те же группы, что в боковой навигации. */}
      <nav id="mobile-nav" className="mobileNav" aria-label="Разделы">
        {navGroups.map((group) => {
          const visibleScreens = group.screens.filter(screenInMenu);
          if (!visibleScreens.length) return null;
          return (
            <section className="mobileNavGroup" key={group.label}>
              <div className="sidebarSection">{group.label}</div>
              {visibleScreens.map((screenId) => {
                const screen = screens.find((item) => item.id === screenId);
                if (!screen) return null;
                return (
                  <button
                    key={screen.id}
                    type="button"
                    className={screen.id === activeScreen ? "mobileNavButton active" : "mobileNavButton"}
                    onClick={() => switchScreen(screen.id)}
                    aria-current={screen.id === activeScreen ? "page" : undefined}
                  >
                    <span className="mobileNavIcon" aria-hidden="true">
                      <ScreenIcon screenId={screen.id} />
                    </span>
                    <span className="mobileNavLabel">{screen.label}</span>
                  </button>
                );
              })}
            </section>
          );
        })}
      </nav>
      <div className="mobileNavScrim" aria-hidden="true" onClick={() => setMobileNavOpen(false)} />
      {toastRegion}
    </div>
  );
}
