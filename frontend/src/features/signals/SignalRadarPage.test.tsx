import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  createSignalFeedback,
  editIssueMaterial,
  getSignalDictionaries,
  getSignalSearchHealth,
  getSignalSummary,
  listSignals,
  returnSignal,
  updateSignal,
  type SignalQuery,
  type SignalSearchHealth,
  type SignalSummary,
} from "../../api/signals";
import type { Signal } from "../../api/types";
import { SignalRadarPage } from "./SignalRadarPage";
import { inGroup, summaryThemes } from "./showcaseTestServer";
import { GROUP_PAGE_SIZE as RADAR_PAGE_SIZE } from "./useShowcaseData";

const baseSignal: Signal = {
  id: 107,
  signal_key: "k107",
  title: "MethaneSAT lost contact",
  title_ru: "Потеря связи со спутником MethaneSAT",
  theme: "Экология",
  summary: "Спутник мониторинга метана перестал выходить на связь.",
  thesis: null,
  transferability: "Спутниковый мониторинг утечек",
  maturity: "watch",
  confidence: 0.7,
  score: 72,
  why_now: "Сбой единственного открытого спутника",
  why_not_noise: null,
  companies_json: ["EDF / MethaneSAT"],
  industries_json: [],
  evidence_count: 2,
  first_seen_at: null,
  last_seen_at: null,
  created_at: null,
  updated_at: null,
  evidence: [],
};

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

const DEFAULT_CARDS: Signal[] = [
  { ...baseSignal, interest_score: 91.4, why_interesting: "Единственный открытый источник данных по метану" },
  { ...baseSignal, id: 3, signal_key: "k3", title_ru: "Карточка без ревью пачки" },
];

// Сервер радара в миниатюре: выборка, страница и числа над списком считаются «на сервере»
// по всем карточкам, а не по тем, что экран уже загрузил.
function matches(card: Signal, query: SignalQuery) {
  const q = (query.q || "").toLowerCase();
  const arrival = (card.first_seen_at || "").slice(0, 10);
  return (
    inGroup(card, query.theme)
    && (!query.maturity || card.maturity === query.maturity)
    && (!q || `${card.title_ru || ""} ${card.title}`.toLowerCase().includes(q))
    && (query.minScore == null || card.score >= query.minScore)
    && (query.maxScore == null || card.score <= query.maxScore)
    && (!query.since || arrival >= query.since)
    && (!query.until || arrival <= query.until)
  );
}

function ordered(cards: Signal[], sort: SignalQuery["sort"]) {
  const seen = (card: Signal) => card.first_seen_at || "";
  if (sort === "date_desc") return [...cards].sort((a, b) => seen(b).localeCompare(seen(a)));
  if (sort === "score_asc") return [...cards].sort((a, b) => a.score - b.score);
  return [...cards].sort((a, b) => b.score - a.score);
}

type Tiles = Omit<SignalSummary, "matching" | "themes">;

function serve(cards: Signal[], tiles: Partial<Tiles> = {}) {
  // Своя копия: «В дайджест» и отзывы меняют её, а не общие заготовки карточек; ответы:
  // снимки на момент ответа, как у настоящего сервера.
  const state = cards.map((card) => ({ ...card }));
  vi.mocked(listSignals).mockImplementation(async (query: SignalQuery = {}) => {
    const offset = query.offset ?? 0;
    return ordered(state.filter((card) => matches(card, query)), query.sort)
      .slice(offset, offset + (query.limit ?? 100))
      .map((card) => ({ ...card }));
  });
  vi.mocked(getSignalSummary).mockImplementation(async (query: SignalQuery = {}) => {
    return {
      total: state.length,
      new_7d: 0,
      in_digest: state.filter((card) => card.selected_for_digest).length,
      with_feedback: state.filter((card) => Number(card.feedback_count || 0) > 0).length,
      merged: state.reduce((sum, card) => sum + Number(card.merged_count || 0), 0),
      ...tiles,
      matching: state.filter((card) => matches(card, query)).length,
      themes: summaryThemes(state.filter((card) => matches(card, { ...query, theme: undefined }))),
    };
  });
  vi.mocked(updateSignal).mockImplementation(async (signalId, patch) => {
    const card = state.find((item) => item.id === signalId);
    if (card && patch.selected_for_digest != null) card.selected_for_digest = patch.selected_for_digest;
    return { ok: true };
  });
  vi.mocked(createSignalFeedback).mockImplementation(async (payload) => {
    const card = state.find((item) => item.id === payload.signal_id);
    // Блок ОС: запись с оценкой, причиной или комментарием; только она идёт в счётчик (решение владельца 03.11).
    const block = payload.verdict || payload.reason || payload.comment
      ? { id: 1, author: "radar@example.test", verdict: payload.verdict ?? null, reason: payload.reason ?? null,
          comment: payload.comment || null, created_at: "2026-11-03T10:00:00Z" }
      : null;
    if (card && block) {
      card.feedback_count = Number(card.feedback_count || 0) + 1;
      card.feedback_blocks = [...(card.feedback_blocks || []), block];
    }
    return { ok: true, event_id: 1, applied: true, block };
  });
}

// Ответ, который придёт, когда тест скажет: выборка «в пути».
function deferred<T>() {
  let resolve: (value: T) => void = () => undefined;
  const promise = new Promise<T>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

function tileValue(label: string) {
  return screen.getByText(label).closest(".statCardReact")?.querySelector(".statValueReact")?.textContent;
}

// Раскрыть «Подробнее» раскрытой карточки: флаги, балл по критериям и ход решения свёрнуты там.
function openMore(root: HTMLElement) {
  for (const button of within(root).getAllByRole("button", { name: /^Подробнее/ })) {
    if (button.getAttribute("aria-expanded") !== "true") fireEvent.click(button);
  }
}

// Значение атрибута раскрытой карточки: таблица «подпись: значение» (пересмотр 23.10).
function attribute(root: HTMLElement, label: string) {
  const cell = within(root.querySelector(".signalAttributes") as HTMLElement).getByText(label).closest(".signalAttribute");
  return cell?.querySelector("dd")?.textContent;
}

// Выборка, которую отправил экран: фильтры из запроса сводки (группы запрашивают список каждая со своей темой),
// порядок, страница и число публикаций из последнего запроса списка.
// Запрос карточек раскрытой группы: её тема, порядок, страница.
function lastGroupQuery(): SignalQuery {
  return vi.mocked(listSignals).mock.lastCall?.[0] ?? {};
}

function lastListQuery(): SignalQuery {
  const list = vi.mocked(listSignals).mock.lastCall?.[0] ?? {};
  const summary = vi.mocked(getSignalSummary).mock.lastCall?.[0] ?? {};
  return { ...summary, sort: list.sort, limit: list.limit, offset: list.offset, evidenceLimit: list.evidenceLimit };
}

// Прогон 27.09 в 07:15 МСК (04:15 UTC): поиск GPT не ответил во всех темах. Причина: первая ошибка поиска, как её
// записал сервер.
const FIRST_ERROR = "AIClientError: OpenAI API error 429: Rate limit reached";
const failedEverywhere: SignalSearchHealth = {
  run_id: 31,
  job_id: 5120,
  run_at: "2026-09-27T04:15:02+00:00",
  status: "failed",
  signals: 0,
  topics: 13,
  failed: 13,
  first_error: FIRST_ERROR,
};

function renderRadar(isAdmin: boolean) {
  render(<SignalRadarPage onUnauthorized={() => undefined} showToast={() => undefined} isAdmin={isAdmin} />);
}

describe("SignalRadarPage", () => {
  beforeEach(() => {
    vi.mocked(getSignalSearchHealth).mockReset();
    vi.mocked(listSignals).mockReset();
    vi.mocked(getSignalSummary).mockReset();
    vi.mocked(createSignalFeedback).mockReset();
    vi.mocked(updateSignal).mockReset();
    serve(DEFAULT_CARDS);
  });

  it("показывает «почему интересно» только там, где ревью пачки его дало", async () => {
    render(<SignalRadarPage onUnauthorized={() => undefined} showToast={() => undefined} />);
    await screen.findByText("Карточка без ревью пачки");
    for (const button of screen.getAllByRole("button", { name: "Раскрыть сигнал" })) fireEvent.click(button);

    expect(await screen.findByText("Единственный открытый источник данных по метану")).toBeInTheDocument();
    expect(screen.getAllByText(/Почему интересно/)).toHaveLength(1);
    expect(screen.getByText(/Почему интересно · 91/)).toBeInTheDocument();
  });

  it("админ видит плашку: поиск не ответил во всех темах, причина в тексте сервера", async () => {
    vi.mocked(getSignalSearchHealth).mockResolvedValue({ search_health: failedEverywhere });

    renderRadar(true);

    expect(
      await screen.findByText(
        `Прогон 27.09 в 07:15: поиск не ответил в 13 из 13 тем (${FIRST_ERROR}). Новых сигналов нет.`,
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveClass("archiveNotice");
  });

  it("админ видит плашку и при частичном сбое, а без текста ошибки без скобок", async () => {
    vi.mocked(getSignalSearchHealth).mockResolvedValue({
      search_health: { ...failedEverywhere, status: "ok", failed: 1, signals: 4, first_error: null },
    });

    renderRadar(true);

    expect(await screen.findByText("Прогон 27.09 в 07:15: поиск не ответил в 1 из 13 тем.")).toBeInTheDocument();
  });

  it("обычный пользователь плашку не видит и здоровье поиска не запрашивает", async () => {
    vi.mocked(getSignalSearchHealth).mockResolvedValue({ search_health: failedEverywhere });

    renderRadar(false);

    expect(await screen.findByText("Карточка без ревью пачки")).toBeInTheDocument();
    expect(getSignalSearchHealth).not.toHaveBeenCalled();
    expect(screen.queryByText(/поиск не ответил/)).not.toBeInTheDocument();
  });

  it("ссылка из «Журнала обмена» (?q=#номер) сразу ищет карточку по номеру", async () => {
    window.history.replaceState(null, "", "/?screen=signal-radar&q=%23501");
    try {
      renderRadar(false);
      await waitFor(() => expect(lastListQuery().q).toBe("#501"));
      // Первый же запрос ищет номер, и во всех месяцах: карточка найдётся, в каком бы месяце она ни была.
      expect(vi.mocked(getSignalSummary).mock.calls[0]?.[0]).toMatchObject({ q: "#501", month: "all" });
      expect(screen.getByRole("combobox", { name: "Месяц" })).toHaveValue("all");
    } finally {
      window.history.replaceState(null, "", "/");
    }
  });

  it("после успешного прогона плашки нет", async () => {
    vi.mocked(getSignalSearchHealth).mockResolvedValue({
      search_health: { ...failedEverywhere, status: "ok", failed: 0, signals: 9, first_error: null },
    });

    renderRadar(true);

    expect(await screen.findByText("Карточка без ревью пачки")).toBeInTheDocument();
    expect(getSignalSearchHealth).toHaveBeenCalledTimes(1);
    expect(screen.queryByText(/поиск не ответил/)).not.toBeInTheDocument();
  });

  describe("экран для коллег заказчика", () => {
    const drilling = {
      ...baseSignal,
      id: 21,
      signal_key: "k21",
      theme: "Бурение",
      title_ru: "Роботизированная буровая установка",
      score: 80,
      first_seen_at: "2026-09-25T09:00:00Z",
      evidence: [
        { id: 1, signal_id: 21, article_id: null, source_url: "https://worldoil.com/a", title: "Robotic rig",
          title_ru: null, publisher: "worldoil.com", published_at: null } as never,
      ],
    };
    const ecology = { ...baseSignal, id: 22, signal_key: "k22", theme: "Экология", title_ru: "Спутник MethaneSAT", score: 60 };

    beforeEach(() => {
      serve([drilling, ecology]);
    });

    it("сигналы — блоками по темам, как бизнес-сигналы: свёрнуты, раскрываются", async () => {
      renderRadar(false);

      expect(await screen.findByRole("button", { name: "Раскрыть группу Бурение" })).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Раскрыть группу Экология" })).toBeInTheDocument();
      expect(screen.queryByText("Роботизированная буровая установка")).not.toBeInTheDocument();

      fireEvent.click(screen.getByRole("button", { name: "Развернуть всё" }));

      // Раскрытая группа сама загружает свои карточки: запрос с её темой.
      expect(await screen.findByText("Роботизированная буровая установка")).toBeInTheDocument();
      expect(vi.mocked(listSignals).mock.calls.map((call) => call[0]?.theme).sort()).toEqual(["Бурение", "Экология"]);
      expect(screen.getByText("Спутник MethaneSAT")).toBeInTheDocument();
    });

    it("число в заголовке блока склоняется: 1 сигнал, 2 сигнала, 5 сигналов", async () => {
      const block = (theme: string, count: number, firstId: number) =>
        Array.from({ length: count }, (_, index) => ({
          ...ecology, id: firstId + index, signal_key: `k${firstId + index}`, theme, title_ru: `${theme} ${index + 1}`,
        }));
      serve([drilling, ...block("Экология", 2, 40), ...block("Добыча", 5, 50)]);
      renderRadar(false);

      await screen.findByRole("button", { name: "Раскрыть группу Бурение" });
      // Число и средний балл в шапке из сводки месяца, а не из загруженных карточек.
      expect(screen.getByText("1 сигнал · средний балл")).toBeInTheDocument();
      expect(screen.getByText("2 сигнала · средний балл")).toBeInTheDocument();
      expect(screen.getByText("5 сигналов · средний балл")).toBeInTheDocument();
      expect(listSignals).not.toHaveBeenCalled();
    });

    it("обычный пользователь оставляет ОС, в оценках есть «Не тот блок»", async () => {
      renderRadar(false);
      fireEvent.click(await screen.findByRole("button", { name: "Раскрыть группу Бурение" }));
      fireEvent.click(await screen.findByRole("button", { name: "Раскрыть сигнал" }));

      fireEvent.click(screen.getByRole("button", { name: "Оценить" }));

      expect(
        screen.getByRole("option", { name: "Не тот блок — бизнес-сигнал, а не технология" }),
      ).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Сохранить" })).toBeInTheDocument();
    });

    it("ранние карточки со свободной темой — в группе «Без темы» последней, их темы не в фильтре тем", async () => {
      serve([
        drilling,
        { ...ecology, id: 31, signal_key: "k31", theme: "HSE/бурение", theme_is_topic: false, title_ru: "Ранняя 1" },
        { ...ecology, id: 32, signal_key: "k32", theme: "R&D / добыча лития", theme_is_topic: false, title_ru: "Ранняя 2" },
      ]);
      renderRadar(false);

      const early = await screen.findByRole("button", { name: "Раскрыть группу Без темы" });
      const groups = screen.getAllByRole("button", { name: /^Раскрыть группу/ });
      expect(groups[groups.length - 1]).toBe(early);
      expect(await screen.findByRole("option", { name: "Бурение" })).toBeInTheDocument();
      expect(screen.queryByRole("option", { name: "HSE/бурение" })).not.toBeInTheDocument();
    });

    it("блок, раскрытый поиском, всё равно сворачивается кнопкой", async () => {
      renderRadar(false);
      await screen.findByRole("button", { name: "Раскрыть группу Бурение" });

      fireEvent.change(screen.getByRole("textbox", { name: /^Поиск/ }), { target: { value: "буровая" } });
      expect(await screen.findByText("Роботизированная буровая установка")).toBeInTheDocument();
      await waitFor(() => expect(lastListQuery().q).toBe("буровая"));

      fireEvent.click(await screen.findByRole("button", { name: "Свернуть группу Бурение" }));
      expect(screen.queryByText("Роботизированная буровая установка")).not.toBeInTheDocument();
    });

    it("поиск — на сервере по всему радару", async () => {
      const deep = { ...drilling, id: 151, signal_key: "k151", title_ru: "Сейсморазведка с дронов", score: 12 };
      serve([drilling, ecology, deep]);
      vi.mocked(listSignals).mockImplementationOnce(async () => [drilling, ecology]);
      renderRadar(false);
      await screen.findByRole("button", { name: "Раскрыть группу Бурение" });

      // Не длиннее, чем принимает API (q ≤ 200): иначе 422 с сырым текстом ошибки.
      expect(screen.getByRole("textbox", { name: /^Поиск/ })).toHaveAttribute("maxlength", "200");
      fireEvent.change(screen.getByRole("textbox", { name: /^Поиск/ }), { target: { value: "дронов" } });

      expect(await screen.findByText("Сейсморазведка с дронов")).toBeInTheDocument();
      expect(lastListQuery()).toMatchObject({ q: "дронов", offset: 0 });
      expect(screen.queryByText("Роботизированная буровая установка")).not.toBeInTheDocument();
    });

    it("запрос уходит через 400 мс после последней буквы — как у ленты", async () => {
      vi.useFakeTimers();
      try {
        renderRadar(false);
        await act(async () => {
          await vi.advanceTimersByTimeAsync(0);
        });
        expect(getSignalSummary).toHaveBeenCalledTimes(1);
        const input = screen.getByRole("textbox", { name: /^Поиск/ });

        fireEvent.change(input, { target: { value: "бур" } });
        await act(async () => {
          await vi.advanceTimersByTimeAsync(300);
        });
        fireEvent.change(input, { target: { value: "буровая" } });
        await act(async () => {
          await vi.advanceTimersByTimeAsync(399);
        });
        expect(getSignalSummary).toHaveBeenCalledTimes(1);

        await act(async () => {
          await vi.advanceTimersByTimeAsync(1);
        });
        // Одна выборка на всё слово, а не на каждую букву.
        expect(getSignalSummary).toHaveBeenCalledTimes(2);
        expect(lastListQuery()).toMatchObject({ q: "буровая" });
      } finally {
        vi.useRealTimers();
      }
    });

    it("фильтр сменили, пока сохранялся отзыв «дубль», — список перечитан по новому фильтру", async () => {
      type SaveResult = Awaited<ReturnType<typeof createSignalFeedback>>;
      let finishSave: (result: SaveResult) => void = () => undefined;
      vi.mocked(createSignalFeedback).mockImplementation(
        () => new Promise<SaveResult>((resolve) => {
          finishSave = resolve;
        }),
      );
      renderRadar(false);
      fireEvent.click(await screen.findByRole("button", { name: "Раскрыть группу Бурение" }));
      fireEvent.click(await screen.findByRole("button", { name: "Раскрыть сигнал" }));
      fireEvent.click(screen.getByRole("button", { name: "Оценить" }));
      fireEvent.change(screen.getByLabelText("ID дубля"), { target: { value: "22" } });
      fireEvent.click(screen.getByRole("button", { name: "Сохранить" }));

      fireEvent.change(screen.getByRole("combobox", { name: /^Тема/ }), { target: { value: "Экология" } });
      await waitFor(() => expect(lastListQuery()).toMatchObject({ theme: "Экология" }));
      const callsBefore = vi.mocked(listSignals).mock.calls.length;

      await act(async () => {
        finishSave({ ok: true, event_id: 9, applied: true, merged: true });
      });

      await waitFor(() => expect(vi.mocked(listSignals).mock.calls.length).toBeGreaterThan(callsBefore));
      expect(lastListQuery()).toMatchObject({ theme: "Экология" });
      await waitFor(() =>
        expect(screen.queryByRole("button", { name: /группу Бурение/ })).not.toBeInTheDocument(),
      );
      expect(screen.getByRole("combobox", { name: /^Тема/ })).toHaveValue("Экология");
    });

    it("после склейки дубля догруженное «Показать ещё» не пропадает", async () => {
      serve(Array.from({ length: RADAR_PAGE_SIZE + 1 }, (_, index) => ({
        ...drilling,
        id: 1000 + index,
        signal_key: `k${1000 + index}`,
        title_ru: `Сигнал номер ${index + 1}`,
      })));
      vi.mocked(createSignalFeedback).mockResolvedValue({ ok: true, event_id: 9, applied: true, merged: true });
      renderRadar(false);
      fireEvent.click(await screen.findByRole("button", { name: "Показать ещё 1 (осталось 1)" }));
      await screen.findByText(`Сигнал номер ${RADAR_PAGE_SIZE + 1}`);

      fireEvent.click(screen.getAllByRole("button", { name: "Раскрыть сигнал" })[0]);
      fireEvent.click(screen.getByRole("button", { name: "Оценить" }));
      fireEvent.change(screen.getByLabelText("ID дубля"), { target: { value: "1001" } });
      fireEvent.click(screen.getByRole("button", { name: "Сохранить" }));

      await waitFor(() => expect(lastGroupQuery()).toMatchObject({ offset: 0, limit: RADAR_PAGE_SIZE + 1 }));
      expect(await screen.findByText(`Сигнал номер ${RADAR_PAGE_SIZE + 1}`)).toBeInTheDocument();
    });

    it("выбрал тему — видны только её карточки, без «Обновить»", async () => {
      renderRadar(false);
      await screen.findByRole("button", { name: "Раскрыть группу Экология" });

      fireEvent.change(await screen.findByRole("combobox", { name: /^Тема/ }), { target: { value: "Бурение" } });

      await waitFor(() =>
        expect(screen.queryByRole("button", { name: /группу Экология/ })).not.toBeInTheDocument(),
      );
      // Блок выбранной темы раскрыт сам.
      expect(await screen.findByText("Роботизированная буровая установка")).toBeInTheDocument();
      await waitFor(() => expect(lastListQuery()).toMatchObject({ theme: "Бурение" }));
      // Список тем не сжимается до выбранной: он: со всего радара, а не с выборки.
      expect(screen.getByRole("option", { name: "Экология" })).toBeInTheDocument();
    });

    it("решение радара тоже применяется сразу", async () => {
      serve([drilling, { ...ecology, maturity: "proven" }]);
      renderRadar(false);
      await screen.findByRole("button", { name: "Раскрыть группу Бурение" });

      fireEvent.click(screen.getByRole("button", { name: "Фильтры" }));
      fireEvent.change(screen.getByRole("combobox", { name: /^Решение платформы/ }), { target: { value: "proven" } });

      await waitFor(() =>
        expect(screen.queryByRole("button", { name: /группу Бурение/ })).not.toBeInTheDocument(),
      );
      expect(lastListQuery()).toMatchObject({ maturity: "proven" });
    });

    it("«Показать ещё» догружает следующую страницу с сервера", async () => {
      const many = Array.from({ length: RADAR_PAGE_SIZE + 1 }, (_, index) => ({
        ...drilling,
        id: 1000 + index,
        signal_key: `k${1000 + index}`,
        title_ru: `Сигнал номер ${index + 1}`,
      }));
      serve(many);
      renderRadar(false);

      fireEvent.click(await screen.findByRole("button", { name: "Показать ещё 1 (осталось 1)" }));

      expect(await screen.findByText(`Сигнал номер ${RADAR_PAGE_SIZE + 1}`)).toBeInTheDocument();
      expect(lastListQuery()).toMatchObject({ offset: RADAR_PAGE_SIZE });
      expect(screen.queryByRole("button", { name: /Показать ещё/ })).not.toBeInTheDocument();
    });

    it("во время новой выборки «Показать ещё» недоступна и не догружает к старому списку", async () => {
      serve(Array.from({ length: RADAR_PAGE_SIZE + 1 }, (_, index) => ({
        ...drilling,
        id: 1000 + index,
        signal_key: `k${1000 + index}`,
        title_ru: `Сигнал номер ${index + 1}`,
      })));
      renderRadar(false);
      const more = await screen.findByRole("button", { name: "Показать ещё 1 (осталось 1)" });

      fireEvent.change(screen.getByRole("textbox", { name: /^Поиск/ }), { target: { value: "номер 10" } });

      expect(more).toBeDisabled();
      fireEvent.click(more);
      expect(vi.mocked(listSignals).mock.calls.some(([query]) => query?.offset === RADAR_PAGE_SIZE)).toBe(false);
      await waitFor(() => expect(lastListQuery()).toMatchObject({ q: "номер 10", offset: 0 }));
    });

    it("«В дайджест», нажатое во время новой выборки, не откатывается её ответом", async () => {
      serve([drilling]);
      renderRadar(false);
      await screen.findByRole("button", { name: "В дайджест" });
      const stale = deferred<Signal[]>();
      vi.mocked(listSignals).mockImplementationOnce(() => stale.promise);
      fireEvent.click(screen.getByRole("button", { name: "Фильтры" }));
      fireEvent.change(screen.getByRole("combobox", { name: /^Решение платформы/ }), { target: { value: "watch" } });
      await waitFor(() => expect(lastListQuery()).toMatchObject({ maturity: "watch" }));

      fireEvent.click(screen.getByRole("button", { name: "В дайджест" }));
      expect(await screen.findByRole("button", { name: "Убрать из дайджеста" })).toBeInTheDocument();
      // Ответ выборки, собранный до отметки, приходит последним.
      await act(async () => {
        stale.resolve([{ ...drilling }]);
      });

      expect(await screen.findByRole("button", { name: "Убрать из дайджеста" })).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "В дайджест" })).not.toBeInTheDocument();
    });

    it("отзыв, сохранённый во время новой выборки, не откатывается её ответом", async () => {
      serve([drilling]);
      renderRadar(false);
      fireEvent.click(await screen.findByRole("button", { name: "Раскрыть сигнал" }));
      fireEvent.click(screen.getByRole("button", { name: "Оценить" }));
      fireEvent.change(screen.getByLabelText("Оценка сигнала"), { target: { value: "approved" } });
      const stale = deferred<Signal[]>();
      vi.mocked(listSignals).mockImplementationOnce(() => stale.promise);
      fireEvent.click(screen.getByRole("button", { name: "Фильтры" }));
      fireEvent.change(screen.getByRole("combobox", { name: /^Решение платформы/ }), { target: { value: "watch" } });
      await waitFor(() => expect(lastListQuery()).toMatchObject({ maturity: "watch" }));

      fireEvent.click(screen.getByRole("button", { name: "Сохранить" }));
      expect(await screen.findByRole("heading", { name: "Оценки людей 1" })).toBeInTheDocument();
      await act(async () => {
        stale.resolve([{ ...drilling }]);
      });

      expect(await screen.findByRole("heading", { name: "Оценки людей 1" })).toBeInTheDocument();
    });

    it("«Сначала новые» — сортировка с сервера внутри темы, группы тем по алфавиту", async () => {
      const fresh = { ...ecology, first_seen_at: "2026-09-27T09:00:00Z" };
      serve([drilling, fresh]);
      renderRadar(false);
      await screen.findByRole("button", { name: "Раскрыть группу Экология" });
      const groupNames = () =>
        screen.getAllByRole("button", { name: /^Раскрыть группу/ }).map((item) => item.getAttribute("aria-label"));
      expect(groupNames()).toEqual(["Раскрыть группу Бурение", "Раскрыть группу Экология"]);

      fireEvent.change(screen.getByRole("combobox", { name: /^Сортировка/ }), { target: { value: "date_desc" } });
      fireEvent.click(screen.getByRole("button", { name: "Раскрыть группу Экология" }));

      // Порядок задаёт карточкам внутри темы, группы остаются по алфавиту.
      await waitFor(() => expect(lastGroupQuery()).toMatchObject({ sort: "date_desc", theme: "Экология" }));
      expect(screen.getAllByRole("button", { name: /группу/ }).map((item) => item.getAttribute("aria-label")))
        .toEqual(["Раскрыть группу Бурение", "Свернуть группу Экология"]);
    });

    it("над радаром — плитки, как у «Бизнес-сигналов»: числа с сервера, поиск их не меняет", async () => {
      serve([drilling, ecology], { total: 76, new_7d: 18, in_digest: 3, with_feedback: 12, merged: 5 });
      const { container } = render(
        <SignalRadarPage onUnauthorized={() => undefined} showToast={() => undefined} />,
      );
      await screen.findByText("Всего сигналов");

      const tiles = {
        "Всего сигналов": "76",
        "Новые за 7 дней": "18",
        "В дайджесте": "3",
        "С обратной связью": "12",
      };
      for (const [label, value] of Object.entries(tiles)) expect(tileValue(label)).toBe(value);
      // Плитки «Объединено дублей» нет (решение владельца 23.10): число дублей: в раскрытой карточке.
      expect(screen.queryByText("Объединено дублей")).not.toBeInTheDocument();
      // Строки-сводки «N сигналов · N в дайджесте · обратная связь: N» больше нет.
      expect(container.querySelector(".signalRadarHeaderStats")).toBeNull();

      fireEvent.change(screen.getByRole("textbox", { name: /^Поиск/ }), { target: { value: "буровая" } });
      await waitFor(() => expect(lastListQuery().q).toBe("буровая"));
      expect(await screen.findByText("1 из 76 сигналов")).toBeInTheDocument();
      expect(tileValue("Всего сигналов")).toBe("76");
    });

    it("плитки — они же фильтры: нажатая показывает свои карточки, повторное нажатие снимает (23.10)", async () => {
      serve([drilling, ecology], { total: 76, new_7d: 18, in_digest: 3, with_feedback: 12 });
      renderRadar(false);
      const all = await screen.findByRole("button", { name: /Всего сигналов/ });
      expect(all).toHaveAttribute("aria-pressed", "true");
      expect(lastListQuery().tile).toBeUndefined();

      const fresh = screen.getByRole("button", { name: /Новые за 7 дней/ });
      fireEvent.click(fresh);
      await waitFor(() => expect(lastListQuery().tile).toBe("new_7d"));
      expect(fresh).toHaveAttribute("aria-pressed", "true");
      expect(all).toHaveAttribute("aria-pressed", "false");

      fireEvent.click(screen.getByRole("button", { name: /С обратной связью/ }));
      await waitFor(() => expect(lastListQuery().tile).toBe("with_feedback"));

      fireEvent.click(screen.getByRole("button", { name: /С обратной связью/ }));
      await waitFor(() => expect(lastListQuery().tile).toBeUndefined());
      expect(all).toHaveAttribute("aria-pressed", "true");
    });

    it("выбор в дайджест обновляет плитку «В дайджесте»", async () => {
      vi.mocked(updateSignal).mockResolvedValue({ ok: true });
      let inDigest = 0;
      serve([drilling]);
      const counts = vi.mocked(getSignalSummary).getMockImplementation()!;
      vi.mocked(getSignalSummary).mockImplementation(async (query) => ({ ...(await counts(query)), in_digest: inDigest }));
      renderRadar(false);
      await screen.findByText("В дайджесте");
      expect(tileValue("В дайджесте")).toBe("0");

      inDigest = 1;
      fireEvent.click(await screen.findByRole("button", { name: "В дайджест" }));

      await waitFor(() => expect(tileValue("В дайджесте")).toBe("1"));
      expect(updateSignal).toHaveBeenCalledWith(21, { selected_for_digest: true });
    });

    it("в шапке панели — «N из M сигналов» по всему радару", async () => {
      renderRadar(false);
      expect(await screen.findByText("2 из 2 сигналов")).toBeInTheDocument();

      fireEvent.change(await screen.findByRole("combobox", { name: /^Тема/ }), { target: { value: "Экология" } });

      expect(await screen.findByText("1 из 2 сигналов")).toBeInTheDocument();
    });

    it("на виду поиск, тема и сортировка; остальное — за «Фильтры · N», условия — чипами со снятием", async () => {
      serve([drilling, { ...ecology, maturity: "proven" }]);
      renderRadar(false);
      await screen.findByRole("button", { name: "Раскрыть группу Экология" });

      // Вариант A (решение владельца 23.10): строка из трёх полей и кнопки; полей балла и дат нет.
      expect(screen.getByRole("textbox", { name: /^Поиск/ })).toBeInTheDocument();
      expect(screen.getByRole("combobox", { name: /^Тема/ })).toBeInTheDocument();
      expect(screen.getByRole("combobox", { name: /^Сортировка/ })).toBeInTheDocument();
      expect(screen.queryByRole("combobox", { name: /^Решение платформы/ })).not.toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Расширенные фильтры" })).not.toBeInTheDocument();

      fireEvent.change(screen.getByRole("combobox", { name: /^Сортировка/ }), { target: { value: "score_asc" } });
      fireEvent.click(screen.getByRole("button", { name: "Фильтры" }));
      fireEvent.change(screen.getByRole("combobox", { name: /^Решение платформы/ }), { target: { value: "proven" } });
      await waitFor(() => expect(lastListQuery()).toMatchObject({ maturity: "proven", sort: "score_asc" }));
      expect(screen.getByRole("button", { name: "Фильтры · 1" })).toHaveAttribute("aria-expanded", "true");

      // Условие: чипом; крестик снимает его.
      fireEvent.click(screen.getByRole("button", { name: "Снять: Решение платформы: Подтверждено" }));
      await waitFor(() => expect(lastListQuery().maturity).toBeUndefined());
      expect(screen.getByRole("button", { name: "Фильтры" })).toBeInTheDocument();

      // «Сбросить» снимает всё и возвращает порядок.
      fireEvent.change(screen.getByRole("combobox", { name: /^Решение платформы/ }), { target: { value: "proven" } });
      fireEvent.change(screen.getByRole("combobox", { name: /^Тема/ }), { target: { value: "Экология" } });
      await waitFor(() => expect(lastListQuery()).toMatchObject({ maturity: "proven", theme: "Экология" }));
      fireEvent.click(screen.getByRole("button", { name: "Сбросить" }));
      await waitFor(() => expect(lastListQuery().maturity).toBeUndefined());
      const query = lastListQuery();
      // Без фильтров группы свёрнуты и карточек не запрашивают: порядок виден в поле.
      expect([query.theme, query.q]).toEqual([undefined, undefined]);
      expect(screen.getByRole("combobox", { name: /^Сортировка/ })).toHaveValue("score_desc");
    });

    // Задача владельца 03.11: дата поступления та же, что «Поступил» на карточке; поля «от» и «до» в одной ячейке.
    it("дата поступления: «от» и «до» в одной ячейке панели, период уходит на сервер одним фильтром", async () => {
      serve([drilling, { ...ecology, first_seen_at: "2026-10-05T09:00:00Z" }]);
      renderRadar(false);
      fireEvent.click(await screen.findByRole("button", { name: "Фильтры" }));
      const arrival = screen.getByRole("group", { name: "Дата поступления" });
      const from = within(arrival).getByLabelText("от");
      const to = within(arrival).getByLabelText("до");
      expect([from, to].map((input) => input.getAttribute("type"))).toEqual(["date", "date"]);

      fireEvent.change(from, { target: { value: "2026-10-01" } });

      await waitFor(() => expect(lastListQuery()).toMatchObject({ since: "2026-10-01" }));
      expect(lastListQuery().until).toBeUndefined();
      expect(await screen.findByText("1 из 2 сигналов")).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Снять: Дата поступления: от 01.10.2026" })).toBeInTheDocument();

      fireEvent.change(to, { target: { value: "2026-10-15" } });

      await waitFor(() => expect(lastListQuery()).toMatchObject({ since: "2026-10-01", until: "2026-10-15" }));
      // Период как один фильтр: одно число на кнопке и один чип; «от» позже «до» выбрать нельзя.
      expect(screen.getByRole("button", { name: "Фильтры · 1" })).toBeInTheDocument();
      expect([from.getAttribute("max"), to.getAttribute("min")]).toEqual(["2026-10-15", "2026-10-01"]);

      fireEvent.click(screen.getByRole("button", { name: "Снять: Дата поступления: от 01.10.2026 до 15.10.2026" }));

      await waitFor(() => expect(lastListQuery().since).toBeUndefined());
      expect(lastListQuery().until).toBeUndefined();
      expect([from, to].map((input) => (input as HTMLInputElement).value)).toEqual(["", ""]);

      fireEvent.change(to, { target: { value: "2026-09-30" } });
      await waitFor(() => expect(lastListQuery()).toMatchObject({ until: "2026-09-30" }));
      expect(screen.getByRole("button", { name: "Снять: Дата поступления: до 30.09.2026" })).toBeInTheDocument();

      fireEvent.click(screen.getByRole("button", { name: "Сбросить" }));

      await waitFor(() => expect(lastListQuery().until).toBeUndefined());
      expect((to as HTMLInputElement).value).toBe("");
    });

    it("форма ОС — поля как в остальных формах, «Отмена» и «Сохранить» справа; «Отмена» ничего не отправляет", async () => {
      renderRadar(false);
      fireEvent.click(await screen.findByRole("button", { name: "Раскрыть группу Бурение" }));
      fireEvent.click(await screen.findByRole("button", { name: "Раскрыть сигнал" }));
      fireEvent.click(screen.getByRole("button", { name: "Оценить" }));

      for (const label of [
        "Оценка сигнала",
        "ID дубля",
        "Обоснование оценки",
        "Рекомендуемый заголовок",
        "Рекомендуемая формулировка сути",
        "Рекомендации AI-агенту",
      ]) {
        expect(screen.getByText(label).closest(".field")).toBeInTheDocument();
      }
      const buttons = screen.getByRole("button", { name: "Сохранить" }).parentElement!;
      expect(buttons).toHaveClass("signalFeedbackButtons");
      expect([...buttons.querySelectorAll("button")].map((item) => item.textContent)).toEqual(["Отмена", "Сохранить"]);

      fireEvent.change(screen.getByLabelText("Рекомендации AI-агенту"), { target: { value: "искать по-китайски" } });
      fireEvent.click(screen.getByRole("button", { name: "Отмена" }));

      expect(screen.queryByRole("button", { name: "Сохранить" })).not.toBeInTheDocument();
      expect(createSignalFeedback).not.toHaveBeenCalled();
      fireEvent.click(screen.getByRole("button", { name: "Оценить" }));
      expect(screen.getByLabelText("Рекомендации AI-агенту")).toHaveValue("");
    });

    it("после «Сохранить» форма закрывается, а счётчик отзывов растёт", async () => {
      renderRadar(false);
      fireEvent.click(await screen.findByRole("button", { name: "Раскрыть группу Бурение" }));
      fireEvent.click(await screen.findByRole("button", { name: "Раскрыть сигнал" }));
      fireEvent.click(screen.getByRole("button", { name: "Оценить" }));

      fireEvent.change(screen.getByLabelText("Оценка сигнала"), { target: { value: "strong_signal" } });
      fireEvent.click(screen.getByRole("button", { name: "Сохранить" }));

      await waitFor(() => expect(screen.queryByRole("button", { name: "Сохранить" })).not.toBeInTheDocument());
      expect(createSignalFeedback).toHaveBeenCalledWith(expect.objectContaining({ signal_id: 21, verdict: "strong_signal" }));
      expect(screen.getByRole("heading", { name: "Оценки людей 1" })).toBeInTheDocument();
      expect(within(screen.getByRole("list", { name: "Оценки людей" })).getAllByRole("listitem")).toHaveLength(1);
    });

    // Решение владельца 03.11: счётчик считает записи «Оценок людей»; правка заголовка без оценки, причины и
    // комментария блоком не становится, и счётчик за ней не растёт.
    it("правка заголовка без оценки не меняет счётчик и не добавляет пустую оценку", async () => {
      renderRadar(false);
      fireEvent.click(await screen.findByRole("button", { name: "Раскрыть группу Бурение" }));
      fireEvent.click(await screen.findByRole("button", { name: "Раскрыть сигнал" }));
      fireEvent.click(screen.getByRole("button", { name: "Оценить" }));

      fireEvent.change(screen.getByLabelText("Рекомендуемый заголовок"), { target: { value: "Буровой робот" } });
      fireEvent.click(screen.getByRole("button", { name: "Сохранить" }));

      await waitFor(() => expect(screen.queryByRole("button", { name: "Сохранить" })).not.toBeInTheDocument());
      expect(createSignalFeedback).toHaveBeenCalledWith(expect.objectContaining({ corrected_title: "Буровой робот" }));
      expect(screen.queryByRole("heading", { name: /^Оценки людей/ })).not.toBeInTheDocument();
      expect(screen.queryByRole("list", { name: "Оценки людей" })).not.toBeInTheDocument();
    });

    it("карточка — свёрнутая строка, как у «Бизнес-сигналов», и раскрывается", async () => {
      const { container } = render(
        <SignalRadarPage onUnauthorized={() => undefined} showToast={() => undefined} />,
      );
      fireEvent.click(await screen.findByRole("button", { name: "Раскрыть группу Бурение" }));

      // Заголовок: ссылка на первую ссылку-доказательство, под ним: мета карточки.
      const title = await screen.findByRole("link", { name: "Роботизированная буровая установка" });
      expect(title).toHaveAttribute("href", "https://worldoil.com/a");
      expect(title).toHaveAttribute("target", "_blank");
      // Под заголовком кто, где и когда: темы нет (строка в группе своей темы), поступление есть; решение платформы
      // и число публикаций в «Подробнее».
      const line = container.querySelector(".signalCardLine") as HTMLElement;
      expect(line).not.toHaveTextContent("Бурение");
      expect(line).toHaveTextContent("Поступил: 25.09.2026");
      expect(line).not.toHaveTextContent(/Решение платформы|ссылк/);
      expect(screen.getByText("№21")).toBeInTheDocument();
      // Тело свёрнуто: суть и публикации только по раскрытию.
      expect(screen.queryByText("Спутник мониторинга метана перестал выходить на связь.")).not.toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Оценить" })).not.toBeInTheDocument();

      fireEvent.click(await screen.findByRole("button", { name: "Раскрыть сигнал" }));

      expect(screen.getByText("Спутник мониторинга метана перестал выходить на связь.")).toBeInTheDocument();
      // Поля прежнего судьи не показываются.
      expect(screen.queryByText("Почему сейчас")).not.toBeInTheDocument();
      expect(screen.queryByText("Переносимость")).not.toBeInTheDocument();
      expect(screen.getByText("Robotic rig")).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Оценить" })).toBeInTheDocument();
      // Флаги свёрнуты под «Подробнее».
      expect(container.querySelector(".signalAttributes")).toBeNull();
      openMore(container);
      expect(attribute(container, "Решение платформы")).toBe("Наблюдать (по баллу и числу публикаций, не оценка людей)");
      expect(attribute(container, "Публикаций")).toBe("2");
      expect(attribute(container, "Поступил")).toBe("25.09.2026");

      fireEvent.click(screen.getByRole("button", { name: "Свернуть сигнал" }));
      expect(screen.queryByText("Спутник мониторинга метана перестал выходить на связь.")).not.toBeInTheDocument();
      // Надзаголовка «Signal Discovery» больше нет: экран по-русски.
      expect(screen.queryByText("Signal Discovery")).not.toBeInTheDocument();
      expect(container.querySelector(".signalRadarCard")).toBeNull();
    });

    it.each([
      [85, "Высокая", "Сильный", "ok"],
      [70, "Выше средней", "Полезный", "ok"],
      [50, "Средняя", "Наблюдать", "warn"],
      [20, "Низкая", "Слабый", "bad"],
    ])("балл %s со старой подписью «%s» — ступенью словаря «%s», цветной", async (score, label, step, tone) => {
      serve([{ ...drilling, score, score_label: label }]);
      renderRadar(false);

      const badge = await screen.findByTitle("Балл судьи радара");
      expect(badge).toHaveTextContent(String(score));
      expect(badge).toHaveTextContent(step);
      expect(badge).not.toHaveTextContent(label);
      expect(badge).toHaveClass("scoreBadge", tone);
    });

    it("ссылки-доказательства — «издатель · дата публикации», под ними заголовок", async () => {
      const link = (id: number, fields: Record<string, unknown>) =>
        ({ id, signal_id: 21, article_id: null, evidence_type: "article", extracted_fact: null, summary_ru: null,
           strength: 0, raw_payload_json: {}, created_at: null, updated_at: null, title_ru: null, ...fields }) as never;
      serve([{
        ...drilling,
        evidence: [
          // 24.09 08:00 UTC, 11:00 по Москве: дата та же, что и у издателя.
          link(1, { source_url: "https://worldoil.com/a", title: "Robotic rig", title_ru: "Роботизированная буровая",
                    publisher: "worldoil.com", published_at: "2026-09-24T08:00:00Z" }),
          link(2, { source_url: "https://example.com/b", title: "Rig report", publisher: null, published_at: null }),
        ],
      }]);
      renderRadar(false);
      fireEvent.click(await screen.findByRole("button", { name: "Раскрыть сигнал" }));

      const first = screen.getByText("worldoil.com · 24.09.2026").closest("a")!;
      expect(first).toHaveAttribute("href", "https://worldoil.com/a");
      expect(first).toHaveTextContent("Роботизированная буровая");
      // Без издателя: по-русски, без даты: без пустого «·»; тип материала («article») не показываем.
      expect(screen.getByText("источник").closest("a")).toHaveTextContent("Rig report");
      expect(screen.queryByText("source")).not.toBeInTheDocument();
      expect(screen.queryByText("article")).not.toBeInTheDocument();
    });

    it("вместо строки издателей — число ссылок и дата поступления, в раскрытой карточке", async () => {
      const { container } = render(
        <SignalRadarPage onUnauthorized={() => undefined} showToast={() => undefined} />,
      );
      fireEvent.click(await screen.findByRole("button", { name: "Раскрыть группу Бурение" }));
      expect(container.querySelector(".signalPublisherChip")).toBeNull();

      fireEvent.click(await screen.findByRole("button", { name: "Раскрыть сигнал" }));
      openMore(container);

      expect(attribute(container, "Поступил")).toBe("25.09.2026");
      expect(attribute(container, "Публикаций")).toBe("2");
    });
  });

  // Решение владельца 29.09: у карточки закрытого месяца (месяц: по дате поступления на радар)
  // отметку «в дайджест» не ставят и не снимают, как статус статьи в архиве ленты. Закрыт ли
  // месяц карточки, говорит сервер (digest_locked): своей формулы у экрана нет.
  describe("карточка закрытого месяца", () => {
    const august: Signal = {
      ...baseSignal, id: 41, signal_key: "k41", theme: "Бурение", title_ru: "Августовская карточка",
      first_seen_at: "2026-08-20T09:00:00Z", digest_month: "2026-08", digest_locked: true,
    };
    const augustChosen: Signal = {
      ...august, id: 42, signal_key: "k42", title_ru: "Августовская, уже в выпуске",
      selected_for_digest: true, user_status: "digest",
    };
    const september: Signal = {
      ...august, id: 43, signal_key: "k43", title_ru: "Сентябрьская карточка",
      first_seen_at: "2026-09-20T09:00:00Z", digest_month: "2026-09", digest_locked: false,
    };

    function digestButton(title: string, name: string) {
      return within(screen.getByText(title).closest("article") as HTMLElement).getByRole("button", { name });
    }

    it("в закрытом месяце вместо кнопки текст: «В выпуске …» или «… в архиве»; у открытого месяца кнопка", async () => {
      serve([august, augustChosen, september]);
      renderRadar(false);
      await screen.findByText("Августовская карточка");

      const article = (title: string) => screen.getByText(title).closest("article") as HTMLElement;
      expect(within(article("Августовская карточка")).getByText("Август 2026 в архиве: только просмотр")).toBeInTheDocument();
      expect(within(article("Августовская, уже в выпуске")).getByText("В выпуске августа 2026")).toBeInTheDocument();
      for (const title of ["Августовская карточка", "Августовская, уже в выпуске"]) {
        expect(within(article(title)).queryByRole("button", { name: /дайджест/ })).not.toBeInTheDocument();
      }

      const open = digestButton("Сентябрьская карточка", "В дайджест");
      expect(open).toBeEnabled();
      fireEvent.click(open);
      await waitFor(() => expect(updateSignal).toHaveBeenCalledWith(43, { selected_for_digest: true }));
    });

    it("месяц закрылся, пока экран был открыт: отказ сервера — текстом, кнопка гаснет", async () => {
      const detail =
        "Карточка радара относится к архиву за сентябрь 2026 (по дате поступления на радар). Архив открыт " +
        "только для просмотра: отметку «в дайджест» у карточек прошлых месяцев ставить и снимать нельзя.";
      serve([september]);
      const showToast = vi.fn();
      render(<SignalRadarPage onUnauthorized={() => undefined} showToast={showToast} />);
      const button = await screen.findByRole("button", { name: "В дайджест" });
      // 5-е число застало вкладку открытой: на экране кнопка ещё активна, а сервер месяц уже закрыл
      // и отказывает настоящим ответом FastAPI, JSON {"detail": "…"} с кодом 409.
      serve([{ ...september, digest_locked: true }]);
      const actual = await vi.importActual<typeof import("../../api/signals")>("../../api/signals");
      vi.mocked(updateSignal).mockImplementation(actual.updateSignal);
      vi.stubGlobal(
        "fetch",
        vi.fn(async () =>
          new Response(JSON.stringify({ detail }), { status: 409, headers: { "Content-Type": "application/json" } }),
        ),
      );
      try {
        fireEvent.click(button);

        await waitFor(() => expect(showToast).toHaveBeenCalledWith(detail, "error"));
        expect(showToast).not.toHaveBeenCalledWith(expect.stringContaining('"detail"'), expect.anything());
        // Выборка перечитана: у карточки теперь признак сервера, вместо кнопки текст.
        expect(await screen.findByText("Сентябрь 2026 в архиве: только просмотр")).toBeInTheDocument();
        expect(screen.queryByRole("button", { name: "В дайджест" })).not.toBeInTheDocument();
      } finally {
        vi.unstubAllGlobals();
      }
    });
  });
});

describe("качество радара на экране (эксперт заказчика, 29.09)", () => {
  const scored: Signal = {
    ...baseSignal,
    id: 501,
    signal_key: "k501",
    title_ru: "Энергоавтономный сенсор Chevron для мониторинга парафина",
    event_date: "2026-09-10",
    score: 68.5,
    score_profile: "tech_radar",
    score_items_json: [
      { criterion_id: 101, final_score: 80 },
      { criterion_id: 105, final_score: 90.4 },
    ],
    criteria_snapshot: [
      { id: 101, name: "Ценность для нефтесервиса", weight: 30 },
      { id: 105, name: "Свежесть", weight: 10 },
    ],
  };
  const legacy: Signal = { ...baseSignal, id: 502, signal_key: "k502", title_ru: "Карточка до правки", event_date: null };
  const hiddenCard: Signal = {
    ...baseSignal,
    id: 601,
    signal_key: "k601",
    title_ru: "SLB получила контракты Aramco",
    signal_category: "business",
    hidden_reason: "бизнес-сигнал, не технология",
  };

  // Разделы отклонённого «кто убрал → причина» (#130): как их отдаёт сервер, с короткой причиной у публикаций.
  const rejectedCard: Signal = {
    ...baseSignal,
    id: 602,
    signal_key: "feed:602",
    title_ru: "Котировки нефти",
    origin: "feed",
    maturity: "reject",
    otbor_decision: "reject",
    reject_reason: "oil_gas_no_link",
    section_reason: "Котировки нефти без связи с нефтесервисом",
  };

  function serveWithHidden(visible: Signal[], hidden: Signal[], rejected: Signal[] = []) {
    // Плашка «Отклонённые» (#130): все разделы одним списком, причина, «кто убрал → причина: коротко».
    const bySection: Record<string, Signal[]> = {
      all: [
        ...rejected.map((card) => ({
          ...card, section_reason: `«Отбор» → Нефтегаз без связи с нефтесервисом: ${card.section_reason}`,
        })),
        ...hidden.map((card) => ({
          ...card, section_reason: `До «Отбора» → Скрыто прежними правилами радара: ${card.hidden_reason}`,
        })),
      ],
    };
    const total = hidden.length + rejected.length;
    const shown = (query: SignalQuery) => (query.section ? bySection[query.section] ?? [] : visible);
    vi.mocked(listSignals).mockImplementation(async (query: SignalQuery = {}) =>
      shown(query).filter((card) => inGroup(card, query.theme)).map((card) => ({ ...card })));
    vi.mocked(getSignalSummary).mockImplementation(async (query: SignalQuery = {}) => ({
      total: visible.length,
      new_7d: 0,
      in_digest: 0,
      with_feedback: 0,
      merged: 0,
      rejected: total,
      matching: shown(query).length,
      themes: summaryThemes(shown(query)),
    }));
  }

  beforeEach(() => {
    vi.mocked(listSignals).mockReset();
    vi.mocked(getSignalSummary).mockReset();
    vi.mocked(getSignalSearchHealth).mockReset();
    vi.mocked(getSignalSearchHealth).mockResolvedValue({ search_health: null } as never);
    serveWithHidden([scored, legacy], [hiddenCard]);
  });

  it("строка карточки показывает дату самого события, если судья её поставил", async () => {
    renderRadar(false);
    const card = (await screen.findByText(scored.title_ru as string)).closest("article") as HTMLElement;
    expect(within(card).getByText("Дата события:").parentElement).toHaveTextContent("Дата события: 10.09.2026");
    const old = screen.getByText("Карточка до правки").closest("article") as HTMLElement;
    expect(within(old).queryByText(/Дата события/)).not.toBeInTheDocument();
  });

  it("раскрытая карточка показывает разбивку балла по критериям с весами из снимка", async () => {
    renderRadar(false);
    const card = (await screen.findByText(scored.title_ru as string)).closest("article") as HTMLElement;
    expect(within(card).getByTitle("Балл по профилю «Технологический радар»")).toHaveTextContent("69");
    fireEvent.click(within(card).getByRole("button", { name: "Раскрыть сигнал" }));
    openMore(card);
    const breakdown = within(card).getByText("Балл по критериям").closest(".signalScoreBreakdown") as HTMLElement;
    const rows = within(breakdown).getAllByRole("listitem").map((row) => row.textContent);
    expect(rows).toEqual(["Ценность для нефтесервиса · вес 3080", "Свежесть · вес 1090"]);
  });

  it("у карточки без профиля разбивки нет, балл — судьи", async () => {
    renderRadar(false);
    const card = (await screen.findByText("Карточка до правки")).closest("article") as HTMLElement;
    expect(within(card).getByTitle("Балл судьи радара")).toBeInTheDocument();
    fireEvent.click(within(card).getByRole("button", { name: "Раскрыть сигнал" }));
    expect(within(card).queryByText("Балл по критериям")).not.toBeInTheDocument();
  });

  it("плашка «Отклонённые» у админа: все причины одним списком, причина — в карточке; возврат к радару (#130)", async () => {
    serveWithHidden([scored, legacy], [hiddenCard], [rejectedCard]);
    renderRadar(true);
    await screen.findByText(scored.title_ru as string);
    expect(tileValue("Отклонённые")).toBe("2");

    fireEvent.click(screen.getByRole("button", { name: "Отклонённые: 2" }));

    expect(await screen.findByText("Котировки нефти")).toBeInTheDocument();
    expect(lastListQuery().section).toBe("all");
    expect(screen.getByRole("heading", { name: "Отклонённые" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Отклонённые: 2" })).toHaveAttribute("aria-pressed", "true");
    // Кнопок разделов нет: причина: в самой карточке (решение владельца 23.10), с 24.10: флагом раскрытой
    // карточки, а не строкой под заголовком.
    expect(screen.queryByRole("group", { name: "Разделы отклонённого" })).not.toBeInTheDocument();
    expect(screen.queryByText(/^Причина:/)).not.toBeInTheDocument();
    // Отклонённое «Отбором»: с «Решением платформы» «Отклонено» и без «В дайджест» (вернуть его: #132).
    const rejected = screen.getByText("Котировки нефти").closest("article") as HTMLElement;
    expect(within(rejected).queryByRole("button", { name: "В дайджест" })).not.toBeInTheDocument();
    fireEvent.click(within(rejected).getByRole("button", { name: "Раскрыть сигнал" }));
    openMore(rejected);
    expect(attribute(rejected, "Решение платформы")).toBe("Отклонено (по баллу и числу публикаций, не оценка людей)");
    expect(attribute(rejected, "Причина")).toBe("«Отбор» → Нефтегаз без связи с нефтесервисом: Котировки нефти без связи с нефтесервисом");
    // Скрытая прежними правилами, с «В дайджест», как раньше: выбранная, она выходит на радар.
    const hiddenRow = screen.getByText("SLB получила контракты Aramco").closest("article") as HTMLElement;
    expect(within(hiddenRow).getByRole("button", { name: "В дайджест" })).toBeInTheDocument();
    fireEvent.click(within(hiddenRow).getByRole("button", { name: "Раскрыть сигнал" }));
    openMore(hiddenRow);
    expect(attribute(hiddenRow, "Причина")).toBe("До «Отбора» → Скрыто прежними правилами радара: бизнес-сигнал, не технология");

    fireEvent.click(screen.getByRole("button", { name: "К радару" }));

    expect(await screen.findByText(scored.title_ru as string)).toBeInTheDocument();
    expect(lastListQuery().section).toBeUndefined();
  });

  it("статья сбора на радаре — без пустых полей судьи «Почему сейчас» и «Переносимость» (#130)", async () => {
    serveWithHidden([{
      ...scored, origin: "feed", why_now: null, transferability: null, otbor_decision: "accept",
    }], []);
    renderRadar(false);
    const card = (await screen.findByText(scored.title_ru as string)).closest("article") as HTMLElement;

    fireEvent.click(within(card).getByRole("button", { name: "Раскрыть сигнал" }));

    expect(within(card).queryByText("Почему сейчас")).not.toBeInTheDocument();
    expect(within(card).queryByText("Переносимость")).not.toBeInTheDocument();
  });

  it("находка радара на пути «Отбора» и до него — без полей прежнего судьи нет (#134)", async () => {
    serveWithHidden([
      { ...scored, origin: "radar", why_now: null, transferability: null, otbor_decision: "accept" },
      { ...scored, id: scored.id + 1, title_ru: "Находка до «Отбора»", origin: "radar", why_now: null,
        transferability: null, otbor_decision: null },
    ], []);
    renderRadar(false);
    const card = (await screen.findByText(scored.title_ru as string)).closest("article") as HTMLElement;
    const before = screen.getByText("Находка до «Отбора»").closest("article") as HTMLElement;

    fireEvent.click(within(card).getByRole("button", { name: "Раскрыть сигнал" }));
    fireEvent.click(within(before).getByRole("button", { name: "Раскрыть сигнал" }));

    // Поля прежнего судьи («Почему сейчас», «Переносимость») не показываются ни на пути «Отбора», ни до него.
    for (const root of [card, before]) {
      expect(within(root).queryByText("Почему сейчас")).not.toBeInTheDocument();
      expect(within(root).queryByText("Переносимость")).not.toBeInTheDocument();
      expect(within(root).queryByText("Нет объяснения")).not.toBeInTheDocument();
    }
  });

  it("пометка «спорное» видна на карточке (#130)", async () => {
    serveWithHidden([{
      ...scored,
      otbor_decision: "accept",
      otbor_disputed: "шаги ответа не сошлись и после повтора: прямая связь у другой отрасли",
    }], []);
    renderRadar(false);

    // Под заголовком: коротко (24.10): «спорный сигнал» и почему, без служебного зачина «Отбора».
    expect(await screen.findByText("Спорный сигнал: прямая связь у другой отрасли")).toBeInTheDocument();
  });

  it("блоки ОС — списком на раскрытой карточке; сохранённый блок добавляется к ним (#130)", async () => {
    serveWithHidden([{
      ...scored,
      feedback_blocks: [{
        id: 1, author: "expert@example.test", verdict: "strong_signal", reason: "внедрение у оператора",
        comment: null, created_at: "2026-10-20T09:00:00Z",
      }],
    }], []);
    vi.mocked(createSignalFeedback).mockResolvedValue({
      ok: true, event_id: 2, applied: false,
      block: { id: 2, author: "colleague@example.test", verdict: null, reason: null, comment: "Уже было в сентябре",
               created_at: "2026-10-23T09:00:00Z" },
    });
    renderRadar(false);
    const card = (await screen.findByText(scored.title_ru as string)).closest("article") as HTMLElement;
    fireEvent.click(within(card).getByRole("button", { name: "Раскрыть сигнал" }));

    const blocks = within(card).getByRole("list", { name: "Оценки людей" });
    expect(within(blocks).getByText("expert@example.test · 20.10.2026")).toBeInTheDocument();
    expect(within(blocks).getByText("Сильный сигнал")).toBeInTheDocument();
    expect(within(blocks).getByText("Причина: внедрение у оператора")).toBeInTheDocument();

    fireEvent.click(within(card).getByRole("button", { name: "Оценить" }));
    fireEvent.change(within(card).getByLabelText("Рекомендации AI-агенту"), { target: { value: "Уже было в сентябре" } });
    fireEvent.click(within(card).getByRole("button", { name: "Сохранить" }));

    await waitFor(() => expect(within(blocks).getAllByRole("listitem")).toHaveLength(2));
    expect(within(blocks).getByText("Уже было в сентябре")).toBeInTheDocument();
  });

  it("обычный пользователь плашки «Отклонённые» не видит (решение 05.10)", async () => {
    renderRadar(false);
    await screen.findByText(scored.title_ru as string);
    expect(screen.queryByText("Отклонённые")).not.toBeInTheDocument();
    expect([lastListQuery().hidden, lastListQuery().section]).toEqual([undefined, undefined]);
  });

  // Статья сбора (#130) и материал коллеги (#131) на радаре: та же полная форма, что у находки поиска (#188).
  it.each(["feed", "material"])("у сигнала происхождения %s на радаре та же полная форма с правками и «Дублем»",
    async (origin) => {
    serveWithHidden([{ ...scored, origin, signal_category: "technology", otbor_decision: "accept" }], []);
    const toasts: string[] = [];
    vi.mocked(createSignalFeedback).mockResolvedValue({ ok: true, event_id: 3, applied: true });
    render(<SignalRadarPage onUnauthorized={() => undefined} showToast={(text) => toasts.push(text)} isAdmin />);
    const card = (await screen.findByText(scored.title_ru as string)).closest("article") as HTMLElement;
    fireEvent.click(within(card).getByRole("button", { name: "Раскрыть сигнал" }));
    fireEvent.click(within(card).getByRole("button", { name: "Оценить" }));

    expect(within(card).getByLabelText("ID дубля")).toBeInTheDocument();
    expect(within(card).getByLabelText("Рекомендуемый заголовок")).toBeInTheDocument();
    fireEvent.change(within(card).getByLabelText("Рекомендации AI-агенту"), { target: { value: "Уже было" } });
    fireEvent.click(within(card).getByRole("button", { name: "Сохранить" }));

    await waitFor(() => expect(toasts).toContain("Отметка сохранена"));
  });

  // Варианты формы возврата берутся из справочника «Отбора» с сервера: экран своих кодов и подписей не держит.
  const RETURN_CHOICES = {
    industry: [{ code: "oil_gas", label: "Нефтегаз" }, { code: "other_industry", label: "Другая отрасль" }],
    oilfield_relevance: [{ code: "direct", label: "Прямая" }, { code: "transferable", label: "Переносимая" }],
    category: [{ code: "business", label: "Бизнес" }, { code: "technology", label: "Технология" }],
  };

  it("админ возвращает отклонённое полями «Отбора»; переносимую — только с применением (#132)", async () => {
    serveWithHidden([scored], [], [rejectedCard]);
    vi.mocked(getSignalDictionaries).mockResolvedValueOnce({
      event_type: [], region: [], technology_class: [], technology_maturity: [], companies: [], country: [],
      collected_via: [], otbor_return: RETURN_CHOICES,
    });
    vi.mocked(returnSignal).mockResolvedValue({ ok: true });
    const toasts: string[] = [];
    render(<SignalRadarPage onUnauthorized={() => undefined} showToast={(text) => toasts.push(text)} isAdmin />);
    const visible = (await screen.findByText(scored.title_ru as string)).closest("article") as HTMLElement;
    // Вернуть можно только отклонённое: у карточки на радаре кнопки нет.
    expect(within(visible).queryByRole("button", { name: "Вернуть" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Отклонённые: 1" }));
    const card = (await screen.findByText("Котировки нефти")).closest("article") as HTMLElement;

    fireEvent.click(within(card).getByRole("button", { name: "Вернуть" }));
    const form = within(card).getByRole("form", { name: "Вернуть публикацию" });
    expect(within(form).getByRole("option", { name: "Другая отрасль" })).toBeInTheDocument();
    fireEvent.change(within(form).getByLabelText("Отрасль"), { target: { value: "other_industry" } });
    fireEvent.change(within(form).getByLabelText("Связь с нефтесервисом"), { target: { value: "transferable" } });
    expect(within(form).getByRole("button", { name: "Вернуть" })).toBeDisabled();
    fireEvent.change(within(form).getByLabelText("Применение в нефтесервисе"),
      { target: { value: "Экзоскелеты для работ на буровой" } });
    fireEvent.change(within(form).getByLabelText("Категория"), { target: { value: "technology" } });
    fireEvent.click(within(form).getByRole("button", { name: "Вернуть" }));

    await waitFor(() => expect(returnSignal).toHaveBeenCalledWith(602, {
      industry: "other_industry", oilfield_relevance: "transferable",
      oilfield_application: "Экзоскелеты для работ на буровой", signal_category: "technology",
    }));
    await waitFor(() => expect(toasts).toContain(
      "Публикация возвращена: она пройдёт суть, карточку и баллы с пометкой «спорное»"));
  });

  it("«Вернуть» есть в любом разделе «Отклонённых»: и у спрятанного машиной до «Отбора» (#189, решение 13.11)", async () => {
    const dropped: Signal = { ...rejectedCard, id: 603, signal_key: "url:example.com/x", origin: "radar",
      title_ru: "Найдено поиском без текста", otbor_decision: null, reject_reason: null,
      hidden_reason: "отсеяно (поиск): текст страницы не получен" };
    serveWithHidden([scored], [dropped]);
    vi.mocked(getSignalDictionaries).mockResolvedValueOnce({
      event_type: [], region: [], technology_class: [], technology_maturity: [], companies: [], country: [],
      collected_via: [], otbor_return: RETURN_CHOICES,
    });
    vi.mocked(returnSignal).mockResolvedValue({ ok: true });
    render(<SignalRadarPage onUnauthorized={() => undefined} showToast={() => undefined} isAdmin />);
    await screen.findByText(scored.title_ru as string);
    fireEvent.click(screen.getByRole("button", { name: "Отклонённые: 1" }));
    const card = (await screen.findByText("Найдено поиском без текста")).closest("article") as HTMLElement;

    fireEvent.click(within(card).getByRole("button", { name: "Вернуть" }));
    const form = within(card).getByRole("form", { name: "Вернуть публикацию" });
    fireEvent.change(within(form).getByLabelText("Категория"), { target: { value: "technology" } });
    fireEvent.click(within(form).getByRole("button", { name: "Вернуть" }));

    await waitFor(() => expect(returnSignal).toHaveBeenCalledWith(603, expect.objectContaining({
      signal_category: "technology" })));
  });

  it("без справочника «Отбора» кнопки «Вернуть» нет: вариантов формы взять неоткуда (#132)", async () => {
    serveWithHidden([scored], [], [rejectedCard]);
    renderRadar(true);
    await screen.findByText(scored.title_ru as string);
    fireEvent.click(screen.getByRole("button", { name: "Отклонённые: 1" }));
    const card = (await screen.findByText("Котировки нефти")).closest("article") as HTMLElement;

    expect(within(card).queryByRole("button", { name: "Вернуть" })).not.toBeInTheDocument();
  });

  it("после «Отбора» без баллов — «без баллов», а не «0» и «Низкая» (#132)", async () => {
    serveWithHidden([{ ...scored, title_ru: "Другое без баллов", score: 0, score_band: null, score_label: null,
      unscored: true }], []);
    renderRadar(false);

    const card = (await screen.findByText("Другое без баллов")).closest("article") as HTMLElement;
    expect(within(card).getByText("без баллов")).toBeInTheDocument();
    expect(within(card).queryByText("0")).not.toBeInTheDocument();
    expect(within(card).queryByText("Низкая")).not.toBeInTheDocument();
  });

  it("после «не тот блок» баллы «пересчитываются»; ступень — подписью балла (#132)", async () => {
    serveWithHidden([
      { ...scored, title_ru: "Перешла из бизнес-ленты", score: 70, score_band: "useful", score_label: "Полезный",
        scores_pending: true },
      { ...scored, id: 503, signal_key: "k503", title_ru: "Сильный сигнал", score: 86, score_band: "strong",
        score_label: "Сильный" },
    ], []);
    renderRadar(false);

    const moved = (await screen.findByText("Перешла из бизнес-ленты")).closest("article") as HTMLElement;
    expect(within(moved).getByText("пересчитываются")).toBeInTheDocument();
    expect(within(moved).queryByText("70")).not.toBeInTheDocument();
    expect(within(moved).queryByText("Полезный")).not.toBeInTheDocument();
    const strong = screen.getByText("Сильный сигнал").closest("article") as HTMLElement;
    expect(within(strong).getByText("Сильный").closest(".scoreBadge")).toHaveClass("ok");
  });

  it("дата события до месяца — без первого числа; «Свежесть» без даты в итог не входит (#132)", async () => {
    serveWithHidden([{
      ...scored, event_date: "2026-09-01", event_date_precision: "month", event_date_source: "из текста",
      card_set_by: { event_date: "agent" },
      score_items_json: [
        { criterion_id: 101, final_score: 80 },
        { criterion_id: 105, final_score: null, excluded: "нет даты события в тексте" },
      ],
    }], []);
    renderRadar(false);
    const card = (await screen.findByText(scored.title_ru as string)).closest("article") as HTMLElement;

    expect(within(card).getByText("Дата события:").parentElement).toHaveTextContent("Дата события: 09.2026");
    expect(within(card).getByText("Дата события:").parentElement).not.toHaveTextContent("01.09.2026");
    fireEvent.click(within(card).getByRole("button", { name: "Раскрыть сигнал" }));
    openMore(card);
    const breakdown = within(card).getByText("Балл по критериям").closest(".signalScoreBreakdown") as HTMLElement;
    expect(within(breakdown).getByTitle("нет даты события в тексте")).toHaveTextContent("не входит");
  });

  it("возвращённая человеком публикация — с пометкой «спорное: „Отбор“ не взял бы» и причиной (#132)", async () => {
    serveWithHidden([{
      ...scored, otbor_decision: "accept", otbor_disputed: "«Отбор» не взял бы: Нефтегаз без связи с нефтесервисом",
      card_set_by: { otbor_decision: "human", signal_category: "human" },
    }], []);
    renderRadar(false);

    expect(await screen.findByText("Спорный сигнал: «Отбор» не взял бы: Нефтегаз без связи с нефтесервисом"))
      .toBeInTheDocument();
  });

  it("у «другого» нет «Решения платформы» (#132)", async () => {
    serveWithHidden([{ ...scored, maturity: null, signal_category: "other", otbor_decision: "accept" }], []);
    renderRadar(false);
    const card = (await screen.findByText(scored.title_ru as string)).closest("article") as HTMLElement;

    expect(within(card).queryByText(/Решение платформы/)).not.toBeInTheDocument();
  });

  it("«не тот блок» у сигнала после «Отбора» переносит карточку в другую витрину (#132)", async () => {
    serveWithHidden([{ ...scored, origin: "feed", otbor_decision: "accept" }], []);
    vi.mocked(createSignalFeedback).mockResolvedValue({
      ok: true, event_id: 4, applied: true, recategorized: "business" });
    const toasts: string[] = [];
    render(<SignalRadarPage onUnauthorized={() => undefined} showToast={(text) => toasts.push(text)} />);
    const card = (await screen.findByText(scored.title_ru as string)).closest("article") as HTMLElement;
    fireEvent.click(within(card).getByRole("button", { name: "Раскрыть сигнал" }));
    fireEvent.click(within(card).getByRole("button", { name: "Оценить" }));

    fireEvent.change(within(card).getByLabelText("Оценка сигнала"), { target: { value: "wrong_block" } });
    fireEvent.click(within(card).getByRole("button", { name: "Сохранить" }));

    await waitFor(() => expect(toasts).toContain("Отметка сохранена: карточка перешла в бизнес-ленту, баллы пересчитываются"));
  });
});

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
