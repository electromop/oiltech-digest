import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { delta, formatHours, labelStep, niceTicks, plural } from "./analytics";
import { ColumnChart } from "./charts";
import { addDays, bucketLabel, bucketTitle, daysBetween, moscowToday, presetRange, rangeLabel } from "./period";

describe("дельта", () => {
  it("рост вдвое и больше: кратностью, со знаком «хорошо»", () => {
    expect(delta(756, 278, true)).toEqual({ text: "×2,7", tone: "good", arrow: "▲" });
  });

  it("для «меньше: лучше» падение хорошее, объём сбора только направлением", () => {
    expect(delta(0.7, 1.0, false)).toMatchObject({ text: "−30%", tone: "good", arrow: "▼" });
    expect(delta(4728, 6048, null)).toMatchObject({ text: "−22%", tone: "neutral" });
  });

  it("нет базы: нет дельты", () => {
    expect(delta(5, 0, true)).toBeNull();
    expect(delta(null, 5, true)).toBeNull();
  });
});

describe("оформление чисел", () => {
  it("деления оси круглые, у счёта целые", () => {
    expect(niceTicks(756)).toEqual([0, 200, 400, 600, 800]);
    expect(niceTicks(2, 4, true)).toEqual([0, 1, 2]);
    expect(niceTicks(7, 4, true)).toEqual([0, 2, 4, 6, 8]);
  });

  it("часы минутами, часами или днями; склонения по числу", () => {
    expect(formatHours(0.7)).toBe("42 мин");
    expect(formatHours(193.3)).toBe("8,1 дн");
    expect(plural(1, "действие", "действия", "действий")).toBe("1 действие");
    expect(plural(22, "действие", "действия", "действий")).toBe("22 действия");
    expect(plural(12, "действие", "действия", "действий")).toBe("12 действий");
    expect(plural(1133, "действие", "действия", "действий")).toBe("1\u00a0133 действия");
  });
});

describe("период", () => {
  it("«сегодня» по Москве, а не по поясу браузера", () => {
    expect(moscowToday(new Date("2026-12-12T22:30:00Z"))).toBe("2026-12-13");
    expect(moscowToday(new Date("2026-12-12T20:30:00Z"))).toBe("2026-12-12");
  });

  it("неделя и месяц: 7 и 30 дней по сегодня", () => {
    expect(presetRange("today", "2026-12-12")).toEqual({ since: "2026-12-12", until: "2026-12-12" });
    expect(presetRange("week", "2026-12-12")).toEqual({ since: "2026-12-06", until: "2026-12-12" });
    expect(presetRange("month", "2026-03-01")).toEqual({ since: "2026-01-31", until: "2026-03-01" });
    expect(daysBetween("2026-01-31", "2026-03-01")).toBe(30);
    expect(addDays("2026-12-31", 1)).toBe("2027-01-01");
  });

  it("подписи дат по-русски и без тире", () => {
    expect(rangeLabel("2026-12-12", "2026-12-12")).toBe("12 декабря 2026");
    expect(rangeLabel("2026-12-06", "2026-12-12")).toBe("с 6 по 12 декабря 2026");
    expect(rangeLabel("2026-11-29", "2026-12-05")).toBe("с 29 ноября по 5 декабря 2026");
    expect(rangeLabel("2025-12-15", "2026-01-12")).toBe("с 15 декабря 2025 по 12 января 2026");
  });

  it("интервалы ряда: коротко на оси, полностью в подсказке", () => {
    expect(bucketLabel("2026-12-12T09:00", "hour")).toBe("9:00");
    expect(bucketTitle("2026-12-12T09:00", "hour")).toBe("12 декабря, 9:00-10:00");
    expect(bucketLabel("2026-12-06T00:00", "day")).toBe("6 дек");
    expect(bucketTitle("2026-12-07T00:00", "week")).toBe("Неделя с 7 декабря 2026");
    expect(bucketLabel("2026-05-01T00:00", "month")).toBe("май");
    expect(bucketLabel("2027-01-01T00:00", "month")).toBe("янв 2027");
  });
});

describe("столбцы", () => {
  const categories = Array.from({ length: 30 }, (_, index) => {
    const key = `${addDays("2026-11-13", index)}T00:00`;
    return { key, label: bucketLabel(key, "day"), title: bucketTitle(key, "day") };
  });

  it("30 дней на узком графике: подписаны не все, последний день подписан, подписи не налезают", () => {
    expect(labelStep(30, 500)).toBe(4);
    const { container } = render(
      <ColumnChart title="Пришло сигналов по дням" categories={categories} format={(value) => String(value ?? 0)}
        series={[{ key: "a", label: "Лента", color: "red", values: categories.map((_, index) => index) }]} />,
    );
    const labels = Array.from(container.querySelectorAll("svg text")).map((node) => node.textContent);
    const days = labels.filter((text) => /\d+ (ноя|дек)$/.test(text ?? ""));
    expect(days.length).toBe(10);  // каждый третий день: подпись «12 дек» около 40 px, место на 10 подписей
    expect(days).toContain("12 дек");
  });

  it("с клавиатуры: фокус показывает последний интервал, стрелка влево предыдущий", () => {
    render(
      <ColumnChart title="Пришло сигналов по дням" categories={categories} format={(value) => String(value ?? 0)}
        series={[{ key: "a", label: "Лента", color: "red", values: categories.map((_, index) => index) }]} />,
    );
    const plot = screen.getByLabelText(/Пришло сигналов по дням\. Стрелки/);
    fireEvent.focus(plot);
    expect(screen.getByRole("status")).toHaveTextContent("12 декабря 2026");
    fireEvent.keyDown(plot, { key: "ArrowLeft" });
    expect(screen.getByRole("status")).toHaveTextContent("11 декабря 2026");
  });
});
