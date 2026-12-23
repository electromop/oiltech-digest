import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  createSignalFeedback,
  getSignalSummary,
  listSignals,
} from "../../api/signals";
import type { Signal } from "../../api/types";
import {
  serve, deferred, lastGroupQuery, lastListQuery, renderRadar, drilling, ecology, resetRadarApi, RADAR_PAGE_SIZE,
} from "./radarTestSupport";

// Экран технологического радара: группы тем из сводки, поиск и смена выборки на сервере.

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

describe("экран для коллег заказчика: группы, поиск и выборка", () => {
  beforeEach(() => {
    resetRadarApi();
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

  it("ранние карточки со свободной темой в группе «Без темы» последней, их темы не в фильтре тем", async () => {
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
    const undo = await screen.findByRole("button", { name: "Убрать из дайджеста" });
    // Действие обратимое: кнопка обычная контурная, а не красная, как у удаления.
    expect(undo).toHaveClass("ghostButton");
    expect(undo).not.toHaveClass("dangerButton");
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

  it("«Сначала новые»: сортировка с сервера внутри темы, группы тем по алфавиту", async () => {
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

});
