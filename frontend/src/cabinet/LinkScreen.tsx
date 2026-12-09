import { useState, type FormEvent } from "react";
import { telegramLink } from "../api/cabinet";
import type { CabinetSession } from "../api/cabinet";
import { closeCabinet, haptic, openPlatform } from "../telegram/webApp";

// Кабинет в Telegram только для тех, кто уже есть на платформе. Несвязанный Telegram видит отказ и путь: войти на
// сайте платформы (нет учётки: сначала регистрация), в «Моё» нажать «Связать Telegram». На телефоне ссылка из «Моё»
// откроет кабинет и свяжет сама; на компьютере код из «Моё» вводится здесь. Пароль в Telegram не вводится: ссылка на
// платформу с чужими данными запуска не привяжет чужой Telegram к учётке.

type Props = {
  initData: string;
  reason: string;
  // Подпись Telegram не принята (устарела, пустая): код не поможет, кабинет надо открыть заново.
  reopen: boolean;
  onLinked: (payload: CabinetSession) => void;
  showToast: (text: string, tone?: "default" | "error") => void;
};

const CODE_PATTERN = /^[A-HJ-NP-Z2-9]{8}$/;

function cleanCode(value: string): string {
  return value.replace(/[\s-]/g, "").toUpperCase();
}

export function LinkScreen({ initData, reason, reopen, onLinked, showToast }: Props) {
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const ready = CODE_PATTERN.test(cleanCode(code));

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!ready || busy) return;
    setBusy(true);
    try {
      const session = await telegramLink(initData, cleanCode(code));
      haptic.success();
      onLinked(session);
    } catch (error) {
      haptic.error();
      showToast(error instanceof Error ? error.message : "Не удалось связать Telegram с учёткой", "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="authCardReact cabinetLink">
      <div className="eyebrow">OilTech Digest</div>
      <h1>Кабинет в Telegram</h1>
      <p role="status">{reason}</p>
      {reopen ? (
        <div className="authActions">
          <button type="button" className="primaryButton" onClick={closeCabinet}>Закрыть кабинет</button>
        </div>
      ) : (
        <>
          <ol className="cabinetLinkSteps">
            <li>Откройте платформу в браузере и войдите. Нет учётки: зарегистрируйтесь там же.</li>
            <li>В разделе «Моё» нажмите «Связать Telegram».</li>
            <li>На телефоне нажмите «Открыть в Telegram». На компьютере введите код ниже.</li>
          </ol>
          <button type="button" className="ghostButton"
            onClick={() => openPlatform(`${window.location.origin}/?screen=mine`)}>
            Открыть платформу
          </button>
          <form noValidate onSubmit={(event) => void submit(event)}>
            <label className="field">
              <span>Код из «Моё»</span>
              <input value={code} onChange={(event) => setCode(event.target.value)} placeholder="ABCD-EFGH"
                autoComplete="one-time-code" autoCapitalize="characters" spellCheck={false} maxLength={12} />
            </label>
            <div className="authActions">
              <button type="submit" className="primaryButton" disabled={!ready || busy}>
                {busy ? "Связываем…" : "Связать"}
              </button>
            </div>
          </form>
        </>
      )}
    </main>
  );
}
