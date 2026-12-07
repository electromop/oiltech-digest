import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  createSignalFeedback, getSignalSearchHealth, getSignalSummary, listSignals, updateSignal, type SignalQuery,
  type SignalSummary,
} from "../../api/signals";
import type { Signal } from "../../api/types";
import { SignalRadarPage } from "./SignalRadarPage";
import { inGroup, summaryThemes } from "./showcaseTestServer";

// Витрина по месяцу и одна карточка, шов 2: экран целиком с подставным API, ширина компьютера и узкий экран.

vi.mock("../../api/signals", () => ({
  listSignals: vi.fn(),
  getSignalSummary: vi.fn(),
  getSignalDictionaries: vi.fn(() => Promise.reject(new Error("нет справочников"))),
  getSignalSearchHealth: vi.fn(() => Promise.resolve({ search_health: null })),
  updateSignal: vi.fn(),
  createSignalFeedback: vi.fn(),
  editIssueMaterial: vi.fn(),
  returnSignal: vi.fn(),
  restoreSignal: vi.fn(),
}));

const DRILLING = "Бурение, заканчивание и внутрискважинные работы";
const PRODUCTION = "Добыча, механизированный фонд";

function card(id: number, fields: Partial<Signal> = {}): Signal {
  return {
    id, signal_key: `k${id}`, title: `Signal ${id}`, title_ru: `Сигнал ${id}`, theme: DRILLING, summary: `Суть ${id}.`,
    thesis: null, transferability: null, maturity: "watch", confidence: 0.7, score: 70, why_now: null,
    why_not_noise: null, companies_json: [], industries_json: [], evidence_count: 1, first_seen_at: "2026-12-02T09:00:00Z",
    last_seen_at: null, created_at: null, updated_at: null, digest_month: "2026-12", digest_locked: false,
    evidence: [{ id: id * 10, signal_id: id, article_id: null, source_url: `https://news.example/${id}`, title: `Pub ${id}`,
                 title_ru: null, publisher: "news.example", published_at: null } as never],
    ...fields,
  };
}

const MONTHS: SignalSummary["months"] = [
  { month: "2026-12", open: true, open_until: null },
  { month: "2026-11", open: true, open_until: "2026-12-10" },
  { month: "2026-10", open: false, open_until: null },
];

// Сервер в миниатюре: карточки по месяцам (digest_month), без месяца текущий, «all» все; группы тем по месяцу.
function serve(cards: Signal[]) {
  const ofMonth = (query: SignalQuery) => {
    const month = query.month ?? "2026-12";
    return cards.filter((item) => month === "all" || item.digest_month === month)
      .filter((item) => !query.q || (item.title_ru ?? "").toLowerCase().includes(query.q.toLowerCase()));
  };
  vi.mocked(listSignals).mockImplementation(async (query: SignalQuery = {}) => {
    const offset = query.offset ?? 0;
    return ofMonth(query).filter((item) => inGroup(item, query.theme)).slice(offset, offset + (query.limit ?? 100))
      .map((item) => ({ ...item }));
  });
  vi.mocked(getSignalSummary).mockImplementation(async (query: SignalQuery = {}) => {
    const shown = ofMonth(query);
    return {
      total: shown.length, new_7d: 0, in_digest: 0, with_feedback: 0, merged: 0, matching: shown.length,
      themes: summaryThemes(shown), month: query.month === "all" ? null : query.month ?? "2026-12", months: MONTHS,
    };
  });
}

function renderShowcase() {
  render(<SignalRadarPage onUnauthorized={() => undefined} showToast={() => undefined} showcase="business" />);
}

function narrowScreen(matches: boolean) {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches, media: query, addEventListener: () => undefined, removeEventListener: () => undefined,
  }));
}

beforeEach(() => {
  vi.mocked(listSignals).mockReset();
  vi.mocked(getSignalSummary).mockReset();
  vi.mocked(updateSignal).mockReset();
  narrowScreen(false);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("витрина по месяцу", () => {
  it("месяц сверху: текущий по умолчанию, прошлый с пометкой окна, архив и «Все месяцы»; выбор уходит на сервер", async () => {
    serve([card(1), card(2, { digest_month: "2026-11", title_ru: "Ноябрьский сигнал" })]);
    renderShowcase();

    const month = await screen.findByRole("combobox", { name: "Месяц" });
    await waitFor(() => expect(within(month).getAllByRole("option").map((option) => option.textContent)).toEqual([
      "Декабрь 2026", "Ноябрь 2026 · «в дайджест» до 10 декабря", "Октябрь 2026 · архив", "Все месяцы",
    ]));
    expect(month).toHaveValue("2026-12");
    expect(vi.mocked(getSignalSummary).mock.calls[0]?.[0]?.month).toBeUndefined();

    fireEvent.change(month, { target: { value: "2026-11" } });

    await waitFor(() => expect(vi.mocked(getSignalSummary).mock.lastCall?.[0]).toMatchObject({ month: "2026-11" }));
    expect(await screen.findByText("Ноябрьский сигнал")).toBeInTheDocument();
    expect(vi.mocked(listSignals).mock.lastCall?.[0]).toMatchObject({ month: "2026-11", theme: DRILLING });
  });

  it("пустой месяц говорит об этом и ведёт к прошлому месяцу", async () => {
    serve([card(2, { digest_month: "2026-11", title_ru: "Ноябрьский сигнал" })]);
    renderShowcase();

    expect(await screen.findByText("За декабрь 2026 карточек нет.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Показать ноябрь 2026" }));

    expect(await screen.findByText("Ноябрьский сигнал")).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Месяц" })).toHaveValue("2026-11");
  });

  it("группы свёрнуты; раскрытая грузит свои карточки по теме и «Показать ещё» внутри темы", async () => {
    serve([
      ...Array.from({ length: 51 }, (_, index) => card(100 + index, { score: 90 - index / 10 })),
      card(300, { theme: PRODUCTION, title_ru: "Добыча раз" }),
    ]);
    renderShowcase();

    const head = await screen.findByRole("button", { name: `Раскрыть группу ${DRILLING}` });
    expect(head).toHaveTextContent("51 сигнал · средний балл");
    expect(listSignals).not.toHaveBeenCalled();

    fireEvent.click(head);

    expect(await screen.findByText("Сигнал 100")).toBeInTheDocument();
    expect(vi.mocked(listSignals).mock.lastCall?.[0]).toMatchObject({ theme: DRILLING, offset: 0, limit: 50, sort: "score_desc" });
    expect(screen.queryByText("Добыча раз")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Показать ещё 1 (осталось 1)" }));

    expect(await screen.findByText("Сигнал 150")).toBeInTheDocument();
    expect(vi.mocked(listSignals).mock.lastCall?.[0]).toMatchObject({ theme: DRILLING, offset: 50 });
    expect(screen.queryByRole("button", { name: /Показать ещё/ })).not.toBeInTheDocument();
  });

  it("пустой поиск называет запрос, «Сбросить фильтры» и поиск во всех месяцах", async () => {
    serve([card(1), card(2, { digest_month: "2026-10", title_ru: "Октябрьский робот" })]);
    renderShowcase();
    await screen.findByText("Сигнал 1");

    fireEvent.change(screen.getByRole("textbox", { name: /^Поиск/ }), { target: { value: "робот" } });

    expect(await screen.findByText("По запросу «робот» сигналов нет за декабрь 2026.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Искать во всех месяцах" }));
    expect(await screen.findByText("Октябрьский робот")).toBeInTheDocument();

    fireEvent.change(screen.getByRole("textbox", { name: /^Поиск/ }), { target: { value: "ничего такого" } });
    fireEvent.click(await screen.findByRole("button", { name: "Сбросить фильтры" }));
    await waitFor(() => expect(screen.getByRole("textbox", { name: /^Поиск/ })).toHaveValue(""));
  });
});

describe("одна карточка", () => {
  const rich = card(7, {
    title_ru: "SLB и PDO масштабируют автоматизацию бурения", score: 78, score_step: "полезный",
    participants_json: ["SLB", "PDO", "ONGC", "Halliburton", "Weatherford"].map((name) => ({ name, quote: name })),
    event_countries: ["Оман", "Индия"], event_date: "2026-11-30",
    oilfield_relevance: "direct", oilfield_application: "Автономное бурение на суше",
    why_interesting: "Контракт и измеримые улучшения", card_set_by: { why_interesting: "agent" },
  });

  it("строка: заголовок на главную публикацию, кто, где и когда без темы; справа номер и ступень словом", async () => {
    serve([rich]);
    renderShowcase();

    const title = await screen.findByRole("link", { name: "SLB и PDO масштабируют автоматизацию бурения" });
    expect(title).toHaveAttribute("href", "https://news.example/7");
    expect(title).toHaveAttribute("target", "_blank");
    const row = title.closest("article") as HTMLElement;
    const line = row.querySelector(".signalCardLine") as HTMLElement;
    expect(line).toHaveTextContent("SLB, PDO, ONGC и ещё 2");
    expect(line).toHaveTextContent("Страна события: Оман, Индия");
    expect(line).toHaveTextContent("Дата события: 30.11.2026");
    expect(line).toHaveTextContent("Поступил: 02.12.2026");
    expect(line).not.toHaveTextContent(DRILLING);
    expect(within(row).getByText("№7")).toBeInTheDocument();
    expect(within(row).getByTitle("Балл судьи радара")).toHaveTextContent("78Полезный");
    expect(within(row).getByRole("button", { name: "Раскрыть сигнал" })).toHaveAttribute("aria-expanded", "false");
  });

  it("раскрытая на компьютере: сверху «Оценить», форма под полосой, суть, блоки, «Подробнее» свёрнуто", async () => {
    serve([rich]);
    renderShowcase();
    const row = (await screen.findByText("SLB и PDO масштабируют автоматизацию бурения")).closest("article") as HTMLElement;

    fireEvent.click(within(row).getByRole("button", { name: "Раскрыть сигнал" }));

    const detail = row.querySelector(".signalCardDetail") as HTMLElement;
    const order = [...detail.children].map((node) => node.className || node.tagName);
    expect(order).toEqual(["signalCardActions", "signalCardSummary", "signalCardBlocks", "signalCardMore"]);
    const rate = within(row).getByRole("button", { name: "Оценить" });
    expect(rate).toHaveAttribute("aria-expanded", "false");
    expect([...(row.querySelector(".signalCardBlocks") as HTMLElement).querySelectorAll("h3")].map((node) => node.textContent))
      .toEqual(["Почему важно", "Применение в нефтесервисе", "Публикации 1"]);
    const more = within(row).getByRole("button", { name: /^Подробнее/ });
    expect(more).toHaveAttribute("aria-expanded", "false");
    expect(row.querySelector(".signalAttributes")).toBeNull();

    fireEvent.click(rate);

    expect(rate).toHaveAttribute("aria-expanded", "true");
    expect((row.querySelector(".signalCardActions") as HTMLElement).nextElementSibling)
      .toContainElement(within(row).getByLabelText("Оценка сигнала"));
    fireEvent.click(more);
    expect(row.querySelector(".signalAttributes")).not.toBeNull();
  });

  it("узкий экран: карточка своим экраном, внизу «Оценить» и «В дайджест», форма листом, «Назад» к строке", async () => {
    narrowScreen(true);
    vi.mocked(updateSignal).mockResolvedValue({ ok: true });
    serve([rich]);
    renderShowcase();
    const toggle = await screen.findByRole("button", { name: "Раскрыть сигнал" });

    fireEvent.click(toggle);

    const screenCard = screen.getByRole("dialog", { name: "SLB и PDO масштабируют автоматизацию бурения" });
    const back = within(screenCard).getByRole("button", { name: /Назад/ });
    expect(back).toHaveFocus();
    const bottom = screenCard.querySelector(".signalCardScreenBottom") as HTMLElement;
    const rate = within(bottom).getByRole("button", { name: "Оценить" });
    expect(within(bottom).getByRole("button", { name: "В дайджест" })).toBeInTheDocument();
    // Полосы действий сверху на узком экране нет: «Оценить» одна, внизу.
    expect(within(screenCard).getAllByRole("button", { name: "Оценить" })).toHaveLength(1);

    // Страница под окном не прокручивается, Tab не уходит из окна.
    expect(document.body.style.overflow).toBe("hidden");
    const focusable = [...screenCard.querySelectorAll<HTMLElement>("a[href], button:not([disabled]), select, input, textarea")];
    focusable[focusable.length - 1].focus();
    fireEvent.keyDown(focusable[focusable.length - 1], { key: "Tab" });
    expect(back).toHaveFocus();

    fireEvent.click(rate);
    const sheet = within(screenCard).getByRole("dialog", { name: "Оценка карточки" });
    expect(sheet).toContainElement(within(screenCard).getByLabelText("Оценка сигнала"));
    // Фокус переходит в форму; Esc закрывает только её и возвращает фокус на «Оценить».
    expect(sheet).toContainElement(document.activeElement as HTMLElement);
    fireEvent.keyDown(document.activeElement as HTMLElement, { key: "Escape" });
    expect(within(screenCard).queryByRole("dialog", { name: "Оценка карточки" })).not.toBeInTheDocument();
    expect(screen.getByRole("dialog", { name: "SLB и PDO масштабируют автоматизацию бурения" })).toBeInTheDocument();
    expect(rate).toHaveFocus();

    fireEvent.click(within(bottom).getByRole("button", { name: "В дайджест" }));
    expect(await within(bottom).findByRole("button", { name: "✓ В дайджесте" })).toBeInTheDocument();

    await act(async () => {
      fireEvent.click(back);
      await new Promise((resolve) => window.requestAnimationFrame(() => resolve(undefined)));
    });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Раскрыть сигнал" })).toHaveFocus();
    expect(document.body.style.overflow).toBe("");
  });

  it("в закрытом для отметок месяце вместо кнопки строка текста", async () => {
    serve([
      card(8, { digest_month: "2026-10", digest_locked: true, title_ru: "Архивный" }),
      card(9, { digest_month: "2026-10", digest_locked: true, selected_for_digest: true, title_ru: "В выпуске" }),
    ]);
    render(<SignalRadarPage onUnauthorized={() => undefined} showToast={() => undefined} />);
    fireEvent.change(await screen.findByRole("combobox", { name: "Месяц" }), { target: { value: "2026-10" } });

    const archived = (await screen.findByText("Архивный")).closest("article") as HTMLElement;
    expect(within(archived).getByText("Октябрь 2026 в архиве: только просмотр")).toBeInTheDocument();
    const chosen = screen.getByText("В выпуске").closest("article") as HTMLElement;
    expect(within(chosen).getByText("В выпуске октября 2026")).toBeInTheDocument();
    for (const row of [archived, chosen]) {
      expect(within(row).queryByRole("button", { name: /дайджест/ })).not.toBeInTheDocument();
    }
  });
});

describe("узкий экран: шапка витрины как в выбранном виде", () => {
  it("под поиском сразу «Фильтры»: тема и порядок в панели, выбранная тема чипом и в числе на кнопке", async () => {
    narrowScreen(true);
    serve([card(1), card(2, { theme: PRODUCTION, title_ru: "Добыча раз" })]);
    renderShowcase();
    await screen.findByRole("button", { name: `Раскрыть группу ${DRILLING}` });

    expect(screen.getByRole("textbox", { name: /^Поиск/ })).toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "Тема" })).not.toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "Сортировка" })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Фильтры" }));
    const panel = screen.getByRole("group", { name: "Фильтры" });
    expect(within(panel).getByRole("combobox", { name: "Сортировка" })).toBeInTheDocument();
    fireEvent.change(within(panel).getByRole("combobox", { name: "Тема" }), { target: { value: PRODUCTION } });

    expect(await screen.findByRole("button", { name: `Снять: Тема: ${PRODUCTION}` })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Фильтры · 1" })).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("button", { name: `Раскрыть группу ${DRILLING}` })).not.toBeInTheDocument());
  });

  it("на компьютере тема и порядок на виду, чипа темы нет", async () => {
    serve([card(1), card(2, { theme: PRODUCTION, title_ru: "Добыча раз" })]);
    renderShowcase();
    fireEvent.change(await screen.findByRole("combobox", { name: "Тема" }), { target: { value: PRODUCTION } });

    await waitFor(() => expect(screen.queryByRole("button", { name: `Раскрыть группу ${DRILLING}` })).not.toBeInTheDocument());
    expect(screen.queryByRole("button", { name: /^Снять: Тема/ })).not.toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Сортировка" })).toBeInTheDocument();
  });
});

describe("движение по каталогу анимаций", () => {
  it("на узком экране с разрешённым движением экран карточки уходит назад анимацией и исчезает после неё", async () => {
    vi.stubGlobal("matchMedia", (query: string) => ({
      matches: query.includes("max-width"), media: query, addEventListener: () => undefined, removeEventListener: () => undefined,
    }));
    document.documentElement.style.setProperty("--ot-duration-pop", "60ms");
    try {
      serve([card(1)]);
      renderShowcase();
      fireEvent.click(await screen.findByRole("button", { name: "Раскрыть сигнал" }));
      const dialog = screen.getByRole("dialog", { name: "Сигнал 1" });
      expect(dialog).not.toHaveClass("leaving");

      fireEvent.click(within(dialog).getByRole("button", { name: /Назад/ }));

      expect(screen.getByRole("dialog", { name: "Сигнал 1" })).toHaveClass("leaving");
      await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    } finally {
      document.documentElement.style.removeProperty("--ot-duration-pop");
    }
  });
});

describe("служебное и сбои", () => {
  it("сбой загрузки группы: карточек прежней выборки нет, видно, что делать", async () => {
    serve([card(1), card(2, { theme: PRODUCTION, title_ru: "Добыча раз" }), card(3, { digest_month: "2026-11" })]);
    renderShowcase();
    fireEvent.click(await screen.findByRole("button", { name: `Раскрыть группу ${DRILLING}` }));
    expect(await screen.findByText("Сигнал 1")).toBeInTheDocument();

    vi.mocked(listSignals).mockRejectedValue(new Error("сеть"));
    fireEvent.change(screen.getByRole("combobox", { name: "Месяц" }), { target: { value: "2026-11" } });

    expect(await screen.findByText("Не удалось загрузить сигналы темы. Нажмите «Обновить».")).toBeInTheDocument();
    expect(screen.queryByText("Сигнал 1")).not.toBeInTheDocument();
  });

  it("карточка ушла из выборки после оценки: фокус на соседней строке, а не потерян", async () => {
    serve([card(1, { score: 90 }), card(2, { score: 80 })]);
    vi.mocked(createSignalFeedback).mockResolvedValue({ ok: true, event_id: 5, applied: true, removed: true });
    renderShowcase();
    const first = (await screen.findByText("Сигнал 1")).closest("article") as HTMLElement;
    fireEvent.click(within(first).getByRole("button", { name: "Раскрыть сигнал" }));
    fireEvent.click(within(first).getByRole("button", { name: "Оценить" }));
    fireEvent.change(within(first).getByLabelText("Оценка сигнала"), { target: { value: "reject" } });
    fireEvent.click(within(first).getByRole("button", { name: "Сохранить" }));

    const second = (await screen.findByText("Сигнал 2")).closest("article") as HTMLElement;
    await waitFor(() => expect(within(second).getByRole("button", { name: "Раскрыть сигнал" })).toHaveFocus());
  });

  it("плашка здоровья поиска только у радара: в бизнес-ленте администратор её не запрашивает", async () => {
    serve([card(1)]);
    render(<SignalRadarPage onUnauthorized={() => undefined} showToast={() => undefined} showcase="business" isAdmin />);
    await screen.findByRole("combobox", { name: "Месяц" });
    expect(getSignalSearchHealth).not.toHaveBeenCalled();
  });
});
