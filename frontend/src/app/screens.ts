// Экраны сайта: имена, меню, права и адреса ?screen=<id>.

export type ScreenId =
  | "business-feed" | "signal-radar" | "digest" | "documents" | "colleague-materials" | "sources" | "scoring" | "tags" | "users" | "jobs"
  | "maintenance" | "company-parents" | "company-description" | "statistics" | "feedback-journal" | "exchange-journal"
  | "mine" | "my-materials" | "societies" | "industry-events";

// Экраны только для администратора (настройка источников/скоринга/тегов, пользователи, операции).
export const ADMIN_SCREENS = new Set<ScreenId>([
  "sources", "scoring", "tags", "users", "jobs", "maintenance",
  // Список «дочка → мать» правят, как теги, только админы (сервер: require_admin).
  "company-parents",
  // Описание Компании для агента гипотезы (#162): права как у тегов (ADR 0004).
  "company-description",
  // Статистика сводная (видно работу КАЖДОГО пользователя), решение владельца:
  // раздел только для администраторов. Серверный гейт на /api/stats/period тоже
  // require_admin: фронтовый гейт без серверного: это дыра (аудит изоляции 24.07).
  "statistics",
  // Журнал обмена с потребителем выпуска (#198): только учётке, которой его открыл сервер (user.exchange_journal).
  "exchange-journal",
  // Список обществ ведёт администратор.
  "societies",
]);

export type ScreenDef = {
  id: ScreenId;
  label: string;
};

export type NavGroup = {
  label: string;
  screens: ScreenId[];
};

export const screens: ScreenDef[] = [
  {
    id: "business-feed",
    // #97 (спека #93): бизнес-сигналы карточками, как радар: одна карточка на событие, публикации снизу.
    label: "Бизнес-лента",
  },
  {
    id: "digest",
    label: "Месячный дайджест",
  },
  {
    id: "signal-radar",
    // «Радар сигналов» → «Технологический радар» по документу заказчика (19.09), как в MVP-1.
    label: "Технологический радар",
  },
  {
    id: "industry-events",
    // #263: отраслевые мероприятия, предстоящие и прошедшие с их сигналами. Список ведёт администратор, видят все.
    label: "Конференции",
  },
  {
    id: "feedback-journal",
    // #189 (спека #187): журнал ОС обеих витрин, недельный срез, решения по предложениям и настройки контура.
    label: "Обратная связь",
  },
  {
    id: "exchange-journal",
    // #198 (спека #197): пакеты для потребителя выпуска, их состав и состояние, дозагрузка по номерам.
    label: "Журнал обмена",
  },
  {
    id: "colleague-materials",
    // Один раздел «Материалы» (решение владельца 23.10): материалы из бота Telegram и документы, внесённые на
    // платформе; у каждой записи видно, откуда она. Прежний адрес ?screen=documents ведёт сюда же.
    label: "Материалы",
  },
  {
    id: "sources",
    label: "Источники",
  },
  {
    id: "scoring",
    label: "Скоринг",
  },
  {
    id: "tags",
    label: "Теги",
  },
  {
    id: "company-parents",
    // Решение владельца 20.10: фильтр «всё про компанию» показывает и дочерние компании по этому списку «дочка →
    // мать». Компании из новостей, не общества Компании: на отбор, баллы и выпуск список не влияет.
    label: "Группы компаний",
  },
  {
    id: "company-description",
    // #162: по этому тексту агент «Гипотеза для Компании» (#163) понимает, для кого пишет.
    label: "Описание Компании",
  },
  {
    id: "users",
    label: "Пользователи",
  },
  {
    id: "statistics",
    label: "Статистика",
  },
  // Разделы кабинета на сайте: профиль (учётка и связка с Telegram) и свои материалы с формой отправки. Выпуски закрытых
  // месяцев живут только в кабинете, на сайте их заменяет архив «Месячного дайджеста».
  { id: "mine", label: "Профиль" },
  { id: "my-materials", label: "Материалы" },
  { id: "societies", label: "Общества" },
];

export const navGroups: NavGroup[] = [
  {
    label: "Работа",
    screens: ["business-feed", "signal-radar", "industry-events", "digest", "colleague-materials", "feedback-journal", "exchange-journal"],
  },
  {
    label: "Telegram-аккаунт",
    screens: ["mine", "my-materials"],
  },
  {
    // Списки для людей и фильтров («Группы компаний», «Общества») живут здесь же, отдельной группы у них нет: агенты
    // их не читают, справочники «Отбора» и «Карточки», которые задают работу агентов, живут в коде.
    label: "Настройки",
    screens: ["sources", "scoring", "tags", "company-description", "company-parents", "societies"],
  },
  {
    label: "Администрирование",
    screens: ["users", "statistics"],
  },
];

// Экраны, адресуемые через ?screen=<id>: после обновления страницы экран остаётся тем же, ссылку можно переслать
// (участнику экран администратора по ссылке не открывается, ScreenContent). jobs/maintenance в меню нет (служебные,
// только по ссылке). ?screen=documents (прежний раздел документов) ведёт в «Материалы». «Описания Компании» здесь
// нет: при выключенном разделе гипотезы экрана нет совсем.
export const URL_ADDRESSABLE: ScreenId[] = ["jobs", "maintenance", "sources", "signal-radar", "business-feed", "digest", "colleague-materials",
  // Значок «Правка участника ждёт решения» на карточке ведёт сюда: ?screen=feedback-journal&action=….
  "feedback-journal", "exchange-journal", "mine", "my-materials", "industry-events",
  "scoring", "tags", "company-parents", "societies", "users", "statistics"];

// Первый экран: «Бизнес-лента».
export const DEFAULT_SCREEN: ScreenId = "business-feed";


function screenFromUrl(): ScreenId | null {
  const value = new URLSearchParams(window.location.search).get("screen");
  // Прежние «Материалы» (загрузка документов): теперь часть общего раздела «Материалы».
  if (value === "documents") return "colleague-materials";
  // Ссылка из бота на вкладку кабинета «Выпуски», открытая на компьютере: архив выпусков в дайджесте.
  if (value === "issues") return "digest";
  return URL_ADDRESSABLE.find((id) => id === value) ?? null;
}

export function initialScreenFromUrl(): ScreenId {
  return screenFromUrl() ?? DEFAULT_SCREEN;
}
