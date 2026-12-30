import { describe, expect, it } from "vitest";
import { cardUrl, host, letterWays, telegramLink } from "./links";
import { event, SIGNALS } from "./eventFixtures";

const expo = event(3, { name: "Буровая неделя 2027" });

describe("ссылки мероприятия", () => {
  it("письмо себе с датами, местом и страницей регистрации, на адрес учётки", () => {
    const letter = letterWays(expo, "anna+oil@example.test").find((way) => way.name === "Почтовая программа")!.href;
    expect(letter).toMatch(/^mailto:anna%2Boil@example\.test\?subject=/);
    expect(decodeURIComponent(letter)).toContain("?subject=Буровая неделя 2027, 12-15 апреля 2027&body=");
    expect(decodeURIComponent(letter)).toContain("Москва, Россия, Павильон 2");
    expect(decodeURIComponent(letter)).toContain("Регистрация https://expo.example/ticket");
  });

  it("Gmail, Яндекс Почта и Mail.ru получают то же письмо, что и почтовая программа", () => {
    const ways = letterWays(expo, "anna@example.test");
    const letter = ways.find((way) => way.name === "Почтовая программа")!.href;
    const services = ways.filter((way) => way.href !== letter).map(({ name, href }) => {
      const url = new URL(href);
      return [name, url.origin + url.pathname, url.searchParams.get("mailto") ?? url.searchParams.get("url")];
    });
    expect(services).toEqual([
      ["Gmail", "https://mail.google.com/mail/", letter],
      ["Яндекс Почта", "https://mail.yandex.ru/compose", letter],
      ["Mail.ru", "https://e.mail.ru/compose", letter],
    ]);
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
