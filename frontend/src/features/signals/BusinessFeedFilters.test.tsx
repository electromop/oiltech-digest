import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { getSignalSummary, listSignals, type SignalQuery } from "../../api/signals";
import type { Signal } from "../../api/types";
import { SignalRadarPage } from "./SignalRadarPage";
import {
  DICTIONARIES, cardOf, chips, contract, lastListQuery, publication, renderFeed, resetBusinessFeedApi, serve,
} from "./businessFeedFixtures";

// Бизнес-лента (#97, #130): фильтры атрибутов в панели «Фильтры · N» и «всё про компанию». Шов 3.

vi.mock("../../api/signals", () => ({
  listSignals: vi.fn(),
  getSignalSummary: vi.fn(),
  getSignalDictionaries: vi.fn(),
  updateSignal: vi.fn(),
  createSignalFeedback: vi.fn(),
  getSignalSearchHealth: vi.fn(),
}));

beforeEach(resetBusinessFeedApi);

describe("бизнес-лента: фильтры и «всё про компанию»", () => {
  const deal: Signal = {
    ...contract, id: 9004, signal_key: "feed:4", theme: "Добыча", title_ru: "Роснефть купила сервисную компанию",
    event_type: "сделка (M&A)", region: "Россия", participants_json: [{ name: "Роснефть", quote: "Роснефть купила" }],
    evidence: [publication(5, {})],
  };
  const lift: Signal = {
    ...contract, id: 9005, signal_key: "feed:5", theme: "Добыча", title_ru: "SLB запустила установку мехдобычи",
    event_type: "запуск продукта", participants_json: [{ name: "SLB", quote: "SLB запустила" }],
    evidence: [publication(6, {})],
  };

  beforeEach(() => serve([contract, deal, lift]));

  it("справочники — в списках фильтров сверху, выбор уходит на сервер", async () => {
    renderFeed();
    fireEvent.click(await screen.findByRole("button", { name: "Развернуть всё" }));
    fireEvent.click(screen.getByRole("button", { name: "Фильтры" }));

    const eventType = await screen.findByRole("combobox", { name: "Тип события" });
    expect(within(eventType).getAllByRole("option").map((option) => option.textContent)).toEqual([
      "Любой тип", "пилот", "контракт", "сделка (M&A)", "нет события", "не определено",
    ]);
    fireEvent.change(eventType, { target: { value: "сделка (M&A)" } });

    await waitFor(() => expect(lastListQuery()).toMatchObject({ showcase: "business", eventType: "сделка (M&A)" }));
    await waitFor(() => expect(screen.queryByText("SLB получила контракт Saudi Aramco на бурение")).not.toBeInTheDocument());
    expect(screen.getByText("Роснефть купила сервисную компанию")).toBeInTheDocument();

    fireEvent.change(eventType, { target: { value: "" } });
    fireEvent.change(screen.getByRole("combobox", { name: "Регион" }), { target: { value: "Ближний Восток" } });
    fireEvent.change(screen.getByRole("combobox", { name: "Класс технологии" }), { target: { value: "неприменимо" } });
    fireEvent.change(screen.getByRole("combobox", { name: "Зрелость" }), { target: { value: "не определено" } });
    await waitFor(() => expect(lastListQuery()).toMatchObject({
      region: "Ближний Восток", technologyClass: "неприменимо", technologyMaturity: "не определено",
    }));
    expect(lastListQuery().eventType).toBeUndefined();
    // Те же фильтры, что на радаре, и «Решение платформы» тоже.
    expect(screen.getByRole("combobox", { name: "Решение платформы" })).toBeInTheDocument();
  });

  it("клик по компании — все сигналы с её участием, в любой теме; «Сбросить» возвращает всё", async () => {
    renderFeed();
    fireEvent.click(await screen.findByRole("button", { name: "Развернуть всё" }));
    fireEvent.click(screen.getByRole("button", { name: "Фильтры" }));
    // Выбраны тема и регион, порядок, «сначала новые»: «всё про компанию» снимает фильтры, порядок оставляет.
    fireEvent.change(screen.getByRole("combobox", { name: /^Тема/ }), { target: { value: "Бурение" } });
    fireEvent.change(await screen.findByRole("combobox", { name: "Регион" }), { target: { value: "Ближний Восток" } });
    fireEvent.change(screen.getByRole("combobox", { name: /^Сортировка/ }), { target: { value: "date_desc" } });
    await waitFor(() => expect(lastListQuery()).toMatchObject({ theme: "Бурение", region: "Ближний Восток" }));
    const card = await cardOf("SLB получила контракт Saudi Aramco на бурение");

    fireEvent.click(within(card).getByRole("button", { name: "SLB" }));

    await waitFor(() => expect(lastListQuery()).toMatchObject({ showcase: "business", company: "SLB", sort: "date_desc" }));
    expect([lastListQuery().theme, lastListQuery().region]).toEqual([undefined, undefined]);
    expect(screen.getByRole("combobox", { name: /^Тема/ })).toHaveValue("");
    expect(screen.getByRole("combobox", { name: "Компания" })).toHaveValue("SLB");
    await waitFor(() => expect(screen.queryByText("Роснефть купила сервисную компанию")).not.toBeInTheDocument());
    // Блоки тем раскрыты сами: «всё про компанию» видно сразу, как при поиске.
    expect(screen.getByText("SLB запустила установку мехдобычи")).toBeInTheDocument();
    expect(screen.getByText("2 из 3 сигналов")).toBeInTheDocument();

    // Компанию вводят и руками: подсказки: канонические имена справочника алиасов.
    const input = screen.getByRole("combobox", { name: "Компания" });
    const suggestions = document.getElementById(input.getAttribute("list") ?? "") as HTMLDataListElement;
    expect([...suggestions.options].map((option) => option.value)).toEqual(DICTIONARIES.companies);
    expect(screen.getByRole("button", { name: "Снять: Компания: SLB" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Сбросить" }));

    await waitFor(() => expect(lastListQuery().company).toBeUndefined());
    expect(input).toHaveValue("");
  });

  it("компания с дочками по списку: рядом с полем видно, кого фильтр добавил; без дочек подсказки нет", async () => {
    // Сервер раскрывает компанию по списку «дочка → мать» и говорит, кого добавил (company_group в сводке).
    const groups: Record<string, string[]> = {
      "Газпром нефть": ["Газпром нефть", "Газпромнефть-Заполярье", "Газпромнефть-Хантос"],
    };
    const counts = vi.mocked(getSignalSummary).getMockImplementation()!;
    vi.mocked(getSignalSummary).mockImplementation(async (query: SignalQuery = {}) => ({
      ...(await counts(query)),
      ...(query.company ? { company_group: groups[query.company] ?? [query.company] } : {}),
    }));
    renderFeed();
    await screen.findByRole("button", { name: "Развернуть всё" });
    fireEvent.click(screen.getByRole("button", { name: "Фильтры" }));
    const input = screen.getByRole("combobox", { name: "Компания" });

    fireEvent.change(input, { target: { value: " Газпром нефть " } });

    expect(await screen.findByText("Газпром нефть и дочерние: Газпромнефть-Заполярье, Газпромнефть-Хантос"))
      .toBeInTheDocument();

    // Дочек у компании нет: сводка пришла (в выборке её сделка), подсказки нет.
    fireEvent.change(input, { target: { value: "Роснефть" } });

    expect(await screen.findByText("1 из 3 сигналов")).toBeInTheDocument();
    expect(screen.queryByText(/и дочерние:/)).not.toBeInTheDocument();
    expect(vi.mocked(getSignalSummary).mock.lastCall?.[0]).toMatchObject({ company: "Роснефть" });
  });

  it("компания — по имени целиком: пустая выборка подсказывает взять имя из подсказок", async () => {
    renderFeed();
    await screen.findByRole("button", { name: "Развернуть всё" });
    fireEvent.click(screen.getByRole("button", { name: "Фильтры" }));

    fireEvent.change(screen.getByRole("combobox", { name: "Компания" }), { target: { value: "Газпром" } });

    expect(await screen.findByText(/Компания ищется по имени целиком/)).toBeInTheDocument();
    expect(lastListQuery()).toMatchObject({ company: "Газпром" });
  });

  // Ревью PR #155: плитка не считалась фильтром. «Всё про компанию» показывало пересечение с ней, «Сбросить» её не
  // снимал, а карточки плитки надо было раскрывать.
  it("нажатая плитка тоже фильтр: группы раскрыты, клик по компании и «Сбросить» её снимают", async () => {
    renderFeed();
    await screen.findByRole("button", { name: "Развернуть всё" });
    const fresh = screen.getByRole("button", { name: /Новые за 7 дней/ });
    // Без фильтров блоки тем свёрнуты.
    expect(screen.queryByText("SLB запустила установку мехдобычи")).not.toBeInTheDocument();

    fireEvent.click(fresh);

    await waitFor(() => expect(lastListQuery().tile).toBe("new_7d"));
    const card = await cardOf("SLB получила контракт Saudi Aramco на бурение");
    expect(screen.getByText("SLB запустила установку мехдобычи")).toBeInTheDocument();

    fireEvent.click(within(card).getByRole("button", { name: "SLB" }));

    await waitFor(() => expect(lastListQuery()).toMatchObject({ company: "SLB" }));
    expect(lastListQuery().tile).toBeUndefined();
    expect(fresh).toHaveAttribute("aria-pressed", "false");

    fireEvent.click(fresh);
    await waitFor(() => expect(lastListQuery()).toMatchObject({ company: "SLB", tile: "new_7d" }));

    fireEvent.click(screen.getByRole("button", { name: "Сбросить" }));

    await waitFor(() => expect(lastListQuery().tile).toBeUndefined());
    expect(lastListQuery().company).toBeUndefined();
    expect(fresh).toHaveAttribute("aria-pressed", "false");
  });

  it("пусто под плиткой: её текст только без других условий, кнопка снимает всё", async () => {
    const rows = vi.mocked(listSignals).getMockImplementation()!;
    vi.mocked(listSignals).mockImplementation(async (query: SignalQuery = {}) => (query.tile ? [] : rows(query)));
    // Под плиткой сервер ничего не нашёл: ни карточек, ни групп тем.
    const counts = vi.mocked(getSignalSummary).getMockImplementation()!;
    vi.mocked(getSignalSummary).mockImplementation(async (query: SignalQuery = {}) => (
      query.tile ? { ...(await counts(query)), matching: 0, themes: [] } : counts(query)));
    renderFeed();
    await screen.findByRole("button", { name: "Развернуть всё" });
    const showAll = () => screen.getByRole("button", { name: "Показать все сигналы" });

    fireEvent.click(screen.getByRole("button", { name: /С обратной связью/ }));

    expect(await screen.findByText("Сигналов с обратной связью здесь нет.")).toBeInTheDocument();
    expect(showAll()).toBeInTheDocument();

    // Пусто пересечение плитки с поиском: текст одной плитки был бы неправдой.
    fireEvent.change(screen.getByRole("textbox", { name: "Поиск" }), { target: { value: "бурение" } });

    await waitFor(() => expect(lastListQuery()).toMatchObject({ tile: "with_feedback", q: "бурение" }));
    // Пустой поиск называет запрос и даёт выход «Сбросить фильтры».
    expect(await screen.findByText(/^По запросу «бурение» сигналов нет/)).toBeInTheDocument();
    expect(screen.queryByText("Сигналов с обратной связью здесь нет.")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Сбросить фильтры" }));

    await waitFor(() => expect(lastListQuery().tile).toBeUndefined());
    expect(lastListQuery().q).toBeUndefined();
    expect(await screen.findByRole("button", { name: "Развернуть всё" })).toBeInTheDocument();
  });

  it("страна (#137): чип в двух ролях, фильтр «Страна» находит и по месту события, и по участнику", async () => {
    const uae: Signal = {
      ...contract, id: 9006, signal_key: "feed:6", title_ru: "SLB бурит для ADNOC в ОАЭ", event_countries: ["ОАЭ"],
      participants_json: [
        { name: "SLB", quote: "SLB бурит", country: "США" }, { name: "ADNOC", quote: "для ADNOC", country: null },
      ],
      card_set_by: { ...contract.card_set_by, event_countries: "agent" }, evidence: [publication(7, {})],
    };
    // Агент страны события не нашёл: пробел карточки, его видно.
    const review: Signal = {
      ...contract, id: 9007, signal_key: "feed:7", title_ru: "Обзор рынка бурения", event_countries: [],
      participants_json: [], card_set_by: { ...contract.card_set_by, event_countries: "agent" },
      evidence: [publication(8, {})],
    };
    serve([contract, deal, uae, review]);
    renderFeed();
    fireEvent.click(await screen.findByRole("button", { name: "Развернуть всё" }));

    expect(chips(await cardOf("SLB бурит для ADNOC в ОАЭ"))).toEqual(expect.arrayContaining([
      ["Страна события: ОАЭ", false], ["Компании: SLB (США), ADNOC", false],
    ]));
    expect(chips(await cardOf("Обзор рынка бурения"))).toContainEqual(["Страна события: не определено", true]);
    // Карточка до #137: страну агент ещё не ставил: чипа нет.
    expect(chips(await cardOf("SLB получила контракт Saudi Aramco на бурение")).map(([text]) => text))
      .not.toContainEqual(expect.stringMatching(/^Страна/));

    fireEvent.click(screen.getByRole("button", { name: "Фильтры" }));
    const country = await screen.findByRole("combobox", { name: "Страна" });
    expect(within(country).getAllByRole("option").map((option) => option.textContent))
      .toEqual(["Любая страна", ...DICTIONARIES.country]);
    fireEvent.change(country, { target: { value: "США" } });

    await waitFor(() => expect(lastListQuery()).toMatchObject({ showcase: "business", country: "США" }));
    await waitFor(() => expect(screen.queryByText("Роснефть купила сервисную компанию")).not.toBeInTheDocument());
    expect(screen.getByText("SLB бурит для ADNOC в ОАЭ")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Снять: Страна: США" })).toBeInTheDocument();
    // «Всё про компанию» снимает и страну.
    fireEvent.click(within(await cardOf("SLB бурит для ADNOC в ОАЭ")).getAllByRole("button", { name: "SLB" })[0]);
    await waitFor(() => expect(lastListQuery()).toMatchObject({ company: "SLB" }));
    expect(lastListQuery().country).toBeUndefined();
  });

  // Задача владельца 03.11: ОС та же, что карточка показывает блоками «Оценки людей»; правило считает сервер.
  it("наличие ОС: «Любая», «Есть ОС», «Нет ОС», выбор уходит на сервер, чип и «Сбросить» снимают", async () => {
    renderFeed();
    await screen.findByRole("button", { name: "Развернуть всё" });
    fireEvent.click(screen.getByRole("button", { name: "Фильтры" }));
    const feedback = screen.getByRole("combobox", { name: "Наличие ОС" });
    expect(within(feedback).getAllByRole("option").map((option) => option.textContent))
      .toEqual(["Любая", "Есть ОС", "Нет ОС"]);

    fireEvent.change(feedback, { target: { value: "with" } });

    await waitFor(() => expect(lastListQuery()).toMatchObject({ showcase: "business", feedback: "with" }));
    expect(vi.mocked(getSignalSummary).mock.lastCall?.[0]).toMatchObject({ feedback: "with" });
    expect(screen.getByRole("button", { name: "Фильтры · 1" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Снять: Есть ОС" }));
    await waitFor(() => expect(lastListQuery().feedback).toBeUndefined());
    expect(feedback).toHaveValue("");

    fireEvent.change(feedback, { target: { value: "without" } });
    fireEvent.change(screen.getByLabelText("от"), { target: { value: "2026-09-01" } });
    await waitFor(() => expect(lastListQuery()).toMatchObject({ feedback: "without", since: "2026-09-01" }));
    expect(screen.getByRole("button", { name: "Снять: Нет ОС" })).toBeInTheDocument();
    // «Всё про компанию» снимает и новые фильтры, как остальные.
    fireEvent.click(within(await cardOf("SLB получила контракт Saudi Aramco на бурение")).getAllByRole("button", { name: "SLB" })[0]);
    await waitFor(() => expect(lastListQuery()).toMatchObject({ company: "SLB" }));
    expect([lastListQuery().feedback, lastListQuery().since]).toEqual([undefined, undefined]);

    fireEvent.change(feedback, { target: { value: "with" } });
    await waitFor(() => expect(lastListQuery()).toMatchObject({ feedback: "with" }));
    fireEvent.click(screen.getByRole("button", { name: "Сбросить" }));

    await waitFor(() => expect(lastListQuery().feedback).toBeUndefined());
    expect(feedback).toHaveValue("");
  });

  // Способ сбора: каким путём пришла карточка; значения и подписи даёт сервер, отметить можно несколько сразу.
  it("способ сбора: несколько значений сразу в порядке списка, одним чипом; снимают чип, «всё про компанию» и «Сбросить»", async () => {
    renderFeed();
    await screen.findByRole("button", { name: "Развернуть всё" });
    fireEvent.click(screen.getByRole("button", { name: "Фильтры" }));
    const methods = screen.getByRole("group", { name: "Способ сбора" });
    const method = (name: string) => within(methods).getByRole("checkbox", { name });
    expect(within(methods).getAllByRole("checkbox").map((box) => box.closest("label")?.textContent)).toEqual([
      "RSS", "Листинг сайта", "Браузер", "Telegram", "LinkedIn", "Поиск радара", "Материал коллеги",
    ]);

    fireEvent.click(method("Telegram"));
    fireEvent.click(method("RSS"));

    await waitFor(() => expect(lastListQuery()).toMatchObject({ showcase: "business", collectedVia: ["rss", "telegram"] }));
    expect(vi.mocked(getSignalSummary).mock.lastCall?.[0]).toMatchObject({ collectedVia: ["rss", "telegram"] });
    expect([method("RSS"), method("Telegram")].map((box) => (box as HTMLInputElement).checked)).toEqual([true, true]);
    expect(screen.getByRole("button", { name: "Фильтры · 1" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Снять: Способ сбора: RSS, Telegram" }));
    await waitFor(() => expect(lastListQuery().collectedVia).toBeUndefined());
    expect(method("RSS")).not.toBeChecked();

    // Снятый флажок уходит из выбора, остальные остаются.
    fireEvent.click(method("Поиск радара"));
    fireEvent.click(method("Материал коллеги"));
    fireEvent.click(method("Поиск радара"));
    await waitFor(() => expect(lastListQuery()).toMatchObject({ collectedVia: ["material"] }));
    // Выбор сужает выборку, как фильтры атрибутов: блоки тем раскрыты сами. «Всё про компанию» снимает и его.
    fireEvent.click(within(await cardOf("SLB получила контракт Saudi Aramco на бурение")).getAllByRole("button", { name: "SLB" })[0]);
    await waitFor(() => expect(lastListQuery()).toMatchObject({ company: "SLB" }));
    expect(lastListQuery().collectedVia).toBeUndefined();
    expect(method("Материал коллеги")).not.toBeChecked();

    fireEvent.click(method("LinkedIn"));
    await waitFor(() => expect(lastListQuery()).toMatchObject({ collectedVia: ["linkedin"] }));
    fireEvent.click(screen.getByRole("button", { name: "Сбросить" }));

    await waitFor(() => expect(lastListQuery().collectedVia).toBeUndefined());
    expect(method("LinkedIn")).not.toBeChecked();
  });

  it("радар: тот же фильтр «Способ сбора», выбор уходит на сервер", async () => {
    render(<SignalRadarPage onUnauthorized={() => undefined} showToast={() => undefined} />);
    fireEvent.click(await screen.findByRole("button", { name: "Фильтры" }));

    fireEvent.click(within(screen.getByRole("group", { name: "Способ сбора" })).getByRole("checkbox", { name: "Поиск радара" }));

    await waitFor(() => expect(lastListQuery()).toMatchObject({ collectedVia: ["radar"] }));
    expect(lastListQuery().showcase).toBeUndefined();
    expect(screen.getByRole("button", { name: "Снять: Способ сбора: Поиск радара" })).toBeInTheDocument();
  });

  it("радар (#137): тот же фильтр «Страна», выбор уходит на сервер", async () => {
    render(<SignalRadarPage onUnauthorized={() => undefined} showToast={() => undefined} />);
    fireEvent.click(await screen.findByRole("button", { name: "Фильтры" }));

    fireEvent.change(await screen.findByRole("combobox", { name: "Страна" }), { target: { value: "Норвегия" } });

    await waitFor(() => expect(lastListQuery()).toMatchObject({ country: "Норвегия" }));
    expect(lastListQuery().showcase).toBeUndefined();
  });
});
