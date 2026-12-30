import { render } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { entriesOf } from "./entries";
import { material } from "./materialsTestSupport";
import { MaterialView } from "./MaterialView";

// Раскладка столбцов: тестовый браузер высот не считает, поэтому высота здесь по числу знаков, а сведения стоят справа.
beforeEach(() => {
  vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockImplementation(function (this: HTMLElement) { return this.textContent!.length; });
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
    const left = this.classList.contains("mlSide") ? 600 : 0;
    return { left, right: left + 500 } as DOMRect;
  });
});
afterEach(() => { vi.restoreAllMocks(); });

const actions = { isAdmin: false, onEdit: vi.fn(), onRemove: vi.fn(), onUnauthorized: vi.fn() };
const view = (description: string) => <MaterialView entry={entriesOf([material({ description })], [])[0]} actions={actions} />;
const sections = (column: string) => [...document.querySelectorAll(`${column} h3`)].map((one) => one.textContent);

it("описание поправили, пока материал открыт: столбцы раскладываются заново", () => {
  const { rerender } = render(view("Коротко."));
  expect(sections(".mlMain").length).toBeGreaterThan(0);
  expect(sections(".mlSide")).toContain("Что с ним сейчас");
  rerender(view("Длинное описание. ".repeat(30)));
  expect(sections(".mlMain")).toEqual([]);
  expect(sections(".mlSide")).toEqual(["Что с ним сейчас", "Почему «Отбор» взял", "Почему «Сильный сигнал»", "Компании"]);
});
