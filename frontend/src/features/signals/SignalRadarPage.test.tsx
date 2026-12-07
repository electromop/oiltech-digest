import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  getSignalSearchHealth,
  getSignalSummary,
  updateSignal,
} from "../../api/signals";
import type { Signal } from "../../api/types";
import { SignalRadarPage } from "./SignalRadarPage";
import {
  baseSignal, FIRST_ERROR, failedEverywhere, serve, lastListQuery, renderRadar, resetRadarApi,
} from "./radarTestSupport";

// Экран технологического радара: служебные плашки, ссылка с поиском, карточка закрытого месяца.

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

describe("SignalRadarPage", () => {
  beforeEach(resetRadarApi);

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
