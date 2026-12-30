import { useState, type ReactNode } from "react";
import type { IndustryEvent } from "../../api/industryEvents";
import { openInTelegram } from "../../telegram/webApp";
import { Dialog } from "../shared/Dialog";
import { daysBetween, fullDay, fullRange } from "./dates";
import { Icon } from "./icons";
import { host, letterWays, telegramLink } from "./links";
import { address, count, UNSET } from "./model";

// Запись на мероприятие: форма организатора, письмо себе или сообщение в Telegram, файл для календаря. Отметка «Я собираюсь»
// кладёт мероприятие в «Мои», сама собой она не ставится: открыть форму ещё не значит поехать.

type Props = {
  today: string;
  // Почта учётки, на неё письмо себе. null в кабинете: ссылка на почту внутри Telegram не открывается, там сообщение.
  email: string | null;
  onMark: (e: IndustryEvent, on: boolean) => Promise<void>;
  // Файл для календаря: на сайте ссылка, в кабинете кнопка; без дат его нет.
  calendar: (e: IndustryEvent, look: { className: string; children: ReactNode }) => ReactNode;
};

// Окно на странице всегда, открыто при выбранном мероприятии: так браузер возвращает фокус на кнопку, с которой его открыли.
export function Signup({ e, onClose, ...props }: Props & { e: IndustryEvent | undefined; onClose: () => void }) {
  return (
    <Dialog open={Boolean(e)} title={e ? `Записаться на ${e.name}` : ""} onClose={onClose}>{e ? <Ways key={e.id} e={e} {...props} /> : null}</Dialog>
  );
}

function Ways({ e, today, email, onMark, calendar }: Props & { e: IndustryEvent }) {
  // Галочка встаёт сразу, а при отказе сервера возвращается: ответ приходит с задержкой.
  const [wanted, setWanted] = useState<boolean | null>(null);
  const [writing, setWriting] = useState(false);
  const left = e.starts_on ? daysBetween(today, e.starts_on) : 0;
  const about = (title: string, detail: string) => <span><b>{title}</b><small>{detail}</small></span>;

  async function mark(on: boolean) {
    if (wanted !== null) return;
    setWanted(on);
    await onMark(e, on);
    setWanted(null);
  }

  return (
    <div className="cvSignup">
      <dl>
        <div><dt>Даты</dt><dd>{fullRange(e)}{left > 0 ? `, через ${count(left, "день", "дня", "дней")}` : ""}</dd></div>
        <div><dt>Место</dt><dd>{address(e)}</dd></div>
        <div><dt>Организатор</dt><dd>{e.organizer ?? UNSET}</dd></div>
      </dl>
      <div className="cvGoBox">
        <a className="primaryButton cvGo" href={e.register ?? e.site} target="_blank" rel="noopener noreferrer">
          <Icon name="out" />{e.register ? "Открыть форму регистрации" : "Открыть сайт организатора"}</a>
        <p className="cvSoft">
          {e.register ? `Форма на сайте ${host(e.register)}, её заполняете вы.` : `Прямой страницы регистрации на ${host(e.site)} пока нет.`}
          {e.checked_on ? ` Сайт проверен ${fullDay(e.checked_on)}.` : ""}</p>
      </div>
      <div className="cvWays">
        {email === null ? (
          <button type="button" className="ghostButton" onClick={() => openInTelegram(telegramLink(e))}>
            <Icon name="send" size={20} />{about("Отправить в Telegram", "себе в «Избранное» или коллеге")}</button>
        ) : (
          <button type="button" className="ghostButton" aria-expanded={writing} onClick={() => setWriting(!writing)}>
            <Icon name="mail" size={20} />{about("Письмо себе", "откроется готовым в вашей почте")}<Icon name="down" size={20} /></button>
        )}
        {e.starts_on ? calendar(e, { className: "ghostButton", children: <><Icon name="calendar" size={20} />{about("В календарь", "для Outlook, Google и Apple")}</> }) : (
          <button type="button" className="ghostButton" disabled><Icon name="calendar" size={20} />{about("В календарь", "когда объявят даты")}</button>
        )}
        {writing && email !== null ? (
          <div className="cvLetter">
            <p>Письмо на {email} уже готово. Откройте его в своей почте и отправьте.</p>
            {letterWays(e, email).map(({ name, href }) => (
              <a key={name} className="ghostButton compactButton" href={href}
                {...(href.startsWith("https:") ? { target: "_blank", rel: "noopener noreferrer" } : {})}>{name}</a>
            ))}
          </div>
        ) : null}
      </div>
      <label className="cvPlan">
        <input type="checkbox" checked={wanted ?? e.planned} aria-busy={wanted !== null} onChange={(event) => void mark(event.target.checked)} />
        {about("Я собираюсь", "мероприятие появится в разделе «Мои»")}
      </label>
    </div>
  );
}
