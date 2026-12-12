import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import { getPeriodStats } from "../../api/stats";
import { statsFixture } from "./fixture.test-data";
import { addDays, moscowToday } from "./period";
import { StatisticsPage } from "./StatisticsPage";

vi.mock("../../api/stats", () => ({
  getPeriodStats: vi.fn(),
  periodExportUrl: (since: string, until: string) => `/api/stats/period/export?since=${since}&until=${until}`,
}));

function renderPage() {
  return render(<StatisticsPage onUnauthorized={() => undefined} showToast={() => undefined} />);
}

describe("«Статистика» за период", () => {
  beforeEach(() => {
    vi.mocked(getPeriodStats).mockReset();
    vi.mocked(getPeriodStats).mockResolvedValue(statsFixture);
  });

  it("по умолчанию неделя: ключевые числа сверху, месяцев и «Показать таблицей» нет", async () => {
    renderPage();
    const today = moscowToday();
    expect(getPeriodStats).toHaveBeenCalledWith(addDays(today, -6), today);
    const key = await screen.findByRole("region", { name: "Главное за период" });
    expect(within(key).getByText("Пришло сигналов").parentElement).toHaveTextContent("700");
    expect(within(key).getByText("Отобрано в ленты").parentElement).toHaveTextContent("140");
    expect(within(key).getByText("Из них в дайджесте").parentElement).toHaveTextContent("7");
    expect(within(key).getByText("Работали").parentElement).toHaveTextContent("2 из 3");
    expect(within(key).getByText("Затраты").parentElement).toHaveTextContent("1 620 ₽");
    expect(screen.queryByText("Показать таблицей")).toBeNull();
    expect(screen.queryByRole("button", { name: /мес$/ })).toBeNull();
    expect(screen.getByRole("button", { name: "Неделя" })).toHaveAttribute("aria-pressed", "true");
  });

  it("«Сегодня» и «Месяц» берут один день и 30 дней по сегодня, выгрузка тот же период", async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByRole("region", { name: "Главное за период" });
    const today = moscowToday();
    await user.click(screen.getByRole("button", { name: "Сегодня" }));
    expect(getPeriodStats).toHaveBeenLastCalledWith(today, today);
    expect(screen.getByRole("link", { name: "Выгрузить в Excel" }))
      .toHaveAttribute("href", `/api/stats/period/export?since=${today}&until=${today}`);
    await user.click(screen.getByRole("button", { name: "Месяц" }));
    expect(getPeriodStats).toHaveBeenLastCalledWith(addDays(today, -29), today);
  });

  it("свой период: две даты и «Показать»; конец раньше начала не отправляется", async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByRole("region", { name: "Главное за период" });
    await user.click(screen.getByRole("button", { name: "Период" }));
    const since = screen.getByLabelText("С");
    const until = screen.getByLabelText("По");
    fireEvent.change(since, { target: { value: "2026-11-30" } });
    fireEvent.change(until, { target: { value: "2026-11-01" } });
    expect(screen.getByRole("button", { name: "Показать" })).toBeDisabled();
    expect(screen.getByText("Конец раньше начала")).toBeInTheDocument();
    fireEvent.change(until, { target: { value: "2026-12-07" } });
    await user.click(screen.getByRole("button", { name: "Показать" }));
    expect(getPeriodStats).toHaveBeenLastCalledWith("2026-11-30", "2026-12-07");
  });

  it("кто и сколько сделал: таблица с итогом и долей, без действий свёрнуты", async () => {
    renderPage();
    const card = (await screen.findByRole("heading", { name: "Кто и сколько сделал" })).closest("section") as HTMLElement;
    const table = within(card).getByRole("table");
    expect(within(table).getAllByRole("columnheader").map((cell) => cell.textContent))
      .toEqual(["Участник", "Обратная связь", "«В дайджест»", "Решения", "Материалы", "Всего", "Доля"]);
    const ann = within(table).getByText("Анна (ann@example.test)").closest("tr") as HTMLElement;
    expect(within(ann).getByText("37")).toBeInTheDocument();
    expect(within(ann).getByText("74%")).toBeInTheDocument();
    expect(within(table).queryByText("idle@example.test")).toBeNull();
    expect(within(card).getByText("Без действий: 1 человек")).toBeInTheDocument();
  });

  it("оценки по группам, затраты по статьям с курсом, графики с понятными заголовками", async () => {
    renderPage();
    const verdicts = (await screen.findByRole("heading", { name: "Какие оценки ставили" })).closest("section") as HTMLElement;
    expect(within(verdicts).getByText("42 отметки")).toBeInTheDocument();
    expect(within(verdicts).getByText("Хорошие").nextSibling).toHaveTextContent("12");
    const costs = screen.getByRole("heading", { name: "Затраты" }).closest("section") as HTMLElement;
    expect(within(costs).getByText("«Отбор»")).toBeInTheDocument();
    expect(within(costs).getByText(/Курс ЦБ 80,00 ₽ за \$ на 12\.12\.2026/)).toBeInTheDocument();
    const captions = Array.from(document.querySelectorAll("figcaption")).map((node) => node.textContent);
    expect(captions).toEqual(["Пришло сигналов по дням", "Отобрано в ленты по дням", "Действия людей по дням",
      "Сколько человек что-то сделали по дням", "Затраты по дням, ₽", "Где открывали платформу по дням"]);
  });

  it("ошибка сервера: состояние ошибки, «Повторить» перечитывает", async () => {
    vi.mocked(getPeriodStats).mockReset();
    vi.mocked(getPeriodStats).mockRejectedValueOnce(new ApiError(500, "Внутренняя ошибка")).mockResolvedValue(statsFixture);
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Повторить" }));
    expect(await screen.findByRole("region", { name: "Главное за период" })).toBeInTheDocument();
    expect(getPeriodStats).toHaveBeenCalledTimes(2);
  });
});
