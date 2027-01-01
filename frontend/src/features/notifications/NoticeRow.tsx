import { useId } from "react";
import { ScreenIcon } from "../../app/icons";
import { screenLabel, type ScreenId } from "../../app/screens";
import type { Notice } from "../../api/notifications";
import { Icon } from "../feedbackJournal/icons";

// Строка списка уведомлений: о каком разделе и когда, заголовок, что случилось и кнопка. Тексты с сервера выводятся текстом.

// Раздел, о котором уведомление: значок и имя те же, что в меню.
const PLACE: Record<Notice["kind"], ScreenId> = {
  close: "digest", issue: "digest", decide: "feedback-journal", material: "colleague-materials", sources: "sources",
};

const DAY = 86_400_000;
// Моменты приходят по Москве, день берётся из самой записи: пояс устройства его не сдвигает.
const dayOf = (iso: string) => Date.parse(`${iso.slice(0, 10)}T00:00:00Z`);

function when(at: string, now: string): string {
  const ago = Math.round((dayOf(now) - dayOf(at)) / DAY);
  if (ago === 0) return `сегодня, ${at.slice(11, 16)}`;
  if (ago === 1) return "вчера";
  return new Date(dayOf(at)).toLocaleDateString("ru-RU", { day: "numeric", month: "long", timeZone: "UTC" });
}

export function NoticeRow({ notice, now, phone, grouped, onGo, onRemove }: {
  notice: Notice;
  now: string;
  phone: boolean;
  // Список разбит на части со своими заголовками: заголовок строки на уровень ниже.
  grouped: boolean;
  onGo: (url: string) => void;
  onRemove: () => void;
}) {
  const place = PLACE[notice.kind];
  // У нескольких материалов заголовки и кнопки одинаковы: на слух строки различает текст.
  const textId = useId();
  const Title = grouped ? "h4" : "h3";
  const action = notice.action && (!phone || notice.action.phone) ? notice.action : null;
  const text = notice.action && !action ? `${notice.text} Раздел «${screenLabel(place)}» открывается на компьютере.`.trim() : notice.text;
  return (
    <li className={`ntRow ntRow-${notice.state}`} data-kind={notice.kind}>
      <div className="ntTop">
        <span className="ntPlaceIcon">
          <ScreenIcon screenId={place} />
          {notice.state === "due" || notice.state === "new" ? <span className="ntDot" /> : null}
        </span>
        <span className="ntPlace">{screenLabel(place)}</span>
        {/* У дела со сроком важнее, сколько осталось, у остального когда это было. */}
        {notice.left ? <span className="ntLeft">{notice.left}</span> : <time dateTime={notice.at}>{when(notice.at, now)}</time>}
        <button type="button" className="ntIconButton ntRemove" aria-label={`Убрать уведомление «${notice.title}»`}
          aria-describedby={textId} title="Убрать" onClick={onRemove}>
          <Icon name="cross" size={16} />
        </button>
      </div>
      <Title className="ntTitle">{notice.state === "new" ? <span className="srOnly">Новое. </span> : null}{notice.title}</Title>
      {notice.lines.length ? (
        <dl className="ntTable">
          {notice.lines.map((line) => <div key={line.name}><dt>{line.name}</dt><dd>{line.state}</dd></div>)}
        </dl>
      ) : null}
      <div className="ntBottom">
        <p id={textId}>{text}</p>
        {action ? (
          <button type="button" className={`${notice.state === "due" ? "primaryButton" : "ghostButton"} compactButton`}
            aria-describedby={textId} onClick={() => onGo(action.url)}>
            {action.label}
          </button>
        ) : null}
      </div>
    </li>
  );
}
