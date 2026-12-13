import { useState } from "react";
import { askWriteAccess, botMayWrite, haptic, inTelegram, openInTelegram } from "../telegram/webApp";
import { zoneOffset } from "./deviceTimezone";

// «Профиль» связанной учётки: часовой пояс устройства и тихие часы бота, разрешение боту писать в личный чат (туда
// приходят копии уведомлений) и заявка в закрытый канал сигналов (бот одобряет её связанному номеру).

type Props = {
  timezone?: string | null;
  botUsername: string | null;
  channelUrl: string | null;
  showToast: (text: string, tone?: "default" | "error") => void;
};

export function TelegramExtras({ timezone, botUsername, channelUrl, showToast }: Props) {
  const telegram = inTelegram();
  const [mayWrite, setMayWrite] = useState(() => botMayWrite());
  const zone = timezone || "Europe/Moscow";
  const offset = zoneOffset(zone);

  async function allow() {
    if (await askWriteAccess()) {
      haptic.success();
      setMayWrite(true);
      showToast("Бот сможет писать вам в личный чат");
    } else {
      showToast("Без разрешения копии уведомлений в личный чат не придут", "error");
    }
  }

  let writing = null;
  if (telegram && mayWrite) {
    writing = <p>Бот может писать вам в личный чат: копии уведомлений приходят туда.</p>;
  } else if (telegram) {
    writing = (
      <>
        <p>Итог по материалу и выход выпуска бот присылает и копией в личный чат. Для этого разрешите ему писать вам.</p>
        <button type="button" className="primaryButton" onClick={() => void allow()}>Разрешить боту писать</button>
      </>
    );
  } else {
    writing = (
      <>
        <p>Копии уведомлений бот присылает в личный чат, если вы открыли его в Telegram и нажали «Старт».</p>
        {botUsername ? (
          <a className="ghostButton" href={`https://t.me/${encodeURIComponent(botUsername)}`} target="_blank"
            rel="noopener noreferrer">Открыть бота</a>
        ) : null}
      </>
    );
  }

  return (
    <>
      <p className="metaText">
        Часовой пояс устройства: {zone}{offset ? ` (${offset})` : ""}. Уведомления бота с 22:00 до 08:00 по нему ждут утра.
      </p>
      {writing}
      {channelUrl ? (
        <>
          <p>Канал сигналов: сильные и полезные сигналы с кнопками оценки. Вступление по заявке, бот одобрит её сам.</p>
          {telegram ? (
            <button type="button" className="ghostButton" onClick={() => openInTelegram(channelUrl)}>
              Подать заявку в канал
            </button>
          ) : (
            <a className="ghostButton" href={channelUrl} target="_blank" rel="noopener noreferrer">Подать заявку в канал</a>
          )}
        </>
      ) : null}
    </>
  );
}
