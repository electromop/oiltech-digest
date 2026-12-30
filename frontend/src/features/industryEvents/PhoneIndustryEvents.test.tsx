import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { installTelegram, uninstallTelegram } from "../../telegram/fakeTelegram";
import { EVENTS } from "./eventFixtures";
import { card as row, month } from "./eventsTestScreen";
import { json, serve } from "./eventsTestServer";
import { PhoneIndustryEvents } from "./PhoneIndustryEvents";

// «Конференции» в кабинете: те же данные и те же «Мои», что на компьютере, только в телефонной раскладке.

function open() {
  const toast = vi.fn();
  const card = vi.fn();
  render(<PhoneIndustryEvents onUnauthorized={() => undefined} showToast={toast} onOpenCard={card} />);
  return { toast, card };
}


afterEach(() => {
  vi.unstubAllGlobals();
  uninstallTelegram();
});

describe("«Конференции» в кабинете", () => {
  it("те же вкладки и месяцы, правки нет даже у администратора, ленты года нет", async () => {
    serve({ can_edit: true });
    open();
    expect(await screen.findByRole("tab", { name: "Впереди 5" })).toHaveAttribute("aria-selected", "true");
    fireEvent.click(month(/^Март 2027/));
    expect(within(row("Южный форум 2027")).getByText("Геленджик")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Добавить" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Изменить/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Лента года" })).not.toBeInTheDocument();
  });

  it("карта мира открывается кнопкой в шапке карты", async () => {
    serve();
    open();
    fireEvent.click(await screen.findByRole("button", { name: "Мир 1" }));
    expect(month(/^Ноябрь 2027/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Россия 4" })).toBeInTheDocument();
    // Нажатая кнопка ушла вместе с прежней картой: фокус остаётся у карты, а не в начале страницы.
    await waitFor(() => expect(screen.getByRole("region", { name: "Карта, Мир" })).toHaveFocus());
  });

  it("сигнал открывается карточкой кабинета, а не новой вкладкой", async () => {
    serve();
    const { card } = open();
    fireEvent.click(await screen.findByRole("tab", { name: "Прошли 2" }));
    fireEvent.click(month(/^Октябрь 2026/));
    fireEvent.click(within(row("Энергетическая неделя 2026")).getByRole("button", { name: "12 сигналов" }));
    fireEvent.click(await screen.findByRole("link", { name: "Открыть карточку №20540" }));
    expect(card).toHaveBeenCalledWith(expect.objectContaining({ id: 20540, showcase: "business" }));
  });

  it("запись: сообщение в Telegram вместо письма, отметка видна в «Моих»", async () => {
    const telegram = installTelegram();
    const server = serve();
    open();
    await screen.findByRole("tab", { name: "Впереди 5" });
    fireEvent.click(month(/^Апрель 2027/));
    fireEvent.click(within(row("Буровая неделя 2027")).getByRole("button", { name: "Записаться" }));
    // Окно выбора чата открывает сам Telegram, без перехода через браузер.
    fireEvent.click(screen.getByRole("button", { name: /^Отправить в Telegram/ }));
    expect(telegram.app.openTelegramLink).toHaveBeenCalledWith(expect.stringMatching(/^https:\/\/t\.me\/share\/url\?url=/));
    expect(screen.queryByRole("link", { name: /^Письмо себе/ })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox", { name: /Я собираюсь/ }));
    await waitFor(() => expect(screen.getByRole("tab", { name: "Мои 1" })).toBeInTheDocument());
    expect(server.sent("PUT").map((call) => call.path)).toEqual(["/api/industry-events/3/plan"]);
  });

  it("окно записи закрывает «Назад» Telegram, отказ в файле стоит в самом окне", async () => {
    const telegram = installTelegram();
    serve({}, (call) => (call.path === "/api/downloads" ? json({ detail: "Слишком много ссылок за час" }, 429) : null));
    open();
    await screen.findByRole("tab", { name: "Впереди 5" });
    expect(telegram.back.visible).toBe(false);
    fireEvent.click(month(/^Апрель 2027/));
    fireEvent.click(within(row("Буровая неделя 2027")).getByRole("button", { name: "Записаться" }));
    expect(telegram.back.visible).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: /^В календарь/ }));
    expect(await within(screen.getByRole("dialog")).findByRole("alert")).toHaveTextContent("Слишком много ссылок за час");
    act(() => telegram.back.click());
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(telegram.back.visible).toBe(false);
  });

  it("файлы скачиваются одноразовой ссылкой системным окном Telegram", async () => {
    const telegram = installTelegram();
    const server = serve({ events: EVENTS.map((e) => ({ ...e, planned: e.id === 3 })) });
    open();
    fireEvent.click(await screen.findByRole("tab", { name: "Мои 1" }));
    fireEvent.click(screen.getByRole("button", { name: "В календарь" }));
    // Telegram идёт по ссылке сам, без входа: прямой адрес раздела ему ответит отказом.
    await waitFor(() => expect(telegram.app.downloadFile).toHaveBeenCalledWith(
      { url: `${window.location.origin}/api/downloads/token`, file_name: "Мои_конференции.ics" }, expect.any(Function)));
    expect(server.sent("POST")).toEqual([{ method: "POST", path: "/api/downloads", body: { kind: "industry_events", ref: "my.ics" } }]);
    fireEvent.click(screen.getByRole("button", { name: "В таблицу" }));
    await waitFor(() => expect(server.sent("POST")).toHaveLength(2));
    expect(server.sent("POST")[1].body).toEqual({ kind: "industry_events", ref: "my.xlsx" });
  });

  it("пустые «Мои» предлагают ближайшие в России", async () => {
    serve();
    open();
    fireEvent.click(await screen.findByRole("tab", { name: "Мои 0" }));
    expect(within(screen.getByRole("region", { name: "Ближайшие в России" })).getAllByRole("heading", { level: 3 })).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: "все предстоящие" }));
    expect(screen.getByRole("tab", { name: "Впереди 5" })).toHaveAttribute("aria-selected", "true");
  });
});
