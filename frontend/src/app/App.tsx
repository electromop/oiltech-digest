import { Fragment, useEffect, useLayoutEffect, useRef, useState } from "react";
import { ApiError, setCabinetToken, setClientPlace } from "../api/client";
import { getSession, logout } from "../api/auth";
import { telegramLogout } from "../api/cabinet";
import type { Profile } from "../api/cabinet";
import type { User } from "../api/types";
import { CabinetShell, screenStart, startFrom, type CabinetStart } from "../cabinet/CabinetShell";
import { LinkScreen } from "../cabinet/LinkScreen";
import { SocietyPrompt } from "../cabinet/SocietyPrompt";
import { ConfirmHost } from "../features/shared/confirm";
import { enableInterest } from "../cabinet/interestQueue";
import { Notifications } from "../features/notifications/Notifications";
import { useNarrowScreen } from "../features/signals/useNarrowScreen";
import { inTelegram, launchData, setupTelegram, startParam } from "../telegram/webApp";
import { enterFromTelegram, startOf, type TelegramGate } from "../cabinet/telegramEntry";
import { applyMotion, applyTheme, storedPreference, watchSystemTheme } from "../theme/theme";
import { ScreenIcon, MenuIcon, UtilityIcon } from "./icons";
import { NavIcon } from "./NavIcon";
import type { NavIconHandle } from "./NavIcon";
import { ADMIN_SCREENS, DEFAULT_SCREEN, initialScreenFromUrl, navGroups, screens, URL_ADDRESSABLE, type ScreenId } from "./screens";
import { AuthScreen } from "./AuthScreen";
import { ScreenContent } from "./ScreenContent";
import { ToastRegion } from "./ToastRegion";

// Обычное уведомление держится 4 с (каталог движения кабинета), ошибка до закрытия.
const TOAST_MS = 4000;

// Сохранённый «Профиль» в учётке сессии: имя, общество, тема и часовой пояс.
function withProfile(current: User | null, profile: Profile): User | null {
  if (!current) return current;
  return { ...current, display_name: profile.display_name, society_id: profile.society_id, theme: profile.theme,
    timezone: profile.timezone ?? current.timezone };
}

export function App() {
  const [activeScreen, setActiveScreen] = useState<ScreenId>(initialScreenFromUrl);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  // Мобильное меню (до 1056px): кнопка в шапке раскрывает список разделов поверх экрана.
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  // Значок раздела в боковом меню проигрывается при нажатии на раздел (и на открытый тоже), не при загрузке страницы.
  const iconRefs = useRef<Partial<Record<ScreenId, NavIconHandle | null>>>({});
  const menuButtonRef = useRef<HTMLButtonElement>(null);
  const mainRef = useRef<HTMLElement>(null);
  const [user, setUser] = useState<User | null>(null);
  const [authLoading, setAuthLoading] = useState(true);
  const [toast, setToast] = useState<{ text: string; tone: "default" | "error" } | null>(null);
  // Кабинет в Telegram без сессии: почему (номер не связан, подпись устарела) и можно ли ввести код связки; с чего
  // начать после входа.
  const [gate, setGate] = useState<TelegramGate | null>(null);
  const relogging = useRef(false);
  // Переходов из уведомлений: раздел, даже уже открытый, показывается заново и сам читает из адреса, что открыть.
  const [visit, setVisit] = useState(0);
  const [cabinetStart, setCabinetStart] = useState<CabinetStart>(() => startFrom(startParam() ?? screenStart()));
  // Телефонная раскладка: в Telegram всегда, в браузере на узком экране.
  const narrowScreen = useNarrowScreen();
  const phone = inTelegram() || narrowScreen;
  // Раскладка сменилась (телефон повернули, окно сузили): другая открывается тем разделом, который в адресе.
  const [layout, setLayout] = useState(phone);
  if (layout !== phone) {
    setLayout(phone);
    if (phone) setCabinetStart(startFrom(screenStart()));
    else setActiveScreen(initialScreenFromUrl());
  }
  const isAdmin = (user?.role ?? "user") === "admin";
  // Раздел «Гипотеза для Компании» (сессия, hypothesis_enabled): выключен решением владельца 22.11, тогда нет ни экрана
  // «Описание Компании» (текст нужен только агенту гипотезы), ни гипотезы на карточке и в «Дайджесте».
  const hypothesisEnabled = user?.hypothesis_enabled === true;
  // Экран включён: одна проверка и для меню, и для показа. «Журнал обмена» есть только у учётки, которой его открыл сервер.
  const screenEnabled = (screenId: ScreenId) => (screenId !== "company-description" || hypothesisEnabled)
    && (screenId !== "exchange-journal" || user?.exchange_journal === true);
  // Закрытый раздел по прямой ссылке ведёт себя как незнакомый адрес: первый экран, имени раздела нет нигде.
  const shownScreen = screenEnabled(activeScreen) ? activeScreen : DEFAULT_SCREEN;
  const active = screens.find((screen) => screen.id === shownScreen) ?? screens[0];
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


  // Обычное уведомление уходит само через 4 с; ошибка остаётся, пока её не закроют:
  // за 4 с текст ошибки не всегда успевают прочитать.
  useEffect(() => {
    if (!toast || toast.tone === "error") return;
    const timer = window.setTimeout(() => setToast(null), TOAST_MS);
    return () => window.clearTimeout(timer);
  }, [toast]);

  // Заголовок вкладки браузера называет текущий экран.
  useEffect(() => {
    document.title = user ? `${active.label} · OilTech Digest` : inTelegram() ? "Кабинет · OilTech Digest" : "Вход · OilTech Digest";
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

  const currentScreen = (
    <ScreenContent screen={shownScreen} isAdmin={isAdmin} hypothesisEnabled={hypothesisEnabled}
      macCollector={user?.mac_collector === true}
      userId={Number(user?.id ?? 0)} email={user?.email ?? ""} onUnauthorized={resetSession} onLogout={() => void handleLogout()}
      showToast={showToast} botUsername={user?.bot_username ?? null} channelUrl={user?.signal_channel_url ?? null}
      onProfile={(profile) => setUser((current) => withProfile(current, profile))}
      onSessionChange={() => void loadSession()} />
  );

  function switchScreen(screenId: ScreenId) {
    setActiveScreen(screenId);
    setMobileNavOpen(false);
    iconRefs.current[screenId]?.play();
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

  function openNotice(url: string) {
    window.history.replaceState(null, "", url);
    setActiveScreen(initialScreenFromUrl());
    setMobileNavOpen(false);
    setVisit((times) => times + 1);
    window.scrollTo(0, 0);
    window.requestAnimationFrame(() => mainRef.current?.focus({ preventScroll: true }));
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

  // Уведомления и окно подтверждения платформы: одно на приложение, рядом с уведомлениями в любой раскладке; там же
  // один раз вопрос об обществе, пока оно не выбрано.
  const toastRegion = (
    <>
      <ToastRegion toast={toast} onClose={() => setToast(null)} />
      <ConfirmHost />
      {user ? (
        <SocietyPrompt userId={user.id} societyId={user.society_id} showToast={showToast}
          hold={phone && cabinetStart.card !== null}
          onChosen={(profile) => setUser((current) => (current ? { ...current, society_id: profile.society_id } : current))} />
      ) : null}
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
        onProfile={(profile) => setUser((current) => withProfile(current, profile))}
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
          {user.notifications ? (
            <Notifications isAdmin={isAdmin} onOpen={() => setMobileNavOpen(false)} onGo={openNotice} onUnauthorized={resetSession} showToast={showToast} />
          ) : null}
          <span className="shellUser" title={user.email}>{user.email}</span>
          <button type="button" className="shellHeaderButton" onClick={() => void handleLogout()}>
            <UtilityIcon kind="logout" collapsed={false} />
            Выйти
          </button>
        </div>
      </header>

      <aside className="sidebar" aria-label="Разделы">
        <div className="sidebarGroups">
          {navGroups.map((group, index) => {
            const visibleScreens = group.screens.filter(screenInMenu);
            if (!visibleScreens.length) return null;
            return (
            <section className="sidebarGroup" key={group.label}>
              <div className="sidebarSection" id={`nav-group-${index}`}>{group.label}</div>
              <nav className="nav" aria-labelledby={`nav-group-${index}`}>
                {visibleScreens.map((screenId) => {
                  const screen = screens.find((item) => item.id === screenId);
                  if (!screen) return null;
                  return (
                    <button
                      key={screen.id}
                      type="button"
                      className={screen.id === shownScreen ? "navButton active" : "navButton"}
                      onClick={() => switchScreen(screen.id)}
                      title={sidebarCollapsed ? screen.label : undefined}
                      aria-current={screen.id === shownScreen ? "page" : undefined}
                    >
                      <span className="navButtonIcon" aria-hidden="true">
                        <NavIcon ref={(handle) => { iconRefs.current[screen.id] = handle; }} screenId={screen.id} />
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

      <main id="main-content" ref={mainRef} className="content" tabIndex={-1}><Fragment key={visit}>{currentScreen}</Fragment></main>
      {/* Мобильное меню: те же группы, что в боковой навигации. */}
      <nav id="mobile-nav" className="mobileNav" aria-label="Разделы">
        {navGroups.map((group, index) => {
          const visibleScreens = group.screens.filter(screenInMenu);
          if (!visibleScreens.length) return null;
          return (
            <section className="mobileNavGroup" key={group.label} role="group" aria-labelledby={`mobile-nav-group-${index}`}>
              <div className="sidebarSection" id={`mobile-nav-group-${index}`}>{group.label}</div>
              {visibleScreens.map((screenId) => {
                const screen = screens.find((item) => item.id === screenId);
                if (!screen) return null;
                return (
                  <button
                    key={screen.id}
                    type="button"
                    className={screen.id === shownScreen ? "mobileNavButton active" : "mobileNavButton"}
                    onClick={() => switchScreen(screen.id)}
                    aria-current={screen.id === shownScreen ? "page" : undefined}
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
