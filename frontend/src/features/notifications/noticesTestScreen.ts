import { act, screen, waitFor } from "@testing-library/react";
import userEvent, { type UserEvent } from "@testing-library/user-event";
import { expect, vi } from "vitest";

// Общее для проверок колокольчика на экране: строки и сервер, часы двойного нажатия, открытие списка.

export * from "./noticesTestServer";

let shift = 0;

// Полсекунды, за которые повтор в том же месте гасится, проверки не ждут, а проматывают. Все нажатия user.click приходят в
// одно место, начало экрана; нажать в другом помогает pressAt.
export function later(ms: number) {
  shift += ms;
}

export function prepareNotices() {
  shift = 0;
  const real = performance.now.bind(performance);
  vi.spyOn(performance, "now").mockImplementation(() => real() + shift);
  window.scrollTo = vi.fn() as never;
  Element.prototype.scrollIntoView = vi.fn();
  Object.defineProperty(window.URL, "createObjectURL", { configurable: true, value: () => "blob:test" });
  Object.defineProperty(window.URL, "revokeObjectURL", { configurable: true, value: () => undefined });
  window.history.replaceState(null, "", "/");
}

export function cleanNotices() {
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
}

export const findBell = () => screen.findByRole("button", { name: /^Уведомления, / });

export async function openList(user: UserEvent) {
  later(520);
  await user.click(await findBell());
  later(520);
}

export const pressAt = (user: UserEvent, target: Element, x: number, y: number) =>
  user.pointer([{ keys: "[MouseLeft]", target, coords: { clientX: x, clientY: y } }]);

// Заголовки строк списка, как их видно.
export const titles = () => [...document.querySelectorAll("li .ntTitle")].map((one) => one.textContent?.replace("Новое. ", ""));

// Задержанный ответ сервера: open отпускает его.
export function gate() {
  let open: () => void = () => undefined;
  const wait = new Promise<void>((done) => { open = done; });
  return { wait, open };
}

// Человек вернулся на вкладку: экран сразу спрашивает список.
export const comeBack = () => act(() => { document.dispatchEvent(new Event("visibilitychange")); });

// Список на сайте: область справа, в кабинете это окно во весь экран.
export const siteList = () => screen.findByRole("region", { name: "Уведомления" });
export const siteClosed = () => waitFor(() => expect(screen.queryByRole("region", { name: "Уведомления" })).toBeNull());

export async function openSite(user = userEvent.setup()) {
  await openList(user);
  return { user, panel: await siteList() };
}
