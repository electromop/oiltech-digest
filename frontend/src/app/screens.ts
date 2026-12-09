// Экраны сайта: имена, меню, права и адреса ?screen=<id>.

export type ScreenId =
  | "business-feed" | "signal-radar" | "digest" | "documents" | "colleague-materials" | "sources" | "scoring" | "tags" | "users" | "jobs"
  | "maintenance" | "company-parents" | "company-description" | "statistics" | "feedback-journal" | "exchange-journal"
  | "mine" | "my-materials" | "issues" | "societies";

// Экраны только для администратора (настройка источников/скоринга/тегов, пользователи, операции).
export const ADMIN_SCREENS = new Set<ScreenId>([
  "sources", "scoring", "tags", "users", "jobs", "maintenance",
  // Список «дочка → мать» правят, как теги, только админы (сервер: require_admin).
  "company-parents",
  // Описание Компании для агента гипотезы (#162): права как у тегов (ADR 0004).
  "company-description",
  // Статистика сводная (видно работу КАЖДОГО пользователя), решение владельца:
  // раздел только для администраторов. Серверный гейт на /api/stats/monthly тоже
  // require_admin: фронтовый гейт без серверного: это дыра (аудит изоляции 24.07).
  "statistics",
  // Журнал обмена с потребителем выпуска (#198): только администратору, сервер участнику отвечает 403.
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
    // мать». Компании из новостей, не общества Компании: 22.11 экран переименован из «Дочерних обществ» и перенесён
    // в «Справочники» (решение владельца: на отбор, баллы и выпуск список не влияет).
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
  // Разделы кабинета есть и на сайте: настройки учётки, свои материалы с путём, выпуски закрытых месяцев.
  { id: "mine", label: "Моё" },
  { id: "my-materials", label: "Мои материалы" },
  { id: "issues", label: "Выпуски" },
  { id: "societies", label: "Общества" },
];

export const navGroups: NavGroup[] = [
  {
    label: "Работа",
    screens: ["business-feed", "signal-radar", "digest", "colleague-materials", "feedback-journal", "exchange-journal"],
  },
  {
    label: "Моё",
    screens: ["mine", "my-materials", "issues"],
  },
  {
    label: "Настройки",
    screens: ["sources", "scoring", "tags", "company-description"],
  },
  {
    // «Справочники» в меню (решение владельца 22.11): списки для людей и фильтров, агенты их не читают. Справочники
    // «Отбора» и «Карточки», которые задают работу агентов, живут в коде, а не здесь.
    label: "Справочники",
    screens: ["company-parents", "societies"],
  },
  {
    label: "Администрирование",
    screens: ["users", "statistics"],
  },
];

// Экраны, адресуемые через ?screen=<id>. jobs/maintenance в меню нет (служебные, только по ссылке).
// ?screen=documents (прежний раздел документов) ведёт в «Материалы».
export const URL_ADDRESSABLE: ScreenId[] = ["jobs", "maintenance", "sources", "signal-radar", "business-feed", "digest", "colleague-materials",
  // Значок «ждёт решения в журнале» на карточке ведёт сюда: ?screen=feedback-journal&signal=…&action=… (#189).
  "feedback-journal", "exchange-journal", "mine", "my-materials", "issues"];

// Первый экран: «Бизнес-лента».
const DEFAULT_SCREEN: ScreenId = "business-feed";


function screenFromUrl(): ScreenId | null {
  const value = new URLSearchParams(window.location.search).get("screen");
  // Прежние «Материалы» (загрузка документов): теперь часть общего раздела «Материалы».
  if (value === "documents") return "colleague-materials";
  return URL_ADDRESSABLE.find((id) => id === value) ?? null;
}

export function initialScreenFromUrl(): ScreenId {
  return screenFromUrl() ?? DEFAULT_SCREEN;
}
