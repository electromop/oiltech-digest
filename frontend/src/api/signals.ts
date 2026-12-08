import { apiFetch } from "./client";
import type { IssueMaterialPatch, Signal, SignalFeedbackBlock, SignalFeedbackPayload, SignalPatch } from "./types";

// Витрина (#95): технологический радар или бизнес-лента: сигналы категории «бизнес».
export type SignalShowcase = "technology" | "business";

// Выборка экрана радара: на сервере, по всей базе (замечание заказчика 19.09): поиск,
// тема, решение платформы, период «Поступил» (даты ГГГГ-ММ-ДД по Москве) и балл.
export type SignalFilters = {
  // Без витрины: технологический радар.
  showcase?: SignalShowcase;
  q?: string;
  maturity?: string;
  theme?: string;
  since?: string;
  until?: string;
  minScore?: number;
  maxScore?: number;
  // Отсеянные и скрытые (не на радаре): только админу (решение владельца 05.10).
  hidden?: boolean;
  // Раздел отклонённого «кто убрал → причина» (#130, только админу): вместо витрины: его публикации.
  section?: string;
  // Атрибуты карточки (#97): значение справочника или «не определено»; компания: под любым из её имён.
  eventType?: string;
  region?: string;
  technologyClass?: string;
  technologyMaturity?: string;
  company?: string;
  tile?: SignalTile;
  // Страна (#137): имя справочника стран; сервер ищет и по стране события, и по стране участника.
  country?: string;
  // Наличие ОС (задача владельца 03.11): есть ли у карточки блоки ОС, «Оценки людей» на ней; правило у сервера.
  feedback?: SignalFeedbackFilter;
  // Способ сбора: коды списка /api/signals/dictionaries, несколько сразу, сервер берёт любой из них.
  collectedVia?: string[];
  // Месяц витрины, тот же, что у выпуска: «ГГГГ-ММ» или «all» (все месяцы); без него сервер берёт текущий по Москве.
  month?: string;
  // «Не оценено мной»: карточки без моей отметки ОС.
  unrated?: boolean;
};

export type SignalFeedbackFilter = "with" | "without";

// Плашка над списком (решение владельца 23.10): по нажатию: список тех же карточек, что она посчитала.
export type SignalTile = "new_7d" | "in_digest" | "with_feedback";

// По баллу (как раньше), «сначала новые»: по дате «Поступил», по баллу по возрастанию.
export type SignalSort = "score_desc" | "date_desc" | "score_asc";

export type SignalQuery = SignalFilters & {
  sort?: SignalSort;
  limit?: number;
  offset?: number;
  evidenceLimit?: number;
};

function filterParams(filters: SignalFilters) {
  const params = new URLSearchParams();
  if (filters.showcase) params.set("showcase", filters.showcase);
  if (filters.q) params.set("q", filters.q);
  if (filters.maturity) params.set("maturity", filters.maturity);
  if (filters.theme) params.set("theme", filters.theme);
  if (filters.since) params.set("since", filters.since);
  if (filters.until) params.set("until", filters.until);
  if (filters.minScore != null) params.set("min_score", String(filters.minScore));
  if (filters.maxScore != null) params.set("max_score", String(filters.maxScore));
  if (filters.hidden) params.set("hidden", "true");
  if (filters.section) params.set("section", filters.section);
  if (filters.eventType) params.set("event_type", filters.eventType);
  if (filters.region) params.set("region", filters.region);
  if (filters.technologyClass) params.set("technology_class", filters.technologyClass);
  if (filters.technologyMaturity) params.set("technology_maturity", filters.technologyMaturity);
  if (filters.company) params.set("company", filters.company);
  if (filters.tile) params.set("tile", filters.tile);
  if (filters.country) params.set("country", filters.country);
  if (filters.feedback) params.set("feedback", filters.feedback);
  for (const code of filters.collectedVia ?? []) params.append("collected_via", code);
  if (filters.month) params.set("month", filters.month);
  if (filters.unrated) params.set("unrated", "true");
  return params;
}

// Справочники карточки сигнала (#97): значения фильтров атрибутов по полям карточки (параметры
// /api/signals); «не определено»: тоже значение фильтра, оно не входит в справочник.
export type SignalDictionaries = {
  event_type: string[];
  region: string[];
  technology_class: string[];
  technology_maturity: string[];
  // Подсказки к полю «Компания»: канонические имена справочника алиасов.
  companies: string[];
  // Значения фильтра «Страна» (#137): имена справочника стран у кода.
  country: string[];
  // Значения фильтра «Способ сбора»: коды параметра collected_via и подписи, в порядке списка на экране.
  collected_via: SignalChoice[];
  // Что можно вписать, возвращая отклонённое (#132): коды и подписи справочника «Отбора».
  otbor_return?: SignalReturnChoices;
  // Темы радара (13 тематик заказчика): значения поля «Атрибуты сигнала» формы ОС.
  themes?: string[];
};

export type SignalChoice = { code: string; label: string };

export type SignalReturnChoices = {
  industry: SignalChoice[];
  oilfield_relevance: SignalChoice[];
  category: SignalChoice[];
};

export function getSignalDictionaries() {
  return apiFetch<SignalDictionaries>("/api/signals/dictionaries");
}

export function listSignals(query: SignalQuery = {}) {
  const params = filterParams(query);
  params.set("limit", String(query.limit ?? 100));
  params.set("evidence_limit", String(query.evidenceLimit ?? 5));
  if (query.sort) params.set("sort", query.sort);
  if (query.offset) params.set("offset", String(query.offset));
  return apiFetch<Signal[]>(`/api/signals?${params.toString()}`);
}

// Числа над списком: по всему радару и по текущей выборке; тематики: для фильтра «Тема»
// (только тематики заказчика: ранние карточки со свободной темой сервер сюда не кладёт).
export type SignalSummary = {
  total: number;
  // Плитки: по всему радару, поиск их не меняет; «в дайджесте»: выбор этого пользователя.
  new_7d: number;
  in_digest: number;
  with_feedback: number;
  merged: number;
  // «Отклонённые» (#130): все разделы отклонённого одним числом, одно в обеих лентах; только админу.
  rejected?: number;
  matching: number;
  // Группы тем текущей выборки за месяц (без фильтра темы): число карточек и средний балл; «Без темы» последней.
  themes: Array<{ theme: string; count: number; avg_score?: number | null }>;
  // Выбранный месяц («ГГГГ-ММ»), null: все месяцы.
  month?: string | null;
  // Месяцы для выбора, новые первыми; open_until: у прошлого месяца, пока он открыт для отметок, последний день окна.
  months?: SignalMonth[];
  // Фильтр «всё про компанию»: кого он показывает: сама компания первой, затем её дочки по списку
  // «дочка → мать» (экран «Группы компаний»). Без фильтра по компании поля нет.
  company_group?: string[];
  // Сколько в той же выборке карточек без моей отметки ОС («Не оценено мной: N»).
  unrated?: number | null;
};

export type SignalMonth = { month: string; open: boolean; open_until: string | null };

export function getSignalSummary(filters: SignalFilters = {}) {
  const params = filterParams(filters).toString();
  return apiFetch<SignalSummary>(params ? `/api/signals/summary?${params}` : "/api/signals/summary");
}

export function updateSignal(signalId: number, payload: SignalPatch) {
  return apiFetch<{ ok: boolean }>(`/api/signals/${signalId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

// Здоровье поиска последнего ежедневного прогона, только админу (/api/signals/search-health): в скольких
// темах поиск GPT не ответил и первая ошибка (signal_discovery._search_health).
export type SignalSearchHealth = {
  run_id: number;
  job_id: number | null;
  run_at: string | null;
  status: string;
  signals: number | null;
  topics: number;
  failed: number;
  first_error: string | null;
};

// Возврат отклонённого (#132): поля «Отбора», которые вписывает человек, коды справочника «Отбора».
export type SignalReturnPayload = {
  industry: string;
  oilfield_relevance: string;
  oilfield_application: string;
  signal_category: string;
};

export function returnSignal(signalId: number, payload: SignalReturnPayload) {
  return apiFetch<{ ok: boolean }>(`/api/signals/${signalId}/return`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getSignalSearchHealth() {
  return apiFetch<{ search_health: SignalSearchHealth | null }>("/api/signals/search-health");
}

// Итог отметки ОС (#188): одна форма у любой карточки, один путь записи. applied: явные действия применены сразу
// (отметка администратора); у остальных отметка только записана и видна блоком.
export type SignalFeedbackResult = {
  ok: boolean;
  event_id: number;
  applied: boolean;
  // Сохранённый блок ОС (#130): экран добавляет его в список на карточке, не перечитывая витрину. Применённая правка без
  // оценки, причины и комментария не блок: null, счётчик ОС не растёт (03.11).
  block?: SignalFeedbackBlock | null;
  // «Не тот блок» (#132): новая категория сигнала: он уже в другой витрине, баллы пересчитываются; не сменилась: почему.
  recategorized?: string;
  recategorize_refused?: string;
  // «Дубль»: склеена ли карточка с главной; не склеена: почему (выбрана «в дайджест», главной нет).
  merged?: boolean;
  merge_refused?: string;
  // «Не релевантно» и «Шум»: убрана ли карточка в «Убрано людьми»; не убрана: почему.
  removed?: boolean;
  remove_refused?: string;
  // ОС v2: склейка с раньше поступившей: главная и та, что стала дублем (бывает, что это не карточка отметки).
  merged_into?: number;
  merged_signal?: number;
  // Сколько атрибутов из поля «Атрибуты сигнала» легло; что ждёт модели (подгонка текста, пересчёт баллов, агент ОС);
  // что не применено и почему.
  attributes?: number;
  pending?: Array<"fit" | "scores" | "agent">;
  refused?: Array<{ field: string; label: string; reason: string }>;
  // Отметка участника, которая что-то поменяла бы: правка ждёт решения администратора (ОС v2); правки нет (карточка в
  // выпуске закрытого месяца): почему.
  participant_edit?: { id: number; status: string; fields: string[] };
  edit_refused?: string;
};

export function createSignalFeedback(payload: SignalFeedbackPayload) {
  return apiFetch<SignalFeedbackResult>("/api/signals/feedback", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

// «Вернуть» в «Убрано людьми» (#188): прежнее решение «Отбора»; только админу.
export function restoreSignal(signalId: number) {
  return apiFetch<{ ok: boolean }>(`/api/signals/${signalId}/restore`, { method: "POST" });
}

// Правка полей материала выпуска (#162, ADR 0006): с экрана «Дайджест» и с карточки сигнала. Поля живут на сигнале
// материала (у статьи ленты на её сигнале ленты); в закрытом месяце сервер отвечает 409.
export function editIssueMaterial(signalId: number, patch: IssueMaterialPatch) {
  return apiFetch<{ ok: boolean; author?: string | null }>(`/api/signals/${signalId}/issue-material`, {
    method: "PATCH",
    body: JSON.stringify(patch),
  });
}
