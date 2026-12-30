import { describe, expect, it } from "vitest";
import { fullRange, longRange, monthTitle, shortRange, untilStart, when } from "./dates";
import { event } from "./eventFixtures";

const on = (starts_on: string | null, ends_on: string | null, month: string | null = null) => event(1, { starts_on, ends_on, month });

describe("даты мероприятия всегда с месяцем", () => {
  it("внутри месяца, через границу месяца и года, один день", () => {
    expect(fullRange(on("2027-04-12", "2027-04-15"))).toBe("12-15 апреля 2027");
    expect(fullRange(on("2027-03-30", "2027-04-02"))).toBe("30 марта - 2 апреля 2027");
    expect(fullRange(on("2027-12-30", "2028-01-02"))).toBe("30 декабря 2027 - 2 января 2028");
    expect(fullRange(on("2027-10-28", "2027-10-28"))).toBe("28 октября 2027");
    expect(shortRange(on("2027-04-12", "2027-04-15"))).toBe("12-15 апр");
    expect(shortRange(on("2027-03-30", "2027-04-02"))).toBe("30 мар - 2 апр");
    expect(longRange(on("2027-09-06", "2027-09-09"))).toBe("6-9 сентября");
    expect(when(on("2027-08-31", "2027-09-03"))).toBe("31 авг - 3 сен");
  });

  it("известен только месяц или не объявлено ничего", () => {
    expect(fullRange(on(null, null, "2027-09"))).toBe("Сентябрь 2027, числа не названы");
    expect(longRange(on(null, null, "2027-09"))).toBe("сентябрь, числа не названы");
    expect(shortRange(on(null, null))).toBe("без даты");
    expect(longRange(on(null, null))).toBe("дата не объявлена");
    expect(monthTitle("2027-09")).toBe("Сентябрь");
  });

  it("сколько осталось считается от дня раздела", () => {
    expect(untilStart(on("2027-04-12", "2027-04-15"), "2026-12-30")).toBe("через 103 дня");
    expect(untilStart(on("2027-04-12", "2027-04-15"), "2027-04-11")).toBe("завтра");
    expect(untilStart(on("2027-04-12", "2027-04-15"), "2027-04-14")).toBe("идёт сейчас");
    expect(untilStart(on(null, null), "2026-12-30")).toBe("");
  });
});
