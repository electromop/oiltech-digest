import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  createSignalFeedback,
  getSignalSummary,
  getSignalSearchHealth,
  updateSignal,
} from "../../api/signals";
import type { Signal } from "../../api/types";
import { SignalRadarPage } from "./SignalRadarPage";
import {
  AGENT_FIELDS, cardOf, chips, contract, forum, fresh, lastListQuery, openMore, publication, renderFeed,
  resetBusinessFeedApi, serve,
} from "./businessFeedFixtures";

// Бизнес-лента (#97, спека #93): экран радара в витрине «бизнес»: карточка события, атрибуты таблицей в раскрытой
// карточке (пересмотр 23.10), клик по компании: «всё про компанию». Фильтры: BusinessFeedFilters.test.tsx. Шов 3: экран на подставном API.

vi.mock("../../api/signals", () => ({
  listSignals: vi.fn(),
  getSignalSummary: vi.fn(),
  getSignalDictionaries: vi.fn(),
  updateSignal: vi.fn(),
  createSignalFeedback: vi.fn(),
  getSignalSearchHealth: vi.fn(),
}));

beforeEach(resetBusinessFeedApi);

describe("бизнес-лента", () => {
  it("экран радара в витрине «бизнес»: карточка события, публикации снизу, «в дайджест» и ОС, как на радаре", async () => {
    renderFeed(true);

    expect(await screen.findByRole("heading", { name: "Бизнес-лента" })).toBeInTheDocument();
    const card = await cardOf("SLB получила контракт Saudi Aramco на бурение");
    expect(lastListQuery()).toMatchObject({ showcase: "business" });
    // Лента устроена так же, как радар. Под заголовком кто, где и когда: компании, дата события, поступил; темы нет
    // (строка стоит в группе своей темы); «Решение платформы» и число публикаций в «Подробнее».
    const line = card.querySelector(".signalCardLine") as HTMLElement;
    expect(line).not.toHaveTextContent("Бурение");
    expect(line).toHaveTextContent("Дата события: 24.09.2026");
    expect(line).toHaveTextContent("Поступил:");
    expect(line).not.toHaveTextContent("Решение платформы");
    expect(within(card).getByTitle("Балл по профилю «Бизнес-сигналы»")).toHaveTextContent("74");
    // Ступень словом словаря и у прежнего балла: 74 по порогам 80, 65, 40 «полезный».
    expect(within(card).getByText("Полезный")).toBeInTheDocument();
    // Одна механика на две витрины (решение владельца 23.10).
    expect(within(card).getByRole("button", { name: "В дайджест" })).toBeInTheDocument();

    fireEvent.click(within(card).getByRole("button", { name: "Раскрыть сигнал" }));

    expect(within(card).getByText("Контракт на бурение 40 скважин на шельфе.")).toBeInTheDocument();
    openMore(card);
    const attribute = (label: string) =>
      within(card.querySelector(".signalAttributes") as HTMLElement).getByText(label).closest(".signalAttribute")?.querySelector("dd")?.textContent;
    expect(attribute("Решение платформы")).toBe("Наблюдать (по баллу и числу публикаций, не оценка людей)");
    expect(attribute("Публикаций")).toBe("2");
    expect(attribute("Событие")).toBe("24.09.2026 · из текста");
    expect(within(card).getByText("Почему важно")).toBeInTheDocument();
    expect(within(card).getByText("Крупнейший контракт на буровые услуги в регионе")).toBeInTheDocument();
    const publications = within(card).getByRole("heading", { name: /^Публикации/ }).closest(".signalEvidenceList") as HTMLElement;
    expect(within(publications).getAllByRole("link").map((link) => link.getAttribute("href"))).toEqual([
      "https://feed.example/1",
      "https://feed.example/2",
    ]);
    // Блок ОС оставляет каждый, как на радаре (#130).
    expect(within(card).getByRole("button", { name: "Оценить" })).toBeInTheDocument();
    // Здоровье поиска: служебное радара, не про ленту; плашки и «Отклонённые»: те же, «Объединено дублей» нет.
    expect(getSignalSearchHealth).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Отклонённые: 0" })).toBeInTheDocument();
    expect(screen.queryByText("Объединено дублей")).not.toBeInTheDocument();
    await waitFor(() => expect(screen.getByText("1 из 1 сигнала")).toBeInTheDocument());
  });

  it("атрибуты — таблицей в раскрытой карточке; «не определено» — видимым пробелом, а не пропуском", async () => {
    serve([contract, forum, fresh]);
    renderFeed();

    expect(chips(await cardOf("SLB получила контракт Saudi Aramco на бурение"))).toEqual([
      ["Категория: бизнес", false],
      ["Тип события: контракт", false],
      ["Регион: Ближний Восток", false],
      ["Класс технологии: неприменимо", false],
      ["Зрелость: неприменимо", false],
      ["Связь с нефтесервисом: прямая", false],
      ["Компании: SLB, Saudi Aramco", false],
      ["Событие: 24.09.2026 · из текста", false],
    ]);
    const gaps = await cardOf("Форум нефтесервиса в Тюмени");
    expect(chips(gaps)).toEqual([
      ["Категория: бизнес", false],
      ["Тип события: не определено", true],
      ["Регион: Россия", false],
      ["Класс технологии: не определено", true],
      ["Зрелость: не определено", true],
      ["Связь с нефтесервисом: не определено", true],
      ["Компании: не определено", true],
      ["Событие: не определено", true],
    ]);
    // Карточку ещё не заполняли, пробелов нет: «не определено» сказало бы, что агент не смог.
    const unfilled = await cardOf("Новость без карточки");
    expect(chips(unfilled)).toEqual([["Категория: бизнес", false]]);

    expect(within(gaps).getByText("Почему важно").nextSibling).toHaveTextContent("не определено");
    expect(within(unfilled).getByText("Почему важно").nextSibling).toHaveTextContent("Карточка ещё не заполнена");
  });


  it("форма ОС в ленте та же, что на радаре; сохранённый блок добавляется в список на карточке (#130, #188)", async () => {
    vi.mocked(createSignalFeedback).mockResolvedValue({
      ok: true, event_id: 7, applied: false,
      block: { id: 7, author: "analyst@example.test", verdict: "approved", reason: "Меняет спрос на бурение",
               comment: "Взять в выпуск", created_at: "2026-10-23T09:00:00Z" },
    });
    renderFeed();
    const card = await cardOf("SLB получила контракт Saudi Aramco на бурение");
    fireEvent.click(within(card).getByRole("button", { name: "Раскрыть сигнал" }));
    fireEvent.click(within(card).getByRole("button", { name: "Оценить" }));

    // Форма та же, что на радаре (#188): правки карточки и «Дубль» есть и в ленте.
    expect(within(card).getByLabelText("ID дубля")).toBeInTheDocument();
    expect(within(card).getByLabelText("Рекомендуемый заголовок")).toBeInTheDocument();
    const verdicts = within(within(card).getByLabelText("Оценка сигнала")).getAllByRole("option").map((item) => item.textContent);
    expect(verdicts).toContain("Не тот блок — технологический сигнал, а не бизнес");
    expect(verdicts.some((label) => label?.startsWith("Дубль"))).toBe(true);
    fireEvent.change(within(card).getByLabelText("Оценка сигнала"), { target: { value: "approved" } });
    fireEvent.change(within(card).getByLabelText("Обоснование оценки"), { target: { value: "Меняет спрос на бурение" } });
    fireEvent.change(within(card).getByLabelText("Рекомендации AI-агенту"), { target: { value: "Взять в выпуск" } });
    fireEvent.click(within(card).getByRole("button", { name: "Сохранить" }));

    await waitFor(() => expect(createSignalFeedback).toHaveBeenCalledWith(expect.objectContaining({
      signal_id: contract.id, verdict: "approved", reason: "Меняет спрос на бурение", comment: "Взять в выпуск",
      corrected_title: null, duplicate_of_signal_id: null,
    })));
    const blocks = await within(card).findByRole("list", { name: "Оценки людей" });
    expect(within(blocks).getByText("analyst@example.test · 23.10.2026")).toBeInTheDocument();
    expect(within(blocks).getByText("Полезный сигнал")).toBeInTheDocument();
  });

  it("у находки радара в ленте та же полная форма (#188)", async () => {
    const radarDeal: Signal = { ...contract, id: 9011, signal_key: "zena", origin: "radar",
                                title_ru: "ZenaTech купила Velocity Geomatics", evidence: [publication(8, {})] };
    serve([radarDeal]);
    vi.mocked(createSignalFeedback).mockResolvedValue({ ok: true, event_id: 9, applied: true });
    renderFeed();
    const card = await cardOf("ZenaTech купила Velocity Geomatics");
    fireEvent.click(within(card).getByRole("button", { name: "Раскрыть сигнал" }));
    fireEvent.click(within(card).getByRole("button", { name: "Оценить" }));

    expect(within(card).getByLabelText("ID дубля")).toBeInTheDocument();
    expect(within(card).getByLabelText("Рекомендуемая формулировка сути")).toBeInTheDocument();
    const verdicts = within(within(card).getByLabelText("Оценка сигнала")).getAllByRole("option").map((item) => item.textContent);
    expect(verdicts).toContain("Не тот блок — технологический сигнал, а не бизнес");
  });

  it("«В дайджест» в ленте — та же кнопка, что на радаре (#130)", async () => {
    vi.mocked(updateSignal).mockResolvedValue({ ok: true });
    renderFeed();
    const card = await cardOf("SLB получила контракт Saudi Aramco на бурение");

    fireEvent.click(within(card).getByRole("button", { name: "В дайджест" }));

    await waitFor(() => expect(updateSignal).toHaveBeenCalledWith(contract.id, { selected_for_digest: true }));
    expect(await within(card).findByRole("button", { name: "Убрать из дайджеста" })).toBeInTheDocument();
  });

  it("публикаций у карточки — первые пять в обеих витринах, остальные строкой «ещё N»", async () => {
    const many = Array.from({ length: 5 }, (_, index) => publication(100 + index, { title_ru: `Перепечатка ${index + 1}` }));
    serve([{ ...contract, evidence_count: 23, evidence: many }]);
    renderFeed();
    const card = await cardOf("SLB получила контракт Saudi Aramco на бурение");
    expect(lastListQuery()).toMatchObject({ evidenceLimit: 5 });

    fireEvent.click(within(card).getByRole("button", { name: "Раскрыть сигнал" }));

    const publications = within(card).getByRole("heading", { name: /^Публикации/ }).closest(".signalEvidenceList") as HTMLElement;
    expect(within(publications).getAllByRole("link")).toHaveLength(5);
    expect(within(publications).getByText("и ещё 18 публикаций")).toBeInTheDocument();
  });

  it("статья без темы из 13 тематик — в группе «Без темы», отдельного блока «Ранние карточки» нет", async () => {
    const unclassified = "Не классифицировано / новая тема";
    serve([contract, { ...fresh, theme: unclassified, theme_is_topic: false }]);
    renderFeed();

    expect(await screen.findByRole("button", { name: "Раскрыть группу Без темы" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Ранние карточки/ })).not.toBeInTheDocument();
  });

  it("подпись «почему» — по тому, кто написал: агент — «почему важно», ревью пачки радара — «почему интересно»", async () => {
    // Бизнес-находка радара: «почему интересно» дало ревью пачки, агент значение судьи не переписывает.
    const radarDeal: Signal = {
      ...contract, id: 9010, signal_key: "zena", origin: "radar", title_ru: "ZenaTech купила Velocity Geomatics",
      interest_score: 88, why_interesting: "Сильнее соседей по прогону: первая сделка с дронами для геофизики",
      card_set_by: { why_interesting: "radar_judge", event_date: "radar_judge" }, event_date: "2026-09-12",
      event_date_source: null, evidence: [publication(7, {})],
    };
    serve([contract, radarDeal]);
    renderFeed();
    const feedCard = await cardOf("SLB получила контракт Saudi Aramco на бурение");
    const radarCard = await cardOf("ZenaTech купила Velocity Geomatics");
    fireEvent.click(within(feedCard).getByRole("button", { name: "Раскрыть сигнал" }));
    fireEvent.click(within(radarCard).getByRole("button", { name: "Раскрыть сигнал" }));

    expect(within(feedCard).getByText("Почему важно").nextSibling).toHaveTextContent("Крупнейший контракт");
    expect(within(radarCard).queryByText("Почему важно")).not.toBeInTheDocument();
    expect(within(radarCard).getByText("Почему интересно · 88").nextSibling).toHaveTextContent("Сильнее соседей");
    // Источник даты события: и у даты судьи радара.
    expect(chips(radarCard)).toContainEqual(["Событие: 12.09.2026 · по оценке судьи", false]);
  });
});

describe("технологический радар", () => {
  // Находка радара: дату события и связь с нефтесервисом поставил судья, пустое дополнил агент.
  const robot: Signal = {
    ...contract,
    id: 501,
    signal_key: "k501",
    origin: "radar",
    signal_category: "technology",
    title_ru: "Робот-бурильщик на платформе Equinor",
    maturity: "shortlist",
    score_profile: "tech_radar",
    criteria_snapshot: [{ id: 1, name: "Ценность для нефтесервиса", weight: 30 }],
    event_date: "2026-09-01",
    event_date_source: null,
    event_type: "пилот",
    region: "Европа",
    technology_class: "робототехника",
    technology_maturity: "пилот/ОПИ",
    oilfield_relevance: "transferable",
    participants_json: [{ name: "Equinor", quote: "Equinor испытала" }, { name: "SLB", quote: "SLB поставила" }],
    card_set_by: {
      ...Object.fromEntries(AGENT_FIELDS.map((field) => [field, "agent"])),
      event_date: "radar_judge",
      oilfield_relevance: "radar_judge",
    },
  };

  it("прежний радар плюс атрибуты: «в дайджест», отзыв и решение платформы — на месте", async () => {
    serve([robot]);
    render(<SignalRadarPage onUnauthorized={() => undefined} showToast={() => undefined} />);

    expect(await screen.findByRole("heading", { name: "Технологический радар" })).toBeInTheDocument();
    const card = await cardOf("Робот-бурильщик на платформе Equinor");
    expect(lastListQuery().showcase).toBeUndefined();
    expect(chips(card)).toEqual([
      ["Категория: технология", false],
      ["Тип события: пилот", false],
      ["Регион: Европа", false],
      ["Класс технологии: робототехника", false],
      ["Зрелость: пилот/ОПИ", false],
      ["Связь с нефтесервисом: переносимая", false],
      ["Компании: Equinor, SLB", false],
      // Дату поставил судья радара: так и подписана.
      ["Событие: 01.09.2026 · по оценке судьи", false],
    ]);
    // «Наблюдать / кандидат / подтверждено»: решение платформы, а не зрелость технологии.
    const decision = within(card).getByText("Решение платформы").closest(".signalAttribute") as HTMLElement;
    expect(decision.querySelector("dd")).toHaveTextContent("Кандидат");
    expect(within(card).getByRole("button", { name: "В дайджест" })).toBeInTheDocument();
    expect(within(card).getByRole("button", { name: "Оценить" })).toBeInTheDocument();
    // Публикации называются одинаково в обеих витринах.
    expect(within(card).getByRole("heading", { name: /^Публикации/ })).toBeInTheDocument();
    // Ревью пачки «почему интересно» не дало, пустое поле заполнил агент: это «почему важно».
    expect(within(card).getByText("Почему важно").nextSibling).toHaveTextContent("Крупнейший контракт");

    fireEvent.click(screen.getByRole("button", { name: "Фильтры" }));
    expect(screen.getByRole("combobox", { name: "Решение платформы" })).toBeInTheDocument();
    fireEvent.change(await screen.findByRole("combobox", { name: "Зрелость" }), { target: { value: "пилот/ОПИ" } });
    await waitFor(() => expect(lastListQuery()).toMatchObject({ technologyMaturity: "пилот/ОПИ" }));
    // «Всё про компанию» и на радаре: прочие фильтры снимаются, витрина: технологии.
    // Компания, кнопкой и в строке под заголовком, и в таблице атрибутов: та и другая ведут к «всё про компанию».
    fireEvent.click(within(await cardOf("Робот-бурильщик на платформе Equinor")).getAllByRole("button", { name: "SLB" })[0]);
    await waitFor(() => expect(lastListQuery()).toMatchObject({ company: "SLB" }));
    expect([lastListQuery().technologyMaturity, lastListQuery().showcase]).toEqual([undefined, undefined]);
  });

  it("карточка с ждущей правкой участника показывает значок со ссылкой на её строку во вкладке журнала (ОС v2)",
    async () => {
    serve([{ ...contract, feedback_pending: 77 }, fresh]);
    renderFeed(true);

    const card = await cardOf("SLB получила контракт Saudi Aramco на бурение");
    const badge = within(card).getByRole("link", { name: "Правка участника ждёт решения" });
    expect(badge).toHaveAttribute("href", `?screen=feedback-journal&tab=proposed&signal=${contract.id}&action=77`);
    expect(within(await cardOf("Новость без карточки")).queryByRole("link", { name: "Правка участника ждёт решения" }))
      .toBeNull();
  });

  it("под отметкой участника статус его правки: принята, отклонена, устарела (ОС v2)", async () => {
    const block = { id: 9, author: "colleague@example.test", verdict: "wrong_domain", reason: "Не про нефтесервис",
      comment: null, created_at: "2026-11-12T09:00:00Z", applied: false };
    serve([{ ...contract, feedback_count: 3, feedback_blocks: [{ ...block, edit_status: "approved" },
      { ...block, id: 10, edit_status: "dismissed" }, { ...block, id: 11, edit_status: "stale" }] }]);
    renderFeed();

    const card = await cardOf("SLB получила контракт Saudi Aramco на бурение");
    fireEvent.click(within(card).getByRole("button", { name: "Раскрыть сигнал" }));
    const blocks = await within(card).findByRole("list", { name: "Оценки людей" });
    expect(within(blocks).getAllByText(/^Правка /).map((one) => one.textContent)).toEqual([
      "Правка принята администратором", "Правка отклонена администратором",
      "Правка устарела: администратор не решил в срок"]);
  });

  it("под отметкой видно, в каком действующем правиле агента она учтена", async () => {
    const block = { id: 12, author: "colleague@example.test", verdict: "reject", reason: "Рядовой этап работ",
      comment: null, created_at: "2026-11-12T09:00:00Z", applied: false, in_rules: ["«Отбор»", "Баллы"] };
    serve([{ ...contract, feedback_count: 2, feedback_blocks: [block, { ...block, id: 13, in_rules: [] }] }]);
    renderFeed();

    const card = await cardOf("SLB получила контракт Saudi Aramco на бурение");
    fireEvent.click(within(card).getByRole("button", { name: "Раскрыть сигнал" }));
    const blocks = await within(card).findByRole("list", { name: "Оценки людей" });
    expect(within(blocks).getAllByText(/^Учтена в правиле/).map((one) => one.textContent)).toEqual([
      "Учтена в правиле: «Отбор», Баллы"]);
  });

  it("отклики потребителя выпуска на карточке видит только администратор: в работе у N групп и остальные кнопки (#200)",
    async () => {
      const counts = { work: 2, save: 1, not_oilfield: 1 };
      serve([{ ...contract, consumer_reactions: counts }]);
      renderFeed(true);

      const card = await cardOf("SLB получила контракт Saudi Aramco на бурение");
      expect(within(card).getByLabelText("Отклики потребителя")).toHaveTextContent(
        "Отклики потребителя: в работе у 2 групп · Сохранить: 1 · Не про нефтесервис: 1");
    });

  it("участник строки откликов не видит, даже если счёт пришёл", async () => {
    serve([{ ...contract, consumer_reactions: { work: 1 } }]);
    renderFeed(false);

    const card = await cardOf("SLB получила контракт Saudi Aramco на бурение");
    expect(within(card).queryByLabelText("Отклики потребителя")).toBeNull();
  });
});
