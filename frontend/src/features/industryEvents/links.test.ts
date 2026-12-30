import { describe, expect, it } from "vitest";
import { cardUrl, host, letterLink, telegramLink } from "./links";
import { event, SIGNALS } from "./eventFixtures";

const expo = event(3, { name: "Буровая неделя 2027" });

describe("ссылки мероприятия", () => {
  it("письмо себе с датами, местом и страницей регистрации", () => {
    const letter = decodeURIComponent(letterLink(expo));
    expect(letter).toMatch(/^mailto:\?subject=Буровая неделя 2027, 12-15 апреля 2027&body=/);
    expect(letter).toContain("Москва, Россия, Павильон 2");
    expect(letter).toContain("Регистрация https://expo.example/ticket");
  });

  it("сообщение в Telegram ведёт на регистрацию, а без неё на сайт", () => {
    const share = new URL(telegramLink(expo));
    expect(share.origin + share.pathname).toBe("https://t.me/share/url");
    expect(share.searchParams.get("url")).toBe("https://expo.example/ticket");
    expect(share.searchParams.get("text")).toContain("12-15 апреля 2027");
    expect(new URL(telegramLink({ ...expo, register: null })).searchParams.get("url")).toBe("https://expo.example/");
  });

  it("номер сигнала ведёт на карточку своей витрины", () => {
    expect(cardUrl(SIGNALS[0])).toBe("?screen=business-feed&q=%2320540");
    expect(cardUrl(SIGNALS[1])).toBe("?screen=signal-radar&q=%2320541");
  });

  it("имя сайта без www", () => {
    expect(host("https://www.expo.example/ru/")).toBe("expo.example");
  });
});
