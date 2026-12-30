import type { EventSignal, IndustryEvent } from "../../api/industryEvents";
import { fullRange } from "./dates";
import { address, NO_ORGANIZER } from "./model";

// Куда ведут ссылки мероприятия: письмо себе, сообщение в Telegram, карточка сигнала. Писем платформа не отправляет:
// письмо открывается готовым в почте человека, отправляет он сам.

function lines(e: IndustryEvent): string[] {
  return [e.name, fullRange(e), address(e), `Организатор ${e.organizer ?? NO_ORGANIZER}`, e.register ? `Регистрация ${e.register}` : "", `Сайт ${e.site}`]
    .filter(Boolean);
}

// Почтовая программа настроена не у каждого, а без неё ссылка mailto молчит: ни окна, ни ошибки. Поэтому на выбор и почта
// в браузере, каждая служба принимает то же письмо параметром. Собаку в адресе mailto держит как есть (RFC 6068).
export function letterWays(e: IndustryEvent, to: string): { name: string; href: string }[] {
  const letter = `mailto:${encodeURIComponent(to).replace("%40", "@")}?subject=${encodeURIComponent(`${e.name}, ${fullRange(e)}`)}`
    + `&body=${encodeURIComponent(lines(e).join("\r\n"))}`;
  return [
    { name: "Gmail", href: `https://mail.google.com/mail/?extsrc=mailto&url=${encodeURIComponent(letter)}` },
    { name: "Яндекс Почта", href: `https://mail.yandex.ru/compose?mailto=${encodeURIComponent(letter)}` },
    { name: "Mail.ru", href: `https://e.mail.ru/compose?mailto=${encodeURIComponent(letter)}` },
    { name: "Почтовая программа", href: letter },
  ];
}

export const telegramLink = (e: IndustryEvent) => (
  `https://t.me/share/url?url=${encodeURIComponent(e.register ?? e.site)}&text=${encodeURIComponent(lines(e).slice(0, 4).join("\n"))}`);

export const cardUrl = (signal: Pick<EventSignal, "id" | "showcase">) => (
  `?screen=${signal.showcase === "business" ? "business-feed" : "signal-radar"}&q=${encodeURIComponent(`#${signal.id}`)}`);

export function host(url: string): string {
  try {
    return new URL(url).host.replace(/^www\./, "");
  } catch {
    return url;
  }
}
