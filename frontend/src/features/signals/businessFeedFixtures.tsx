import { inGroup, summaryThemes } from "./showcaseTestServer";
// Бизнес-лента (#97, спека #93): заготовки тестов экрана в витрине «бизнес»: справочники, сигналы ленты,
// сервер в миниатюре и помощники. Тесты: BusinessFeed.test.tsx и BusinessFeedFilters.test.tsx (шов 3).
import { fireEvent, render, screen, within } from "@testing-library/react";
import { vi } from "vitest";
import {
  getSignalDictionaries,
  getSignalSearchHealth,
  getSignalSummary,
  listSignals,
  type SignalDictionaries,
  type SignalQuery,
} from "../../api/signals";
import type { Signal, SignalEvidence } from "../../api/types";
import { SignalRadarPage } from "./SignalRadarPage";

// Справочники: как их отдаёт сервер (/api/signals/dictionaries), сокращённо.
export const DICTIONARIES: SignalDictionaries = {
  event_type: ["пилот", "контракт", "сделка (M&A)", "нет события"],
  region: ["Россия", "Европа", "Ближний Восток"],
  technology_class: ["робототехника", "датчики и IoT", "неприменимо"],
  technology_maturity: ["прототип", "пилот/ОПИ", "неприменимо"],
  companies: ["SLB", "Saudi Aramco", "Роснефть"],
  country: ["Норвегия", "ОАЭ", "Россия", "США"],
  collected_via: [
    { code: "rss", label: "RSS" },
    { code: "request", label: "Листинг сайта" },
    { code: "playwright", label: "Браузер" },
    { code: "telegram", label: "Telegram" },
    { code: "linkedin", label: "LinkedIn" },
    { code: "radar", label: "Поиск радара" },
    { code: "material", label: "Материал коллеги" },
  ],
};

export const AGENT_FIELDS = ["event_date", "participants", "event_type", "region", "technology_class", "technology_maturity",
  "oilfield_relevance", "oilfield_application", "why_interesting"];

export function publication(id: number, fields: Partial<SignalEvidence>): SignalEvidence {
  return {
    id, signal_id: 9001, article_id: id, source_url: `https://feed.example/${id}`, title: `Publication ${id}`,
    title_ru: null, publisher: "Нефтегаз", published_at: "2026-09-25T08:00:00Z", evidence_type: "feed_article",
    extracted_fact: null, summary_ru: null, strength: 1, raw_payload_json: {}, created_at: null, updated_at: null,
    ...fields,
  };
}

// Сигнал ленты с карточкой агента: статья и её перепечатка: публикации одного события.
export const contract: Signal = {
  id: 9001,
  signal_key: "feed:1",
  origin: "feed",
  signal_category: "business",
  title: "SLB wins Aramco drilling contract",
  title_ru: "SLB получила контракт Saudi Aramco на бурение",
  theme: "Бурение",
  summary: "Контракт на бурение 40 скважин на шельфе.",
  thesis: null,
  transferability: null,
  maturity: "watch",
  confidence: 0,
  score: 74,
  score_label: "Выше средней",
  score_profile: "business",
  score_items_json: [{ criterion_id: 1, final_score: 80 }],
  criteria_snapshot: [{ id: 1, name: "Стратегическая значимость для нефтесервиса", weight: 30 }],
  why_now: null,
  why_not_noise: null,
  companies_json: [],
  industries_json: [],
  evidence_count: 2,
  first_seen_at: "2026-09-25T09:00:00Z",
  last_seen_at: null,
  created_at: null,
  updated_at: null,
  event_date: "2026-09-24",
  event_date_source: "из текста",
  event_type: "контракт",
  region: "Ближний Восток",
  technology_class: "неприменимо",
  technology_maturity: "неприменимо",
  oilfield_relevance: "direct",
  oilfield_application: "Бурение скважин на шельфе",
  why_interesting: "Крупнейший контракт на буровые услуги в регионе",
  participants_json: [
    { name: "SLB", quote: "SLB подписала контракт", verified: true },
    { name: "Saudi Aramco", quote: "Saudi Aramco заключила", verified: true },
  ],
  card_set_by: Object.fromEntries(AGENT_FIELDS.map((field) => [field, "agent"])),
  card_recipe: { agent: "signal_card", prompt_version: "2026-10-16.1" },
  evidence: [
    publication(1, { title_ru: "SLB получила контракт Aramco", publisher: "Нефтегаз" }),
    publication(2, { title_ru: "Aramco выбрала SLB", publisher: "Offshore Weekly", strength: 0.5 }),
  ],
};

// Агент часть значений определить не смог: «не определено»: пробел карточки, его видно.
export const forum: Signal = {
  ...contract,
  id: 9002,
  signal_key: "feed:2",
  title_ru: "Форум нефтесервиса в Тюмени",
  event_date: null,
  event_date_source: "не определено",
  event_type: "не определено",
  region: "Россия",
  technology_class: "не определено",
  technology_maturity: "не определено",
  oilfield_relevance: null,
  oilfield_application: null,
  why_interesting: null,
  participants_json: [],
  evidence: [publication(3, {})],
};

// Статья, принятая отбором до выхода агента в работу: карточку ещё не заполняли.
export const fresh: Signal = {
  ...contract,
  id: 9003,
  signal_key: "feed:3",
  title_ru: "Новость без карточки",
  event_date: null,
  event_date_source: null,
  event_type: null,
  region: null,
  technology_class: null,
  technology_maturity: null,
  oilfield_relevance: null,
  oilfield_application: null,
  why_interesting: null,
  participants_json: null,
  card_set_by: null,
  card_recipe: null,
  evidence: [publication(4, {})],
};

// Служебное раскрытой карточки, не атрибуты события: решение платформы, поступление, число ссылок, дубли.
const CARD_EXTRAS = new Set(["Тема", "Решение платформы", "Поступил", "Публикаций", "Ссылок", "Объединено дублей"]);

// Атрибуты события, таблицей «подпись: значение» в раскрытой карточке (пересмотр 23.10); свёрнутую помощник
// раскрывает. Ответ, пары «Подпись: значение» и признак пробела карточки («не определено»).
// Раскрыть карточку и её «Подробнее»: флаги, балл по критериям и ход решения свёрнуты там.
export function openMore(card: HTMLElement) {
  const expand = within(card).queryByRole("button", { name: "Раскрыть сигнал" });
  if (expand) fireEvent.click(expand);
  const more = within(card).getByRole("button", { name: /^Подробнее/ });
  if (more.getAttribute("aria-expanded") !== "true") fireEvent.click(more);
}

export function chips(card: HTMLElement) {
  openMore(card);
  const table = card.querySelector(".signalAttributes") as HTMLElement;
  return [...table.querySelectorAll(".signalAttribute")]
    .map((cell) => [cell.querySelector("dt")?.textContent ?? "", cell.querySelector("dd")?.textContent ?? "", cell.classList.contains("gap")] as const)
    .filter(([label]) => !CARD_EXTRAS.has(label))
    .map(([label, value, gap]) => [`${label}: ${value}`, gap]);
}

export function matches(card: Signal, query: SignalQuery) {
  const names = (card.participants_json || []).map((item) => item.name);
  // Страна (#137), в любой роли: страна события или страна участника.
  const countries = [...(card.event_countries || []), ...(card.participants_json || []).map((item) => item.country)];
  return (
    inGroup(card, query.theme)
    && (!query.eventType || card.event_type === query.eventType)
    && (!query.region || card.region === query.region)
    && (!query.technologyClass || card.technology_class === query.technologyClass)
    && (!query.technologyMaturity || card.technology_maturity === query.technologyMaturity)
    && (!query.company || names.includes(query.company))
    && (!query.country || countries.includes(query.country))
  );
}

// Сервер в миниатюре: выборка и числа: «на сервере» по всем карточкам витрины.
export function serve(cards: Signal[]) {
  vi.mocked(listSignals).mockImplementation(async (query: SignalQuery = {}) =>
    cards.filter((card) => matches(card, query)).map((card) => ({ ...card })),
  );
  vi.mocked(getSignalSummary).mockImplementation(async (query: SignalQuery = {}) => ({
    total: cards.length,
    new_7d: 1,
    in_digest: 0,
    with_feedback: 0,
    merged: 1,
    rejected: 0,
    matching: cards.filter((card) => matches(card, query)).length,
    themes: summaryThemes(cards.filter((card) => matches(card, { ...query, theme: undefined }))),
  }));
}

// Выборка, которую отправил экран: фильтры из запроса сводки (группы запрашивают список каждая со своей темой, а
// свёрнутые не запрашивают вовсе), порядок и число публикаций из последнего запроса списка.
export function lastListQuery(): SignalQuery {
  const list = vi.mocked(listSignals).mock.lastCall?.[0] ?? {};
  const summary = vi.mocked(getSignalSummary).mock.lastCall?.[0] ?? {};
  return { ...summary, sort: list.sort, evidenceLimit: list.evidenceLimit };
}

export async function cardOf(title: string) {
  return (await screen.findByText(title)).closest("article") as HTMLElement;
}

export function renderFeed(isAdmin = false) {
  render(<SignalRadarPage onUnauthorized={() => undefined} showToast={() => undefined} isAdmin={isAdmin} showcase="business" />);
}

// Перед каждым тестом: подставной API чистый, справочники пришли, здоровья поиска нет.
export function resetBusinessFeedApi() {
  vi.mocked(listSignals).mockReset();
  vi.mocked(getSignalSummary).mockReset();
  vi.mocked(getSignalSearchHealth).mockReset();
  vi.mocked(getSignalDictionaries).mockReset();
  vi.mocked(getSignalDictionaries).mockResolvedValue(DICTIONARIES);
  vi.mocked(getSignalSearchHealth).mockResolvedValue({ search_health: null });
  serve([contract]);
}
