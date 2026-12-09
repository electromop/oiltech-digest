import { useEffect, useRef, useState, type FormEvent } from "react";
import { ApiError } from "../api/client";
import { createLinkCode } from "../api/cabinet";
import type { LinkCode } from "../api/cabinet";
import { PasswordField } from "../features/shared/PasswordField";

// Связка Telegram на сайте: вошедшая учётка получает одноразовый код и ссылку в Telegram на 10 минут. На телефоне
// ссылка открывает кабинет в Telegram и связывает сама; на компьютере код вводится в кабинете Telegram. Ссылку и код
// не пересылать: по ним чужой Telegram получит вход в учётку. Вход на сайт был давно: сервер просит пароль ещё раз
// (чужой открытый браузер не даёт бессрочного входа из Telegram).

type Props = {
  onDone: () => void;
  showToast: (text: string, tone?: "default" | "error") => void;
};

export function TelegramLinkPanel({ onDone, showToast }: Props) {
  const [code, setCode] = useState<LinkCode | null>(null);
  const [left, setLeft] = useState(0);
  const [busy, setBusy] = useState(false);
  // Сервер попросил пароль ещё раз: его текст и введённый пароль.
  const [passwordNote, setPasswordNote] = useState<string | null>(null);
  const [password, setPassword] = useState("");
  const formRef = useRef<HTMLFormElement>(null);

  useEffect(() => {
    if (passwordNote) formRef.current?.querySelector("input")?.focus();
  }, [passwordNote]);

  useEffect(() => {
    if (!code) return undefined;
    const until = Date.now() + code.expires_in * 1000;
    const tick = () => setLeft(Math.max(0, Math.round((until - Date.now()) / 1000)));
    tick();
    const timer = window.setInterval(tick, 1000);
    return () => window.clearInterval(timer);
  }, [code]);

  async function issue(withPassword?: string) {
    setBusy(true);
    try {
      setCode(await createLinkCode(withPassword));
      setPasswordNote(null);
      setPassword("");
    } catch (error) {
      if (error instanceof ApiError && error.status === 428) setPasswordNote(error.message);
      else showToast(error instanceof Error ? error.message : "Не удалось получить код связки", "error");
    } finally {
      setBusy(false);
    }
  }

  function submitPassword(event: FormEvent) {
    event.preventDefault();
    if (password && !busy) void issue(password);
  }

  if ((!code || left === 0) && passwordNote) {
    return (
      <form ref={formRef} noValidate onSubmit={submitPassword}>
        <p>{passwordNote}</p>
        <PasswordField id="telegram-link-password" label="Пароль" name="password" value={password}
          onChange={setPassword} autoComplete="current-password" />
        <div className="authActions">
          <button type="submit" className="primaryButton" disabled={busy || !password}>
            {busy ? "Проверяем…" : "Получить код"}
          </button>
          <button type="button" className="ghostButton" disabled={busy}
            onClick={() => { setPasswordNote(null); setPassword(""); }}>
            Отмена
          </button>
        </div>
      </form>
    );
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
        Код действует ещё <span className="cabinetCountdown">{minutes}:{seconds}</span>. Никому его не пересылайте: по нему чужой Telegram получит вход в вашу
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
