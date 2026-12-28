import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  createSignalFeedback,
  getSignalDictionaries,
  getSignalSearchHealth,
  getSignalSummary,
  listSignals,
  returnSignal,
  type SignalQuery,
} from "../../api/signals";
import type { Signal } from "../../api/types";
import { SignalRadarPage } from "./SignalRadarPage";
import {
  baseSignal, tileValue, openMore, attribute, lastListQuery, renderRadar,
} from "./radarTestSupport";
import { inGroup, summaryThemes } from "./showcaseTestServer";

// Экран технологического радара: качество отбора, «Отклонённые», баллы и пометки на карточке.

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

  describe("ссылка на карточку, которой в ленте уже нет", () => {
    beforeEach(() => window.history.replaceState(null, "", "/?screen=signal-radar&q=%23601&hidden=1"));
    afterEach(() => window.history.replaceState(null, "", "/"));

    it("у админа открывает сразу «Отклонённые»", async () => {
      renderRadar(true);

      expect(await screen.findByText("SLB получила контракты Aramco")).toBeInTheDocument();
      expect(lastListQuery().section).toBe("all");
    });

    it("у участника остаётся на ленте: «Отклонённых» у него нет", async () => {
      renderRadar(false);

      expect(await screen.findByText(scored.title_ru as string)).toBeInTheDocument();
      expect(lastListQuery().section).toBeUndefined();
    });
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

  it("находка радара на пути «Отбора» и до него без полей прежнего судьи (#134)", async () => {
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
