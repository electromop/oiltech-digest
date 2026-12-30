import type { EventSignal, IndustryEvent } from "../../api/industryEvents";
import { fullRange } from "./dates";
import { address, UNSET } from "./model";

// Куда ведут ссылки мероприятия: письмо себе, сообщение в Telegram, карточка сигнала. Писем платформа не отправляет:
// письмо открывается готовым в почте человека.

function lines(e: IndustryEvent): string[] {
  return [e.name, fullRange(e), address(e), `Организатор ${e.organizer ?? UNSET}`, e.register ? `Регистрация ${e.register}` : "", `Сайт ${e.site}`]
    .filter(Boolean);
}

export const letterLink = (e: IndustryEvent) => (
  `mailto:?subject=${encodeURIComponent(`${e.name}, ${fullRange(e)}`)}&body=${encodeURIComponent(lines(e).join("\n"))}`);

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
