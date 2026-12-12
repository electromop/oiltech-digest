import { useEffect, useRef, useState, type FormEvent } from "react";
import { telegramLink } from "../api/cabinet";
import type { CabinetSession, LinkConfirmation } from "../api/cabinet";
import { closeCabinet, haptic, openPlatform } from "../telegram/webApp";

// Кабинет в Telegram только для тех, кто уже есть на платформе. Несвязанный Telegram видит отказ и путь: войти на
// сайте платформы (нет учётки: сначала регистрация), в «Профиле» нажать «Связать Telegram». На телефоне ссылка из «Профиля»
// откроет кабинет и свяжет сама; на компьютере код из «Профиля» вводится здесь. Пароль в Telegram не вводится: ссылка на
// платформу с чужими данными запуска не привяжет чужой Telegram к учётке. Код (из ссылки или введённый) связку не ставит
// сам: экран называет учётку кода, и связывает только «Связать»: ссылку с кодом мог прислать чужой.

type Props = {
  initData: string;
  reason: string;
  // Подпись Telegram не принята (устарела, пустая): код не поможет, кабинет надо открыть заново.
  reopen: boolean;
  onLinked: (payload: CabinetSession) => void;
  showToast: (text: string, tone?: "default" | "error") => void;
  // Пришёл код из «Профиля» в ссылке: с какой учёткой будет связка.
  confirm?: LinkConfirmation;
  code?: string;
};

type Pending = { confirm: LinkConfirmation; code: string };

const NOT_LINKED = "Кабинет в Telegram открыт только участникам платформы.";

const CODE_PATTERN = /^[A-HJ-NP-Z2-9]{8}$/;

function cleanCode(value: string): string {
  return value.replace(/[\s-]/g, "").toUpperCase();
}

export function LinkScreen({ initData, reason, reopen, onLinked, showToast, confirm, code: launchCode }: Props) {
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [pending, setPending] = useState<Pending | null>(confirm && launchCode ? { confirm, code: launchCode } : null);
  const [declined, setDeclined] = useState(false);
  const questionRef = useRef<HTMLHeadingElement>(null);
  const ready = CODE_PATTERN.test(cleanCode(code));

  useEffect(() => {
    if (pending) questionRef.current?.focus();
  }, [pending]);

  function failed(error: unknown) {
    haptic.error();
    showToast(error instanceof Error ? error.message : "Не удалось связать Telegram с учёткой", "error");
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!ready || busy) return;
    setBusy(true);
    try {
      const response = await telegramLink(initData, cleanCode(code));
      if ("token" in response) onLinked(response);
      else if (response.confirm && response.code) setPending({ confirm: response.confirm, code: response.code });
    } catch (error) {
      failed(error);
    } finally {
      setBusy(false);
    }
  }

  async function approve() {
    if (!pending || busy) return;
    setBusy(true);
    try {
      const response = await telegramLink(initData, cleanCode(pending.code), true);
      if ("token" in response) {
        haptic.success();
        onLinked(response);
      }
    } catch (error) {
      failed(error);
    } finally {
      setBusy(false);
    }
  }

  if (pending) {
    const { account, telegram, materials } = pending.confirm;
    return (
      <main className="authCardReact cabinetLink">
        <div className="eyebrow">OilTech Digest</div>
        <h1 ref={questionRef} tabIndex={-1}>Связать Telegram с учёткой?</h1>
        <p>Telegram <strong>{telegram}</strong> будет связан с учёткой:</p>
        <p className="cabinetLinkAccount"><strong>{account}</strong></p>
        {materials > 0 ? (
          <p>Материалы, которые этот Telegram присылал боту ({materials}), перейдут к этой учётке.</p>
        ) : null}
        <p role="status">Связывайте только свою учётку: ссылку или код из раздела «Профиль» могли прислать чужие.</p>
        <div className="authActions">
          <button type="button" className="primaryButton" disabled={busy} onClick={() => void approve()}>
            {busy ? "Связываем…" : "Связать"}
          </button>
          <button type="button" className="ghostButton" disabled={busy}
            onClick={() => { setPending(null); setDeclined(true); setCode(""); }}>
            Не связывать
          </button>
        </div>
      </main>
    );
  }

  return (
    <main className="authCardReact cabinetLink">
      <div className="eyebrow">OilTech Digest</div>
      <h1>Кабинет в Telegram</h1>
      <p role="status">{declined || confirm ? NOT_LINKED : reason}</p>
      {reopen ? (
        <div className="authActions">
          <button type="button" className="primaryButton" onClick={closeCabinet}>Закрыть кабинет</button>
        </div>
      ) : (
        <>
          <ol className="cabinetLinkSteps">
            <li>Откройте платформу в браузере и войдите. Нет учётки: зарегистрируйтесь там же.</li>
            <li>В разделе «Профиль» нажмите «Связать Telegram».</li>
            <li>На телефоне нажмите «Открыть в Telegram». На компьютере введите код ниже.</li>
          </ol>
          <button type="button" className="ghostButton"
            onClick={() => openPlatform(`${window.location.origin}/?screen=mine`)}>
            Открыть платформу
          </button>
          <form noValidate onSubmit={(event) => void submit(event)}>
            <label className="field">
              <span>Код из «Профиля»</span>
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
