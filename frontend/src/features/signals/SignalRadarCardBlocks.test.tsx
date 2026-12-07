import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  editIssueMaterial,
  getSignalSearchHealth,
  getSignalSummary,
  listSignals,
} from "../../api/signals";
import { SignalRadarPage } from "./SignalRadarPage";
import {
  baseSignal, DEFAULT_CARDS, serve, openMore,
} from "./radarTestSupport";

// Раскрытая карточка радара: «Применение», ход решения, итоги недели, гипотеза.

vi.mock("../../api/signals", () => ({
  listSignals: vi.fn(),
  getSignalSummary: vi.fn(),
  updateSignal: vi.fn(),
  editIssueMaterial: vi.fn(),
  createSignalFeedback: vi.fn(),
  returnSignal: vi.fn(),
  getSignalSearchHealth: vi.fn(),
  // Справочники атрибутов карточки (#97), тоже: списков атрибутов нет, остальное как было.
  getSignalDictionaries: vi.fn(() => Promise.reject(new Error("нет справочников"))),
}));

describe("применение в нефтесервисе на карточке", () => {
  beforeEach(() => {
    vi.mocked(listSignals).mockReset();
    vi.mocked(getSignalSummary).mockReset();
  });

  it("показывает, где применить, и помечает перенос из другой отрасли", async () => {
    serve([
      { ...baseSignal, id: 701, signal_key: "k701", title_ru: "Aurora: автономная логистика фрак-песка",
        oilfield_relevance: "transferable", oilfield_application: "Доставка проппанта на кустовые площадки" },
      { ...baseSignal, id: 702, signal_key: "k702", title_ru: "Сенсор Chevron для парафина",
        oilfield_relevance: "direct", oilfield_application: "Мониторинг парафина в промысловых трубопроводах" },
      { ...baseSignal, id: 703, signal_key: "k703", title_ru: "Карточка до правки" },
    ]);
    render(<SignalRadarPage onUnauthorized={() => undefined} showToast={() => undefined} />);
    for (const title of ["Aurora: автономная логистика фрак-песка", "Сенсор Chevron для парафина", "Карточка до правки"]) {
      const card = (await screen.findByText(title)).closest("article") as HTMLElement;
      fireEvent.click(within(card).getByRole("button", { name: "Раскрыть сигнал" }));
    }

    const aurora = screen.getByText("Aurora: автономная логистика фрак-песка").closest("article") as HTMLElement;
    expect(within(aurora).getByRole("heading", { name: "Применение в нефтесервисе" })).toBeInTheDocument();
    expect(within(aurora).getByText("Перенос из другой отрасли")).toBeInTheDocument();
    expect(within(aurora).getByText("Доставка проппанта на кустовые площадки")).toBeInTheDocument();
    const chevron = screen.getByText("Сенсор Chevron для парафина").closest("article") as HTMLElement;
    expect(within(chevron).getByText("Применение в нефтесервисе")).toBeInTheDocument();
    expect(within(chevron).queryByText("Перенос из другой отрасли")).not.toBeInTheDocument();
    const legacy = screen.getByText("Карточка до правки").closest("article") as HTMLElement;
    expect(within(legacy).queryByText(/Применение в нефтесервисе/)).not.toBeInTheDocument();
  });
});

describe("ход решения на карточке (03.10)", () => {
  beforeEach(() => {
    vi.mocked(listSignals).mockReset();
    vi.mocked(getSignalSummary).mockReset();
  });

  it("показывает причину и шаги решения; у карточки без них блока нет", async () => {
    serve([
      { ...baseSignal, id: 801, signal_key: "k801", title_ru: "Отсеянный обзор рынка",
        verdict_reason: "обзор рынка без конкретного события",
        decision_log: [
          { stage: "судья", text: "Событие: отчёт аналитиков о рынке бурения" },
          { stage: "отсев", text: "Отсеяно (судья): обзор рынка без конкретного события" },
        ] },
      { ...baseSignal, id: 802, signal_key: "k802", title_ru: "Карточка до правки" },
    ]);
    render(<SignalRadarPage onUnauthorized={() => undefined} showToast={() => undefined} />);
    for (const title of ["Отсеянный обзор рынка", "Карточка до правки"]) {
      const card = (await screen.findByText(title)).closest("article") as HTMLElement;
      fireEvent.click(within(card).getByRole("button", { name: "Раскрыть сигнал" }));
    }

    const card = screen.getByText("Отсеянный обзор рынка").closest("article") as HTMLElement;
    // Причина и ход решения свёрнуты под «Подробнее».
    expect(within(card).queryByText("Почему такое решение:")).not.toBeInTheDocument();
    openMore(card);
    expect(within(card).getByText("Почему такое решение:")).toBeInTheDocument();
    // Шаги свёрнуты (пересмотр 23.10): причина видна сразу, ход: по кнопке.
    expect(within(card).queryAllByRole("listitem")).toHaveLength(0);
    const toggle = within(card).getByRole("button", { name: /Ход решения/ });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(toggle).toHaveTextContent("2 шага");
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    const steps = within(card).getAllByRole("listitem").map((item) => item.textContent);
    expect(steps).toEqual([
      "судьяСобытие: отчёт аналитиков о рынке бурения",
      "отсевОтсеяно (судья): обзор рынка без конкретного события",
    ]);
    const legacy = screen.getByText("Карточка до правки").closest("article") as HTMLElement;
    openMore(legacy);
    expect(within(legacy).queryByRole("button", { name: /Ход решения/ })).not.toBeInTheDocument();
    fireEvent.click(toggle);
    expect(within(card).queryAllByRole("listitem")).toHaveLength(0);
  });
});


describe("итоги недели (03.10)", () => {
  beforeEach(() => {
    vi.mocked(listSignals).mockReset();
    vi.mocked(getSignalSummary).mockReset();
    serve(DEFAULT_CARDS);
  });

  it("строки «Итоги за 7 дн.» на экране нет: плитки над списком — они же фильтры (решение владельца 23.10)", async () => {
    render(<SignalRadarPage onUnauthorized={() => undefined} showToast={() => undefined} />);
    await screen.findByText("Всего сигналов");
    expect(screen.queryByText(/Итоги за 7 дн/)).not.toBeInTheDocument();
  });
});

describe("«Гипотеза для Компании» на карточке (#162)", () => {
  beforeEach(() => {
    vi.mocked(listSignals).mockReset();
    vi.mocked(getSignalSummary).mockReset();
    vi.mocked(editIssueMaterial).mockReset();
    // Администратору экран радара запрашивает здоровье поиска: прогон без сбоев, плашки нет.
    vi.mocked(getSignalSearchHealth).mockResolvedValue({ search_health: null });
  });

  async function openCard(title: string) {
    const card = (await screen.findByText(title)).closest("article") as HTMLElement;
    fireEvent.click(within(card).getByRole("button", { name: "Раскрыть сигнал" }));
    return card;
  }

  it("стоит сразу после «Применения», показывает, кто и когда поставил, и администратор правит её там же", async () => {
    vi.mocked(editIssueMaterial).mockResolvedValue({ ok: true, author: "editor@example.test" });
    serve([
      { ...baseSignal, id: 801, signal_key: "k801", title_ru: "Буровая с гипотезой", selected_for_digest: true,
        oilfield_relevance: "direct", oilfield_application: "Бурение на суше",
        hypothesis: "Оценить применение буровой на месторождениях Компании.", hypothesis_author: "expert@example.test",
        hypothesis_set_at: "2026-10-20T09:00:00Z", card_set_by: { hypothesis: "human" } },
      { ...baseSignal, id: 802, signal_key: "k802", title_ru: "Выбранная без гипотезы", selected_for_digest: true },
      { ...baseSignal, id: 803, signal_key: "k803", title_ru: "Не в выпуске" },
      { ...baseSignal, id: 804, signal_key: "k804", title_ru: "Закрытый месяц", selected_for_digest: true,
        digest_locked: true, hypothesis: "Изучить опыт закрытого месяца." },
    ]);
    render(<SignalRadarPage onUnauthorized={() => undefined} showToast={() => undefined} isAdmin hypothesisEnabled />);

    const card = await openCard("Буровая с гипотезой");
    const blocks = card.querySelector(".signalCardBlocks") as HTMLElement;
    const labels = [...blocks.children].map((node) => node.querySelector("h3, span")?.textContent ?? "");
    expect(labels.findIndex((text) => text.startsWith("Гипотеза для Компании")))
      .toBe(labels.findIndex((text) => text.startsWith("Применение в нефтесервисе")) + 1);
    expect(within(card).getByText(/человек \(expert@example\.test\), 20\.10\.2026/)).toBeInTheDocument();

    fireEvent.click(within(card).getByRole("button", { name: "Править гипотезу" }));
    fireEvent.change(within(card).getByRole("textbox", { name: "Гипотеза для Компании" }),
      { target: { value: "Рассмотреть сервис бурения для Компании." } });
    fireEvent.click(within(card).getByRole("button", { name: "Сохранить" }));
    await waitFor(() => expect(editIssueMaterial).toHaveBeenCalledWith(801, { hypothesis: "Рассмотреть сервис бурения для Компании." }));
    expect(await within(card).findByText("Рассмотреть сервис бурения для Компании.")).toBeInTheDocument();
    expect(within(card).getByText(/человек \(editor@example\.test\)/)).toBeInTheDocument();

    // Выбранная без гипотезы: «Написать гипотезу»; невыбранная без гипотезы: блока нет; закрытый месяц: без правки.
    const empty = await openCard("Выбранная без гипотезы");
    expect(within(empty).getByRole("button", { name: "Написать гипотезу" })).toBeInTheDocument();
    const outside = await openCard("Не в выпуске");
    expect(within(outside).queryByText(/Гипотеза для Компании/)).not.toBeInTheDocument();
    const locked = await openCard("Закрытый месяц");
    expect(within(locked).getByText("Изучить опыт закрытого месяца.")).toBeInTheDocument();
    expect(within(locked).queryByRole("button", { name: /гипотезу/ })).not.toBeInTheDocument();
  });

  it("у участника без прав администратора гипотеза видна, а правки нет (#188)", async () => {
    serve([
      { ...baseSignal, id: 811, signal_key: "k811", title_ru: "Буровая с гипотезой", selected_for_digest: true,
        hypothesis: "Оценить применение буровой на месторождениях Компании." },
      { ...baseSignal, id: 812, signal_key: "k812", title_ru: "Выбранная без гипотезы", selected_for_digest: true },
    ]);
    render(<SignalRadarPage onUnauthorized={() => undefined} showToast={() => undefined} hypothesisEnabled />);

    const card = await openCard("Буровая с гипотезой");
    expect(within(card).getByText("Оценить применение буровой на месторождениях Компании.")).toBeInTheDocument();
    expect(within(card).queryByRole("button", { name: "Править гипотезу" })).not.toBeInTheDocument();
    const empty = await openCard("Выбранная без гипотезы");
    expect(within(empty).queryByRole("button", { name: "Написать гипотезу" })).not.toBeInTheDocument();
  });

  it("раздел гипотезы выключен (решение владельца 22.11): блока нет и у администратора", async () => {
    serve([
      { ...baseSignal, id: 821, signal_key: "k821", title_ru: "Буровая с гипотезой", selected_for_digest: true,
        hypothesis: "Оценить применение буровой на месторождениях Компании.", card_set_by: { hypothesis: "human" } },
      { ...baseSignal, id: 822, signal_key: "k822", title_ru: "Выбранная без гипотезы", selected_for_digest: true },
    ]);
    render(<SignalRadarPage onUnauthorized={() => undefined} showToast={() => undefined} isAdmin />);

    const card = await openCard("Буровая с гипотезой");
    expect(within(card).queryByText(/Гипотеза для Компании/)).not.toBeInTheDocument();
    expect(within(card).queryByText("Оценить применение буровой на месторождениях Компании.")).not.toBeInTheDocument();
    const empty = await openCard("Выбранная без гипотезы");
    expect(within(empty).queryByRole("button", { name: /гипотезу/ })).not.toBeInTheDocument();
  });
});
