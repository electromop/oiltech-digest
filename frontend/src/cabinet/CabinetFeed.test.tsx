import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createSignalFeedback, getSignalSummary, listSignals, updateSignal, type SignalQuery } from "../api/signals";
import type { Signal } from "../api/types";
import { SignalRadarPage } from "../features/signals/SignalRadarPage";
import { baseSignal } from "../features/signals/radarTestSupport";
import { inGroup, summaryThemes } from "../features/signals/showcaseTestServer";
import { installTelegram, uninstallTelegram, type FakeTelegram } from "../telegram/fakeTelegram";

// Лента кабинета: «Не оценено мной» с числом оставшихся, после сохранения отметки следующая неоценённая карточка;
// кнопки Telegram на экране карточки и их замена своими кнопками в браузере; «Отправить коллеге».

vi.mock("../api/signals", () => ({
  listSignals: vi.fn(),
  getSignalSummary: vi.fn(),
  updateSignal: vi.fn(),
  editIssueMaterial: vi.fn(),
  createSignalFeedback: vi.fn(),
  returnSignal: vi.fn(),
  restoreSignal: vi.fn(),
  getSignalSearchHealth: vi.fn(),
  getSignalDictionaries: vi.fn(() => Promise.reject(new Error("нет справочников"))),
}));
vi.mock("../api/cabinet", () => ({ sendInterestEvents: vi.fn(async () => ({ ok: true, written: 1 })) }));

const card = (id: number, title: string, score: number): Signal => ({
  ...baseSignal, id, signal_key: `k${id}`, title_ru: title, theme: "Бурение", score, otbor_decision: "accept",
});
const CARDS = [card(21, "Роботизированная буровая", 90), card(22, "Колтюбинг нового поколения", 80),
  card(23, "Цифровой двойник куста", 70)];

function serve(cards: Signal[]) {
  const rated = new Set<number>();
  const visible = (query: SignalQuery) => cards.filter((item) => (!query.unrated || !rated.has(item.id)) && inGroup(item, query.theme));
  vi.mocked(listSignals).mockImplementation(async (query: SignalQuery = {}) =>
    visible(query).sort((a, b) => b.score - a.score).map((item) => ({ ...item })));
  vi.mocked(getSignalSummary).mockImplementation(async (query: SignalQuery = {}) => ({
    total: cards.length, new_7d: 0, in_digest: 0, with_feedback: rated.size, merged: 0,
    matching: visible(query).length, themes: summaryThemes(visible({ ...query, theme: undefined })),
    unrated: cards.filter((item) => !rated.has(item.id)).length,
  }));
  vi.mocked(updateSignal).mockResolvedValue({ ok: true });
  vi.mocked(createSignalFeedback).mockImplementation(async (payload) => {
    rated.add(payload.signal_id as number);
    return { ok: true, event_id: 1, applied: false,
      block: { id: 1, author: "коллега", verdict: payload.verdict ?? null, reason: null, comment: null, created_at: "2026-12-08T10:00:00Z" } };
  });
  return rated;
}

function renderFeed(props: Partial<Parameters<typeof SignalRadarPage>[0]> = {}) {
  const toast = vi.fn();
  render(<SignalRadarPage onUnauthorized={() => undefined} showToast={toast} showcase="business" cabinet botUsername="oiltech_test_bot" {...props} />);
  return toast;
}

function unratedTile() {
  return screen.getByText("Не оценено мной").closest("button") as HTMLButtonElement;
}

async function openCard(title: string) {
  const row = (await screen.findByText(title)).closest(".signalCard") as HTMLElement;
  fireEvent.click(within(row).getByRole("button", { name: "Раскрыть сигнал" }));
  return screen.findByRole("dialog", { name: title });
}

describe("лента кабинета в Telegram", () => {
  let telegram: FakeTelegram;
  beforeEach(() => {
    telegram = installTelegram();
    serve(CARDS);
  });
  afterEach(uninstallTelegram);

  it("старый клиент Telegram без второй нижней кнопки: «В дайджест» своей кнопкой на экране карточки", async () => {
    uninstallTelegram();
    telegram = installTelegram({ version: "7.0" });
    renderFeed();
    const dialog = await openCard("Роботизированная буровая");
    expect(telegram.main.text).toBe("Оценить");
    expect(telegram.secondary.visible).toBe(false);
    const bottom = dialog.querySelector(".signalCardScreenBottom") as HTMLElement;
    expect(within(bottom).getByRole("button", { name: "В дайджест" })).toBeInTheDocument();
    expect(within(bottom).queryByRole("button", { name: "Оценить" })).toBeNull();
  });

  it("нет связи при первой загрузке: ошибка на месте списка с «Повторить», а не «карточек нет»", async () => {
    const answer = vi.mocked(getSignalSummary).getMockImplementation();
    vi.mocked(getSignalSummary).mockRejectedValueOnce(new TypeError("Failed to fetch"));
    const toast = renderFeed();
    expect(await screen.findByText(/Нет связи с платформой: сигналы не загрузились/)).toBeInTheDocument();
    expect(screen.queryByText(/карточек нет/)).toBeNull();
    expect(toast).not.toHaveBeenCalled();
    vi.mocked(getSignalSummary).mockImplementation(answer!);
    fireEvent.click(screen.getByRole("button", { name: "Повторить" }));
    await waitFor(() => expect(within(unratedTile()).getByText("3")).toBeInTheDocument());
  });

  it("плашка «Не оценено мной» показывает, сколько осталось, и включает фильтр", async () => {
    renderFeed();
    await waitFor(() => expect(within(unratedTile()).getByText("3")).toBeInTheDocument());
    fireEvent.click(unratedTile());
    await waitFor(() => expect(vi.mocked(getSignalSummary).mock.lastCall?.[0]?.unrated).toBe(true));
    expect(unratedTile()).toHaveAttribute("aria-pressed", "true");
    expect(telegram.app.HapticFeedback?.selectionChanged).toHaveBeenCalled();
  });

  it("экран карточки: «Назад» Telegram, «Оценить» главной кнопкой, «В дайджест» второй, своих кнопок нет", async () => {
    renderFeed();
    const dialog = await openCard("Роботизированная буровая");
    // Своей «Назад» нет: фокус на заголовке карточки.
    expect(document.activeElement).toBe(within(dialog).getByRole("heading", { name: "Роботизированная буровая" }));
    expect(telegram.back.visible).toBe(true);
    expect(telegram.main.text).toBe("Оценить");
    expect(telegram.secondary.text).toBe("В дайджест");
    expect(within(dialog).queryByRole("button", { name: /Назад/ })).toBeNull();
    expect(dialog.querySelector(".signalCardScreenBottom")).toBeNull();
    telegram.secondary.click();
    await waitFor(() => expect(vi.mocked(updateSignal)).toHaveBeenCalledWith(21, { selected_for_digest: true }));
    await waitFor(() => expect(telegram.secondary.text).toBe("✓ В дайджесте"));
    telegram.back.click();
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Роботизированная буровая" })).toBeNull());
    expect(telegram.back.visible).toBe(false);
    expect(telegram.main.visible).toBe(false);
  });

  it("в режиме «Не оценено мной» после сохранения отметки открывается следующая неоценённая карточка", async () => {
    const toast = renderFeed({ startUnrated: true });
    await openCard("Роботизированная буровая");
    telegram.main.click();
    await waitFor(() => expect(telegram.main.text).toBe("Сохранить оценку"));
    fireEvent.change(screen.getByLabelText("Оценка сигнала"), { target: { value: "approved" } });
    telegram.main.click();
    expect(await screen.findByRole("dialog", { name: "Колтюбинг нового поколения" })).toBeInTheDocument();
    expect(vi.mocked(createSignalFeedback).mock.calls[0][0]).toMatchObject({ signal_id: 21, verdict: "approved" });
    expect(telegram.app.HapticFeedback?.notificationOccurred).toHaveBeenCalledWith("success");
    // Без движения смену карточки называет сообщение: отметка сохранена и сколько осталось.
    expect(toast).toHaveBeenCalledWith(expect.stringMatching(/^Отметка сохранена.*\. Осталось не оценённых: 2\.$/));
    await waitFor(() => expect(within(unratedTile()).getByText("2")).toBeInTheDocument());
  });

  it("последняя неоценённая: экран закрывается и сообщение «всё оценено»", async () => {
    serve([CARDS[0]]);
    const toast = renderFeed({ startUnrated: true });
    await openCard("Роботизированная буровая");
    telegram.main.click();
    fireEvent.change(await screen.findByLabelText("Оценка сигнала"), { target: { value: "reject" } });
    telegram.main.click();
    await waitFor(() => expect(toast).toHaveBeenCalledWith(expect.stringMatching(/^Отметка сохранена.*\. В выборке всё оценено\.$/)));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("«Отправить коллеге» открывает выбор чата Telegram с запросом боту", async () => {
    renderFeed();
    const dialog = await openCard("Колтюбинг нового поколения");
    fireEvent.click(within(dialog).getByRole("button", { name: "Отправить коллеге" }));
    expect(telegram.app.switchInlineQuery).toHaveBeenCalledWith("s22", ["users", "groups"]);
  });

  it("инлайн-режим бота выключен: «Отправить коллеге» открывает окно «Поделиться» Telegram со ссылкой в кабинет", async () => {
    vi.mocked(telegram.app.switchInlineQuery!).mockImplementationOnce(() => {
      throw new Error("WebAppInlineModeDisabled");
    });
    renderFeed();
    const dialog = await openCard("Колтюбинг нового поколения");
    fireEvent.click(within(dialog).getByRole("button", { name: "Отправить коллеге" }));
    expect(telegram.app.openTelegramLink).toHaveBeenCalledWith(
      expect.stringContaining(`https://t.me/share/url?url=${encodeURIComponent("https://t.me/oiltech_test_bot?startapp=s22")}`));
  });

  it("ссылка в кабинет открывает экран своей карточки", async () => {
    renderFeed({ openCard: 23 });
    expect(await screen.findByRole("dialog", { name: "Цифровой двойник куста" })).toBeInTheDocument();
  });
});

describe("лента кабинета в браузере телефона", () => {
  beforeEach(() => {
    uninstallTelegram();
    serve(CARDS);
  });

  it("свои «Назад», «Оценить» и «В дайджест» вместо кнопок Telegram", async () => {
    renderFeed();
    const dialog = await openCard("Роботизированная буровая");
    expect(within(dialog).getByRole("button", { name: /Назад/ })).toBeInTheDocument();
    const bottom = dialog.querySelector(".signalCardScreenBottom") as HTMLElement;
    expect(within(bottom).getByRole("button", { name: "Оценить" })).toBeInTheDocument();
    expect(within(bottom).getByRole("button", { name: "В дайджест" })).toBeInTheDocument();
    fireEvent.click(within(bottom).getByRole("button", { name: "Оценить" }));
    expect(await within(dialog).findByRole("button", { name: "Сохранить" })).toBeInTheDocument();
  });

  it("ссылка «Ещё» из канала сигналов открывает карточку сразу с формой оценки", async () => {
    renderFeed({ openCard: 23, openForm: true });
    const dialog = await screen.findByRole("dialog", { name: "Цифровой двойник куста" });
    expect(await within(dialog).findByRole("button", { name: "Сохранить" })).toBeInTheDocument();
  });

  it("лист оценки тянется вниз за полоску: недалеко встаёт на место, дальше 96 px закрывается", async () => {
    renderFeed();
    const dialog = await openCard("Роботизированная буровая");
    fireEvent.click(within(dialog.querySelector(".signalCardScreenBottom") as HTMLElement)
      .getByRole("button", { name: "Оценить" }));
    await within(dialog).findByRole("button", { name: "Сохранить" });
    const grabber = dialog.querySelector(".signalSheetGrabber") as HTMLElement;
    // Медленное движение (секунда между касанием и отпусканием): решает только расстояние.
    const drag = (to: number) => {
      const now = vi.spyOn(Date, "now").mockReturnValue(1_000);
      fireEvent.touchStart(grabber, { touches: [{ clientY: 100 }] });
      fireEvent.touchMove(grabber, { touches: [{ clientY: to }] });
      now.mockReturnValue(2_000);
      fireEvent.touchEnd(grabber);
      now.mockRestore();
    };
    drag(140);
    expect(within(dialog).getByRole("button", { name: "Сохранить" })).toBeInTheDocument();
    drag(260);
    await waitFor(() => expect(within(dialog).queryByRole("button", { name: "Сохранить" })).toBeNull());
  });

  it("«Отправить коллеге» открывает окно «поделиться» Telegram со ссылкой в кабинет", async () => {
    const open = vi.spyOn(window, "open").mockImplementation(() => null);
    renderFeed();
    const dialog = await openCard("Колтюбинг нового поколения");
    fireEvent.click(within(dialog).getByRole("button", { name: "Отправить коллеге" }));
    expect(open.mock.calls[0][0]).toContain(encodeURIComponent("https://t.me/oiltech_test_bot?startapp=s22"));
    open.mockRestore();
  });
});

describe("параметр запуска кабинета", () => {
  it("карточка, карточка с формой оценки, «Не оценено мной» и вкладки", async () => {
    const { startFrom } = await import("./CabinetShell");
    expect(startFrom("s23")).toEqual({ tab: "feed", card: 23, unrated: false, form: false });
    expect(startFrom("f23")).toEqual({ tab: "feed", card: 23, unrated: false, form: true });
    expect(startFrom("unrated")).toEqual({ tab: "feed", card: null, unrated: true, form: false });
    expect(startFrom("materials")).toEqual({ tab: "materials", card: null, unrated: false, form: false });
    expect(startFrom("f<script>")).toEqual({ tab: "feed", card: null, unrated: false, form: false });
  });
});
