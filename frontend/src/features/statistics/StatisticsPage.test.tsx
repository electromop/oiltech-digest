import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import { getPeriodStats } from "../../api/stats";
import { getDrillSignals, getStatsAnalysis } from "../../api/statsAnalysis";
import { analysisFixture, drillFixture } from "./analysis/fixture.test-data";
import { statsFixture } from "./fixture.test-data";
import { addDays, moscowToday } from "./period";
import { StatisticsPage } from "./StatisticsPage";

vi.mock("../../api/stats", () => ({
  getPeriodStats: vi.fn(),
  periodExportUrl: (since: string, until: string) => `/api/stats/period/export?since=${since}&until=${until}`,
}));
vi.mock("../../api/statsAnalysis", () => ({ getStatsAnalysis: vi.fn(), getDrillSignals: vi.fn() }));
// Графики ECharts в jsdom не рисуются: в тестах экрана вместо них подпись, нажатия проверяются через «Открыть список».
vi.mock("./analysis/EChart", () => ({ EChart: ({ label }: { label: string }) => <div role="img" aria-label={label} /> }));
vi.mock("./analysis/pdfExport", () => ({ exportStatisticsPdf: vi.fn().mockResolvedValue(undefined) }));

const NO_FILTERS = { showcase: null, country: null, theme: null };

function renderPage() {
  return render(<StatisticsPage onUnauthorized={() => undefined} showToast={() => undefined} />);
}

describe("«Статистика» за период", () => {
  beforeEach(() => {
    vi.mocked(getPeriodStats).mockReset().mockResolvedValue(statsFixture);
    vi.mocked(getStatsAnalysis).mockReset().mockResolvedValue(analysisFixture);
    vi.mocked(getDrillSignals).mockReset().mockResolvedValue(drillFixture);
  });

  it("по умолчанию месяц: вывод конвейера и плашки сверху, вкладка «Сигналы»", async () => {
    renderPage();
    const today = moscowToday();
    expect(getPeriodStats).toHaveBeenCalledWith(addDays(today, -29), today);
    expect(getStatsAnalysis).toHaveBeenCalledWith(addDays(today, -29), today, NO_FILTERS);
    const conveyor = await screen.findByRole("region", { name: "Вывод за период" });
    expect(conveyor).toHaveTextContent("пришло 700");
    expect(conveyor).toHaveTextContent("отобрано 140");
    expect(conveyor).toHaveTextContent("оценено 60");
    expect(conveyor).toHaveTextContent("в дайджесте 7");
    const key = await screen.findByRole("region", { name: "Главное за период" });
    expect(within(key).getByText("Работали").parentElement).toHaveTextContent("2 из 3");
    expect(screen.getByRole("tab", { name: "Сигналы" })).toHaveAttribute("aria-selected", "true");
    for (const title of ["Воронка", "Источники", "Темы по дням", "Радар технологий", "Согласие людей с платформой"]) {
      expect(screen.getByRole("heading", { name: title })).toBeInTheDocument();
    }
  });

  it("период и фильтры одной строкой задают оба запроса; выгрузка тот же период", async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByRole("region", { name: "Вывод за период" });
    const today = moscowToday();
    const row = screen.getByRole("region", { name: "Фильтры статистики" });
    expect(within(row).getByLabelText("Период с")).toHaveValue(addDays(today, -29));
    expect(screen.queryByRole("button", { name: "Неделя" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Сегодня" })).toBeNull();
    fireEvent.change(within(row).getByLabelText("Период с"), { target: { value: addDays(today, -6) } });
    expect(getPeriodStats).toHaveBeenLastCalledWith(addDays(today, -6), today);
    expect(screen.getByRole("link", { name: "Выгрузить в Excel" }))
      .toHaveAttribute("href", `/api/stats/period/export?since=${addDays(today, -6)}&until=${today}`);
    await user.selectOptions(within(row).getByLabelText("Витрина"), "technology");
    expect(getStatsAnalysis).toHaveBeenLastCalledWith(addDays(today, -6), today, { ...NO_FILTERS, showcase: "technology" });
    await user.selectOptions(screen.getByLabelText("Страна события"), "Россия");
    expect(getStatsAnalysis).toHaveBeenLastCalledWith(addDays(today, -6), today,
      { showcase: "technology", country: "Россия", theme: null });
    expect(screen.getByText("Плашки считают весь период без фильтров витрины, страны и темы.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Сбросить" }));
    expect(getStatsAnalysis).toHaveBeenLastCalledWith(addDays(today, -6), today, NO_FILTERS);
  });

  it("свои даты применяются сразу; конец раньше начала не отправляется и называет причину", async () => {
    renderPage();
    await screen.findByRole("region", { name: "Вывод за период" });
    const calls = vi.mocked(getPeriodStats).mock.calls.length;
    // Даты от сегодняшней: постоянная раз в году совпала бы с датой по умолчанию, и поле не изменилось бы.
    const [since, before, until] = [-40, -60, -10].map((days) => addDays(moscowToday(), days));
    fireEvent.change(screen.getByLabelText("Период с"), { target: { value: since } });
    fireEvent.change(screen.getByLabelText("по"), { target: { value: before } });
    expect(screen.getByText("Конец раньше начала")).toBeInTheDocument();
    expect(getPeriodStats).toHaveBeenCalledTimes(calls + 1);
    fireEvent.change(screen.getByLabelText("по"), { target: { value: until } });
    expect(getPeriodStats).toHaveBeenLastCalledWith(since, until);
    expect(getStatsAnalysis).toHaveBeenLastCalledWith(since, until, NO_FILTERS);
  });

  it("нажатие на этап открывает список справа, фильтры не меняются; карточка ведёт в витрину", async () => {
    const user = userEvent.setup();
    renderPage();
    const conveyor = await screen.findByRole("region", { name: "Вывод за период" });
    const calls = vi.mocked(getStatsAnalysis).mock.calls.length;
    await user.click(within(conveyor).getByRole("button", { name: /в дайджесте/ }));
    const drawer = await screen.findByRole("dialog", { name: "В дайджесте за период" });
    expect(getDrillSignals).toHaveBeenLastCalledWith(expect.any(String), expect.any(String), NO_FILTERS, { stage: "digest" },
      { q: "", sort: "new", offset: 0 });
    await user.click(await within(drawer).findByRole("button", { name: /Alpha и Beta подписали контракт/ }));
    expect(within(drawer).getByRole("link", { name: "Открыть в витрине" })).toHaveAttribute("href", "?screen=signal-radar&q=%23501");
    expect(within(drawer).getByRole("link", { name: "Новость" })).toHaveAttribute("rel", "noopener noreferrer");
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(getStatsAnalysis).toHaveBeenCalledTimes(calls);
  });

  it("элемент графика выбирается и из списка «Открыть список»", async () => {
    const user = userEvent.setup();
    renderPage();
    const card = (await screen.findByRole("heading", { name: "Темы по дням" })).closest("section") as HTMLElement;
    await user.selectOptions(within(card).getByLabelText("Открыть список сигналов графика «Темы по дням»"), "0");
    await screen.findByRole("dialog");
    expect(getDrillSignals).toHaveBeenLastCalledWith(expect.any(String), expect.any(String), NO_FILTERS,
      { cell_theme: "Бурение", bucket: "2026-12-13T00:00" }, expect.anything());
  });

  it("«Взаимодействия»: партнёр из списка переходит в центр и открывает общие сигналы пары", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole("tab", { name: "Взаимодействия" }));
    const center = await screen.findByLabelText("Компания в центре");
    expect(center).toHaveValue("Alpha");
    const list = screen.getByRole("complementary", { name: "Партнёры компании в центре" });
    await user.click(within(list).getByRole("button", { name: /^Beta/ }));
    expect(getDrillSignals).toHaveBeenLastCalledWith(expect.any(String), expect.any(String), NO_FILTERS,
      { company: "Beta", partner: "Alpha" }, expect.anything());
    expect(screen.getByLabelText("Компания в центре")).toHaveValue("Beta");
    expect(screen.getByRole("button", { name: "← Назад к Alpha" })).toBeInTheDocument();
  });

  it("«Подробно»: прежние блоки на месте; с фильтрами подпись, что они считают весь период", async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByRole("region", { name: "Вывод за период" });
    await user.selectOptions(screen.getByLabelText("Витрина"), "business");
    await user.click(screen.getByRole("tab", { name: "Подробно" }));
    expect(await screen.findByText("Фильтры витрины, страны и темы этот раздел не меняют, здесь весь период."))
      .toBeInTheDocument();
    const captions = Array.from(document.querySelectorAll("figcaption")).map((node) => node.textContent);
    expect(captions).toContain("Пришло сигналов по дням");
    expect(screen.queryByRole("button", { name: "Сделки и контракты" })).toBeNull();
  });

  it("«Работа и затраты»: кто сколько сделал, оценки и затраты по статьям", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole("tab", { name: "Работа и затраты" }));
    const people = (await screen.findByRole("heading", { name: "Кто и сколько сделал" })).closest("section") as HTMLElement;
    expect(within(within(people).getByRole("table")).getByText("Анна (ann@example.test)")).toBeInTheDocument();
    const verdicts = screen.getByRole("heading", { name: "Какие оценки ставили" }).closest("section") as HTMLElement;
    expect(within(verdicts).getByText("42 отметки")).toBeInTheDocument();
    const costs = screen.getByRole("heading", { name: "Затраты" }).closest("section") as HTMLElement;
    expect(within(costs).getByText(/Курс ЦБ 80,00 ₽ за \$ на 12\.12\.2026/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Куда ушли деньги" })).toBeInTheDocument();
  });

  it("«Выгрузить в PDF» собирает файл за тот же период и фильтры", async () => {
    const user = userEvent.setup();
    const { exportStatisticsPdf } = await import("./analysis/pdfExport");
    renderPage();
    await screen.findByRole("region", { name: "Вывод за период" });
    await screen.findByRole("region", { name: "Главное за период" });
    await user.click(screen.getByRole("button", { name: "Выгрузить в PDF" }));
    const today = moscowToday();
    expect(exportStatisticsPdf).toHaveBeenCalledWith(expect.objectContaining({ since: addDays(today, -29), until: today,
      filters: "Обе витрины · все страны · все темы", analysis: analysisFixture, stats: statsFixture }));
  });

  it("ошибка сервера: состояние ошибки, «Повторить» перечитывает", async () => {
    vi.mocked(getStatsAnalysis).mockReset().mockRejectedValueOnce(new ApiError(500, "Внутренняя ошибка"))
      .mockResolvedValue(analysisFixture);
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Повторить" }));
    expect(await screen.findByRole("region", { name: "Вывод за период" })).toBeInTheDocument();
    expect(getStatsAnalysis).toHaveBeenCalledTimes(2);
  });
});
