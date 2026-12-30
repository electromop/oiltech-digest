import { describe, expect, it } from "vitest";
import { answersFor, areaOf, frameOf, SHEETS, spot } from "./geo";
import { event } from "./eventFixtures";

const at = (city: string | null, point: [number, number] | null, country: string | null = "Россия") => event(1, { city, point, country });

describe("карты раздела", () => {
  it("на карте России 89 регионов, на карте мира Россия одна", () => {
    expect(new Set(SHEETS.ru.shapes.map((shape) => shape.name)).size).toBe(89);
    expect(SHEETS.world.shapes.filter((shape) => shape.name === "Россия")).toHaveLength(1);
    expect(SHEETS.world.shapes.length).toBeGreaterThan(170);
  });

  it.each([
    ["Геленджик", [38.07, 44.58], "Краснодарский край"], ["Тюмень", [65.53, 57.15], "Тюменская область"],
    ["Сургут", [73.42, 61.26], "Ханты-Мансийский АО"], ["Владивосток", [131.89, 43.11], "Приморский край"],
    ["Донецк", [37.8, 48.02], "Донецкая Народная Республика"], ["Калининград", [20.51, 54.71], "Калининградская область"],
    ["Москва", [37.62, 55.75], "Москва"], ["Санкт-Петербург", [30.31, 59.94], "Санкт-Петербург"],
  ] as [string, [number, number], string][])("%s стоит в своём регионе", (city, point, region) => {
    expect(areaOf(at(city, point))).toBe(region);
  });

  it("за границей область это страна", () => {
    expect(areaOf(at("Абу-Даби", [54.4, 24.45], "ОАЭ"))).toBe("ОАЭ");
  });

  it("города нет в справочнике: на карте мира точка в середине страны, на карте России точки нет", () => {
    expect(spot(at("Сахир", null, "Бахрейн"), "world")).not.toBeNull();
    expect(spot(at("Город Без Карты", null), "ru")).toBeNull();
    expect(areaOf(at("Город Без Карты", null))).toBe("");
    expect(spot(at(null, null, null), "world")).toBeNull();
  });

  it("Московская область отвечает и за Москву, но не наоборот", () => {
    expect(answersFor("Московская область", "Москва")).toBe(true);
    expect(answersFor("Москва", "Московская область")).toBe(false);
  });

  it("рамка области лежит внутри листа", () => {
    const box = frameOf("ru", "Тюменская область")!;
    expect(box.x0).toBeGreaterThan(0);
    expect(box.x1).toBeLessThan(SHEETS.ru.width);
    expect(box.y1).toBeLessThan(SHEETS.ru.height);
  });
});
