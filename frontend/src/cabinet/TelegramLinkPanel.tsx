import { useEffect, useState } from "react";
import { createLinkCode } from "../api/cabinet";
import type { LinkCode } from "../api/cabinet";

// Связка Telegram на сайте: вошедшая учётка получает одноразовый код и ссылку в Telegram на 10 минут. На телефоне
// ссылка открывает кабинет в Telegram и связывает сама; на компьютере код вводится в кабинете Telegram. Ссылку и код
// не пересылать: по ним чужой Telegram получит вход в учётку.

type Props = {
  onDone: () => void;
  showToast: (text: string, tone?: "default" | "error") => void;
};

export function TelegramLinkPanel({ onDone, showToast }: Props) {
  const [code, setCode] = useState<LinkCode | null>(null);
  const [left, setLeft] = useState(0);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!code) return undefined;
    const until = Date.now() + code.expires_in * 1000;
    const tick = () => setLeft(Math.max(0, Math.round((until - Date.now()) / 1000)));
    tick();
    const timer = window.setInterval(tick, 1000);
    return () => window.clearInterval(timer);
  }, [code]);

  async function issue() {
    setBusy(true);
    try {
      setCode(await createLinkCode());
    } catch (error) {
      showToast(error instanceof Error ? error.message : "Не удалось получить код связки", "error");
    } finally {
      setBusy(false);
    }
  }

  if (!code || left === 0) {
    return (
      <>
        <p>
          {code
            ? "Код истёк. Получите новый."
            : "Не связан. Кабинет в Telegram откроется после связки: получите код и откройте его в Telegram."}
        </p>
        <button type="button" className="primaryButton" disabled={busy} onClick={() => void issue()}>
          {busy ? "Получаем код…" : "Связать Telegram"}
        </button>
      </>
    );
  }

  const minutes = Math.floor(left / 60);
  const seconds = String(left % 60).padStart(2, "0");
  return (
    <>
      <p>
        Код действует ещё {minutes}:{seconds}. Никому его не пересылайте: по нему чужой Telegram получит вход в вашу
        учётку.
      </p>
      <p className="cabinetLinkCode" aria-label={`Код связки: ${code.code.split("").join(" ")}`}>{code.code}</p>
      {code.link ? (
        <a className="primaryButton cabinetLinkOpen" href={code.link}>Открыть в Telegram</a>
      ) : null}
      <p className="metaText">
        На телефоне нажмите «Открыть в Telegram». На компьютере откройте бота в Telegram, нажмите «Кабинет» и введите код.
      </p>
      <button type="button" className="ghostButton" onClick={onDone}>Готово, проверить</button>
    </>
  );
}
