import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../../app/App";
import { ADMIN, MEMBER, screenWidth } from "../../app/appTestServer";
import { ALL, cleanNotices, CLOSE, comeBack, DECIDE, findBell, ISSUE, later, MATERIAL, openList, openSite as open,
  prepareNotices, serveNotices, siteClosed as closed, siteList as list, SOURCES, titles } from "./noticesTestScreen";

// Колокольчик на сайте: приложение целиком с подставным сервером. Число и его рост, открытие и закрытие, две части, пустой
// список, сбой и переходы. Нажатия в списке: NotificationsPresses.test.tsx, кабинет: NotificationsCabinet.test.tsx.

beforeEach(() => {
  prepareNotices();
  screenWidth(false);
});
afterEach(cleanNotices);

describe("колокольчик и число", () => {
  it("в шапке стоит число строк, которые горят или новые, и его слышит диктор", async () => {
    serveNotices(ALL);
    render(<App />);
    const button = await screen.findByRole("button", { name: "Уведомления, ждут внимания 5" });
    expect(button).toHaveTextContent("5");
  });

  it("без новых и горящих числа нет", async () => {
    serveNotices([{ ...ISSUE, state: "seen" }]);
    render(<App />);
    await open();
    expect(titles()).toEqual([ISSUE.title]);
    expect(screen.getByRole("button", { name: "Уведомления, новых нет" }).textContent).toBe("");
  });

  it("колокольчик не запущен: в шапке его нет, и список не запрашивается", async () => {
    const { calls } = serveNotices(ALL, { user: { ...ADMIN, notifications: false } });
    render(<App />);
    await screen.findByRole("heading", { name: "Бизнес-лента" });
    expect(screen.queryByRole("button", { name: /^Уведомления, / })).toBeNull();
    expect(calls.some((one) => one.url.pathname.startsWith("/api/notifications"))).toBe(false);
  });

  it("число обновляется раз в минуту, пока вкладка видна, и сразу при возвращении на неё", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { server, calls } = serveNotices([ISSUE]);
    render(<App />);
    await screen.findByRole("button", { name: "Уведомления, ждут внимания 1" });
    const asked = () => calls.filter((one) => one.url.pathname === "/api/notifications").length;
    const before = asked();

    server.items = [ISSUE, MATERIAL];
    await act(async () => { await vi.advanceTimersByTimeAsync(59_000); });
    expect(asked()).toBe(before);
    await act(async () => { await vi.advanceTimersByTimeAsync(1_500); });
    expect(await screen.findByRole("button", { name: "Уведомления, ждут внимания 2" })).toBeInTheDocument();

    // Вкладку спрятали: опрос молчит; вернулись: спрашивает сразу.
    const hidden = vi.spyOn(document, "hidden", "get").mockReturnValue(true);
    const quiet = asked();
    await act(async () => { await vi.advanceTimersByTimeAsync(180_000); });
    expect(asked()).toBe(quiet);
    server.items = ALL;
    hidden.mockReturnValue(false);
    comeBack();
    expect(await screen.findByRole("button", { name: "Уведомления, ждут внимания 5" })).toBeInTheDocument();
    hidden.mockRestore();
  });

  it("число выросло: колокольчик качается один раз, диктор объявляет; уменьшилось: молчит", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { server } = serveNotices([ISSUE]);
    const { container } = render(<App />);
    await screen.findByRole("button", { name: "Уведомления, ждут внимания 1" });
    const said = () => container.querySelector(".ntSaid")?.textContent;
    expect(container.querySelector(".ntRing")).toBeNull();
    expect(said()).toBe("");

    server.items = [ISSUE, MATERIAL];
    await act(async () => { await vi.advanceTimersByTimeAsync(60_500); });
    await screen.findByRole("button", { name: "Уведомления, ждут внимания 2" });
    const rung = container.querySelector(".ntRing");
    expect(rung).not.toBeNull();
    expect(said()).toBe("Уведомления, ждут внимания 2");

    server.items = [ISSUE];
    await act(async () => { await vi.advanceTimersByTimeAsync(60_500); });
    await screen.findByRole("button", { name: "Уведомления, ждут внимания 1" });
    expect(container.querySelector(".ntRing")).toBe(rung);
    expect(said()).toBe("Уведомления, ждут внимания 2");
  });
});

describe("список на сайте", () => {
  it("сверху «Нужно сделать» с ближайшим сроком, ниже «К сведению» с числом новых", async () => {
    serveNotices(ALL);
    render(<App />);
    const { panel } = await open();
    expect(within(panel).getAllByRole("heading", { level: 3 }).map((one) => one.textContent)).toEqual(
      ["Нужно сделатьближайший срок 4 января", "К сведению3 новых"]);
    expect(titles()).toEqual([CLOSE, DECIDE, SOURCES, MATERIAL, ISSUE].map((one) => one.title));
    const close = within(panel).getByText(CLOSE.title).closest("li")!;
    expect(close).toHaveTextContent("Месячный дайджест");
    expect(close).toHaveTextContent("осталось 9 дней");
    const sources = within(panel).getByText(SOURCES.title).closest("li")!;
    expect(sources).toHaveTextContent("28 декабря");
    expect(within(sources).getByText("Обзор промысла").nextSibling).toHaveTextContent("не открывается с 19 декабря");
  });

  it("дело одно: срок просто назван; всё посмотрели: «новых нет»", async () => {
    serveNotices([DECIDE, { ...ISSUE, state: "seen" }]);
    render(<App />);
    const { panel } = await open();
    expect(within(panel).getAllByRole("heading", { level: 3 }).map((one) => one.textContent)).toEqual(
      ["Нужно сделатьсрок 4 января", "К сведениюновых нет"]);
  });

  it("красных точек столько же, сколько в числе; новое диктор называет новым", async () => {
    serveNotices([CLOSE, MATERIAL, ISSUE, { ...SOURCES, state: "seen" }]);
    render(<App />);
    const { panel } = await open();
    expect(screen.getByRole("button", { name: "Уведомления, ждут внимания 3" })).toBeInTheDocument();
    expect(panel.querySelectorAll(".ntDot")).toHaveLength(3);
    expect(within(panel).getByRole("heading", { name: `Новое. ${ISSUE.title}` })).toBeInTheDocument();
    for (const title of [CLOSE.title, SOURCES.title]) expect(within(panel).getByRole("heading", { name: title })).toBeInTheDocument();
  });

  it("когда это было: сегодня с часом, вчера, дальше числом по Москве", async () => {
    const at = (moment: string, id: number) => ({ ...ISSUE, id, at: moment, title: `Строка ${id}` });
    serveNotices([at("2027-01-01T08:05:00+03:00", 11), at("2026-12-31T23:50:00+03:00", 12), at("2026-12-30T00:10:00+03:00", 13)]);
    render(<App />);
    const { panel } = await open();
    expect([...panel.querySelectorAll("time")].map((one) => one.textContent)).toEqual(["сегодня, 08:05", "вчера", "30 декабря"]);
  });

  it("часть одна: её заголовка нет", async () => {
    serveNotices([ISSUE, MATERIAL]);
    render(<App />);
    const { panel } = await open();
    expect(within(panel).queryByText("К сведению")).toBeNull();
    expect(within(panel).queryByText("Нужно сделать")).toBeNull();
    expect(titles()).toHaveLength(2);
  });

  it("закрывают крестик, Esc и нажатие мимо; после крестика и Esc фокус на колокольчике", async () => {
    serveNotices([CLOSE]);
    render(<App />);
    const user = userEvent.setup();
    await open(user);
    await user.click(screen.getByRole("button", { name: "Закрыть уведомления" }));
    await closed();
    expect(await findBell()).toHaveFocus();
    await open(user);
    expect(screen.getByRole("heading", { name: "Уведомления" })).toHaveFocus();
    await user.keyboard("{Escape}");
    await closed();
    expect(await findBell()).toHaveFocus();
    await open(user);
    await user.click(screen.getByRole("heading", { name: "Бизнес-лента" }));
    await closed();
    await open(user);
    await user.click(await findBell());
    await closed();
  });

  it("сообщение внизу не мимо, а нажатие в рамку с PDF мимо: о нём говорит окно, потерявшее фокус", async () => {
    const { server } = serveNotices([ISSUE, MATERIAL]);
    render(<App />);
    const { user } = await open();
    server.refusal = 500;
    await user.click(screen.getByRole("button", { name: `Убрать уведомление «${ISSUE.title}»` }));
    later(520);
    await user.click(await screen.findByRole("button", { name: "Закрыть уведомление" }));
    expect(await list()).toBeInTheDocument();

    const frame = document.body.appendChild(document.createElement("iframe"));
    act(() => { window.dispatchEvent(new Event("blur")); });
    expect(await list()).toBeInTheDocument();
    frame.focus();
    act(() => { window.dispatchEvent(new Event("blur")); });
    await closed();
    frame.remove();
  });

  it("узкий сайт: список закрывает меню разделов, а не встаёт под ним", async () => {
    serveNotices(ALL);
    render(<App />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Открыть меню разделов" }));
    expect(screen.getByRole("button", { name: "Закрыть меню разделов" })).toHaveAttribute("aria-expanded", "true");
    await open(user);
    expect(screen.getByRole("button", { name: "Открыть меню разделов" })).toHaveAttribute("aria-expanded", "false");
  });

  it("посмотрели и закрыли: новое гаснет, дело со сроком горит", async () => {
    const { calls } = serveNotices(ALL);
    render(<App />);
    const { user } = await open();
    await user.keyboard("{Escape}");
    expect(await screen.findByRole("button", { name: "Уведомления, ждут внимания 2" })).toBeInTheDocument();
    expect(calls.find((one) => one.url.pathname === "/api/notifications/seen")?.body).toEqual({ ids: [3, 4, 5] });
  });

  it("строка, которая пришла при открытом списке, остаётся новой", async () => {
    const { server, calls } = serveNotices([ISSUE]);
    render(<App />);
    const { user } = await open();
    server.items = [MATERIAL, ISSUE];
    comeBack();
    expect(await screen.findByText(MATERIAL.title)).toBeInTheDocument();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(calls.find((one) => one.url.pathname === "/api/notifications/seen")?.body).toEqual({ ids: [5] }));
    expect(await screen.findByRole("button", { name: "Уведомления, ждут внимания 1" })).toBeInTheDocument();
  });

  it("у одинаковых кнопок разных материалов на слух различается текст строки", async () => {
    serveNotices([MATERIAL, { ...MATERIAL, id: 44, text: "«Новый буровой станок»." }]);
    render(<App />);
    await open();
    for (const text of ["«Испытание насоса на промысле».", "«Новый буровой станок»."]) {
      expect(screen.getByRole("button", { name: "Открыть материал", description: text })).toBeInTheDocument();
      expect(screen.getByRole("button", { name: `Убрать уведомление «${MATERIAL.title}»`, description: text })).toBeInTheDocument();
    }
  });
});

describe("пусто, сбой и переходы", () => {
  it("пустой список говорит, что сюда придёт, своими словами для администратора и участника", async () => {
    serveNotices([]);
    const first = render(<App />);
    await open();
    expect(screen.getByText("Уведомлений пока нет")).toBeInTheDocument();
    expect(screen.getByText(/неполадки источников/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Очистить список" })).toBeNull();
    first.unmount();

    serveNotices([], { user: { ...MEMBER, notifications: true } });
    render(<App />);
    await open();
    expect(screen.getByText(/решение по вашему материалу/)).toBeInTheDocument();
    expect(screen.queryByText(/неполадки источников/)).toBeNull();
  });

  it("сбой загрузки: «Не удалось загрузить уведомления» и «Повторить», число прежнее", async () => {
    const { server } = serveNotices([ISSUE]);
    render(<App />);
    await screen.findByRole("button", { name: "Уведомления, ждут внимания 1" });
    server.refusal = 500;
    const { user } = await open();
    expect(await screen.findByText("Не удалось загрузить уведомления")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Уведомления, ждут внимания 1" })).toBeInTheDocument();
    expect(screen.queryByText("Уведомлений пока нет")).toBeNull();
    server.refusal = 0;
    server.items = [ISSUE, MATERIAL];
    await user.click(screen.getByRole("button", { name: "Повторить" }));
    expect(screen.getByRole("heading", { name: "Уведомления" })).toHaveFocus();
    expect(await screen.findByText(MATERIAL.title)).toBeInTheDocument();
    expect(screen.queryByText("Не удалось загрузить уведомления")).toBeNull();
  });

  it.each(["«Повторить»", "опрос"])("список принёс не сам показ, а %s: прочитанное гаснет", async (how) => {
    const { server, calls } = serveNotices([ISSUE, MATERIAL]);
    server.refusal = 500;
    render(<App />);
    const { user } = await open();
    await screen.findByText("Не удалось загрузить уведомления");
    server.refusal = 0;
    if (how === "опрос") comeBack();
    else await user.click(screen.getByRole("button", { name: "Повторить" }));
    expect(await screen.findByText(MATERIAL.title)).toBeInTheDocument();
    await user.keyboard("{Escape}");
    expect(await screen.findByRole("button", { name: "Уведомления, новых нет" })).toBeInTheDocument();
    expect(calls.find((one) => one.url.pathname === "/api/notifications/seen")?.body).toEqual({ ids: [5, 4] });
  });

  it("первая загрузка не удалась: сбой не выдаёт себя за пустой список", async () => {
    const { server } = serveNotices([ISSUE]);
    server.refusal = 500;
    render(<App />);
    await open();
    expect(await screen.findByText("Не удалось загрузить уведомления")).toBeInTheDocument();
    expect(screen.queryByText("Уведомлений пока нет")).toBeNull();
  });

  it("сессия кончилась: опрос об этом молчит, на вход ведёт нажатие на колокольчик", async () => {
    const { server, calls } = serveNotices([ISSUE]);
    render(<App />);
    await screen.findByRole("button", { name: "Уведомления, ждут внимания 1" });
    server.refusal = 401;
    const asked = calls.length;
    comeBack();
    await waitFor(() => expect(calls.slice(asked).some((one) => one.url.pathname === "/api/notifications")).toBe(true));
    await act(async () => undefined);
    expect(screen.getByRole("button", { name: "Уведомления, ждут внимания 1" })).toBeInTheDocument();
    await openList(userEvent.setup());
    expect(await screen.findByRole("heading", { name: "Вход на платформу" })).toBeInTheDocument();
  });

  it("разметка в названии выводится текстом", async () => {
    const evil = { ...MATERIAL, title: "<b>Ваш</b> материал", text: "«<img src=x onerror=alert(1)> станок»." };
    serveNotices([evil]);
    render(<App />);
    const { panel } = await open();
    expect(within(panel).getByText("«<img src=x onerror=alert(1)> станок».")).toBeInTheDocument();
    expect(panel.querySelector("img, .ntTitle b")).toBeNull();
  });

  it("каждая кнопка открывает раздел сразу в нужном месте, без перезагрузки", async () => {
    serveNotices(ALL);
    render(<App />);
    const user = userEvent.setup();
    async function follow(title: string, button: string) {
      await open(user);
      await user.click(within(screen.getByText(title).closest("li")!).getByRole("button", { name: button }));
      await closed();
    }
    await follow(SOURCES.title, "Открыть источники");
    expect(await screen.findByText("Обзор промысла")).toBeInTheDocument();
    expect(screen.getByLabelText("Проблема")).toHaveDisplayValue("Тревога сторожа");
    await follow(ISSUE.title, "Открыть выпуск");
    expect(await screen.findByText(/Выпуск за ноябрь 2026 в архиве/)).toBeInTheDocument();
    await follow(MATERIAL.title, "Открыть материал");
    expect(within(await screen.findByRole("region", { name: "Выбранный материал" })).getByRole("heading", { name: "Испытание насоса на промысле" })).toBeInTheDocument();
    await follow(DECIDE.title, "Решить");
    expect(await screen.findByRole("heading", { name: "Обратная связь" })).toBeInTheDocument();
    await follow(CLOSE.title, "Открыть ленту");
    expect(await screen.findByRole("heading", { name: "Технологический радар" })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByLabelText("Месяц")).toHaveValue("2026-12"));
    expect(window.location.search).toBe("?screen=signal-radar&month=2026-12");
  });

  it("раздел, который уже открыт, показывается заново с местом из уведомления", async () => {
    serveNotices([CLOSE]);
    window.history.replaceState(null, "", "/?screen=signal-radar");
    render(<App />);
    await waitFor(() => expect(screen.getByLabelText("Месяц")).toHaveValue("2027-01"));
    const { user } = await open();
    await user.click(screen.getByRole("button", { name: "Открыть ленту" }));
    await waitFor(() => expect(screen.getByLabelText("Месяц")).toHaveValue("2026-12"));
    later(520);
    // Человек ушёл в меню и вернулся: раздел открывается как обычно.
    await user.click(screen.getAllByRole("button", { name: "Бизнес-лента" })[0]);
    await waitFor(() => expect(screen.getByLabelText("Месяц")).toHaveValue("2027-01"));
  });
});
