import { useEffect, useId, useState } from "react";
import { Dialog } from "./Dialog";

// Подтверждение окном платформы, а не окном браузера: askConfirm(текст) ждёт ответа человека. Окно одно на приложение
// (ConfirmHost рядом с уведомлениями в App); без него (экран отдельно, в тестах) запасное окно браузера.

// Заголовок называет действие («Отвязать Telegram?»), кнопка тоже глаголом («Отвязать»): окно понятно без текста.
export type ConfirmWording = { title: string; confirm: string };

type Request = ConfirmWording & { message: string; resolve: (ok: boolean) => void };

let show: ((request: Request) => void) | null = null;

export function askConfirm(message: string, wording: ConfirmWording): Promise<boolean> {
  if (!show) return Promise.resolve(window.confirm(message));
  const open = show;
  return new Promise((resolve) => open({ message, ...wording, resolve }));
}

export function ConfirmHost() {
  const [request, setRequest] = useState<Request | null>(null);
  const textId = useId();
  useEffect(() => {
    show = (next) => setRequest((current) => {
      current?.resolve(false);
      return next;
    });
    return () => {
      show = null;
    };
  }, []);

  function close(ok: boolean) {
    request?.resolve(ok);
    setRequest(null);
  }

  return (
    <Dialog open={request !== null} title={request?.title ?? ""} describedBy={textId} onClose={() => close(false)}>
      <div className="dialogBody">
        <p id={textId}>{request?.message}</p>
        <div className="dialogActions">
          <button type="button" className="ghostButton" onClick={() => close(false)}>Отмена</button>
          <button type="button" className="primaryButton" onClick={() => close(true)}>{request?.confirm}</button>
        </div>
      </div>
    </Dialog>
  );
}
