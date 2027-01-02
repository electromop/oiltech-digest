import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { App } from "../../app/App";
import { screenWidth } from "../../app/appTestServer";
import { ALL, cleanNotices, comeBack, findBell, gate, ISSUE, later, MATERIAL, openSite as open, prepareNotices,
  pressAt, serveNotices, siteClosed as closed, siteList as list, SOURCES, titles } from "./noticesTestScreen";

// Нажатия в списке колокольчика: «Убрать», «Вернуть» и «Очистить список» действуют сразу, отказ сервера их откатывает,
// повтор в том же месте за полсекунды гасится.

beforeEach(() => {
  prepareNotices();
  screenWidth(false);
});
afterEach(cleanNotices);

describe("нажатия в списке", () => {
  it("«Убрать» и «Вернуть» возвращают прежний список, и по одной строке, и после «Очистить список»", async () => {
    serveNotices(ALL);
    render(<App />);
    const { user } = await open();
    const all = titles();
    await user.click(screen.getByRole("button", { name: `Убрать уведомление «${MATERIAL.title}»` }));
    await waitFor(() => expect(titles()).toHaveLength(4));
    // Фокус на соседней строке, а не в никуда.
    await waitFor(() => expect(screen.getByRole("button", { name: `Убрать уведомление «${ISSUE.title}»` })).toHaveFocus());
    later(520);
    await user.click(screen.getByRole("button", { name: `Убрать уведомление «${ISSUE.title}»` }));
    await waitFor(() => expect(titles()).toHaveLength(3));
    // «Вернуть» в другом месте экрана и отвечает сразу после «Убрать».
    await pressAt(user, screen.getByRole("button", { name: "Вернуть" }), 300, 800);
    await waitFor(() => expect(titles()).toHaveLength(4));
    later(520);
    await user.click(screen.getByRole("button", { name: "Вернуть" }));
    await waitFor(() => expect(titles()).toEqual(all));
    expect(screen.queryByRole("button", { name: "Вернуть" })).toBeNull();

    later(520);
    await user.click(screen.getByRole("button", { name: "Очистить список" }));
    expect(await screen.findByText("Список пуст")).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Уведомления, новых нет" })).toBeInTheDocument();
    later(520);
    await user.click(screen.getByRole("button", { name: "Вернуть" }));
    await waitFor(() => expect(titles()).toEqual(all));
    expect(await screen.findByRole("button", { name: "Уведомления, ждут внимания 5" })).toBeInTheDocument();
  });

  it("диктор слышит, что уведомление убрано: место для его слов стоит в списке заранее", async () => {
    serveNotices(ALL);
    render(<App />);
    const { user, panel } = await open();
    const said = panel.querySelector('[role="status"]');
    expect(said).toBeEmptyDOMElement();
    await user.click(screen.getByRole("button", { name: `Убрать уведомление «${SOURCES.title}»` }));
    await waitFor(() => expect(said).toHaveTextContent("Уведомление убрано"));
    later(520);
    await user.click(screen.getByRole("button", { name: "Очистить список" }));
    await waitFor(() => expect(said).toHaveTextContent("Список очищен"));
  });

  it("Safari не ставит фокус на нажатую кнопку: после «Убрать» он всё равно на соседней строке", async () => {
    serveNotices(ALL);
    render(<App />);
    await open();
    fireEvent.click(screen.getByRole("button", { name: `Убрать уведомление «${MATERIAL.title}»` }));
    await waitFor(() => expect(screen.getByRole("button", { name: `Убрать уведомление «${ISSUE.title}»` })).toHaveFocus());
  });

  it("двойное нажатие открывает список один раз: он не закрыт, ничего не стёрто и не погасло", async () => {
    const { calls } = serveNotices(ALL);
    render(<App />);
    const user = userEvent.setup();
    await user.dblClick(await findBell());
    expect(await list()).toBeInTheDocument();
    expect(titles()).toHaveLength(5);
    expect(calls.filter((one) => one.method === "POST" && one.url.pathname.startsWith("/api/notifications"))).toEqual([]);
  });

  it("«Убрать» и «Вернуть» действуют сразу, не дожидаясь ответа; сервер отказал, и строка на месте", async () => {
    const { server } = serveNotices([ISSUE, MATERIAL]);
    render(<App />);
    const { user } = await open();
    const first = gate();
    server.actGate = first.wait;
    await user.click(screen.getByRole("button", { name: `Убрать уведомление «${MATERIAL.title}»` }));
    expect(titles()).toEqual([ISSUE.title]);
    later(520);
    await user.click(screen.getByRole("button", { name: "Вернуть" }));
    expect(titles()).toHaveLength(2);
    await act(async () => first.open());

    const second = gate();
    server.actGate = second.wait;
    later(520);
    await user.click(screen.getByRole("button", { name: `Убрать уведомление «${ISSUE.title}»` }));
    expect(titles()).toEqual([MATERIAL.title]);
    expect(screen.getByRole("button", { name: "Уведомления, ждут внимания 1" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Вернуть" })).toBeInTheDocument();
    server.refusal = 500;
    await act(async () => second.open());
    await waitFor(() => expect(titles()).toEqual([ISSUE.title, MATERIAL.title]));
    expect(screen.getByRole("button", { name: "Уведомления, ждут внимания 2" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Вернуть" })).toBeNull();
  });

  it("двойное нажатие на «Убрать» не трогает строку, которая встала на место убранной", async () => {
    serveNotices(ALL);
    render(<App />);
    const { user } = await open();
    await user.click(screen.getByRole("button", { name: `Убрать уведомление «${SOURCES.title}»` }));
    expect(titles()).toHaveLength(4);
    await user.click(screen.getByRole("button", { name: `Убрать уведомление «${MATERIAL.title}»` }));
    expect(titles()).toHaveLength(4);
    later(520);
    await user.click(screen.getByRole("button", { name: `Убрать уведомление «${MATERIAL.title}»` }));
    expect(titles()).toHaveLength(3);
  });

  it("второе нажатие не проходит сквозь исчезнувшее «Вернуть» и закрытый список, а в другом месте проходит", async () => {
    serveNotices(ALL);
    render(<App />);
    const { user } = await open();
    await user.click(screen.getByRole("button", { name: `Убрать уведомление «${SOURCES.title}»` }));
    later(520);
    await user.click(screen.getByRole("button", { name: "Вернуть" }));
    await user.click(screen.getByRole("button", { name: ISSUE.action!.label }));
    expect(await list()).toBeInTheDocument();

    later(520);
    await user.click(screen.getByRole("button", { name: "Закрыть уведомления" }));
    await closed();
    const menu = within(screen.getByRole("complementary", { name: "Разделы" }));
    await user.click(menu.getByRole("button", { name: "Источники" }));
    expect(screen.queryByRole("heading", { name: "Источники", level: 1 })).toBeNull();
    await pressAt(user, menu.getByRole("button", { name: "Источники" }), 100, 400);
    expect(await screen.findByRole("heading", { name: "Источники", level: 1 })).toBeInTheDocument();
  });

  it("убрать не вышло: строка на месте, об этом сказано", async () => {
    const { server } = serveNotices([ISSUE]);
    render(<App />);
    const { user } = await open();
    server.refusal = 500;
    await user.click(screen.getByRole("button", { name: `Убрать уведомление «${ISSUE.title}»` }));
    expect(await screen.findByText("Не вышло. Проверьте связь и попробуйте ещё раз")).toBeInTheDocument();
    expect(titles()).toEqual([ISSUE.title]);
    expect(screen.queryByRole("button", { name: "Вернуть" })).toBeNull();
  });

  it("поздний ответ не возвращает убранное: опрос ушёл раньше нажатия, а пришёл после", async () => {
    const { server } = serveNotices([ISSUE, MATERIAL]);
    render(<App />);
    const { user } = await open();
    const poll = gate();
    server.listGate = poll.wait;
    comeBack();
    await user.click(screen.getByRole("button", { name: `Убрать уведомление «${ISSUE.title}»` }));
    await waitFor(() => expect(titles()).toEqual([MATERIAL.title]));
    await act(async () => poll.open());
    expect(titles()).toEqual([MATERIAL.title]);
  });

  it("пока нажатие в пути, список не спрашивают: прежний ответ пришёл бы после нового", async () => {
    const { server } = serveNotices([ISSUE, MATERIAL]);
    render(<App />);
    const { user } = await open();
    const [press, poll] = [gate(), gate()];
    server.actGate = press.wait;
    await user.click(screen.getByRole("button", { name: `Убрать уведомление «${ISSUE.title}»` }));
    server.listGate = poll.wait;
    comeBack();
    press.open();
    await waitFor(() => expect(titles()).toEqual([MATERIAL.title]));
    await act(async () => poll.open());
    expect(titles()).toEqual([MATERIAL.title]);
  });
});
