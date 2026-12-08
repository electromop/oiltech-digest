import { useState, type FormEvent } from "react";
import { register } from "../api/auth";
import { telegramAdmit, telegramLink } from "../api/cabinet";
import type { TelegramLinkResponse } from "../api/cabinet";
import { PasswordField } from "../features/shared/PasswordField";
import { MIN_PASSWORD_LENGTH, PASSWORD_HINT, registrationProblems, type RegistrationErrors } from "../features/shared/passwordRules";
import { haptic } from "../telegram/webApp";

// Связка Telegram с учёткой: один раз почтой и паролем платформы (лимиты попыток и код допуска как на сайте), дальше
// кабинет открывается без пароля. Учётки нет: регистрация здесь же, затем код допуска, и связка с ним.

type Linked = Extract<TelegramLinkResponse, { token: string }>;

type Props = {
  initData: string;
  reason?: string;
  registrationOpen: boolean;
  onLinked: (payload: Linked) => void;
  showToast: (text: string, tone?: "default" | "error") => void;
};

const PASSWORD_ID = "link-password";
const REPEAT_ID = "link-password-repeat";

export function LinkScreen({ initData, reason, registrationOpen, onLinked, showToast }: Props) {
  const [mode, setMode] = useState<"link" | "register">("link");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [repeat, setRepeat] = useState("");
  const [errors, setErrors] = useState<RegistrationErrors>({});
  const [code, setCode] = useState("");
  const [admission, setAdmission] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  function answer(response: TelegramLinkResponse) {
    if ("admission_required" in response) {
      setAdmission(response.detail);
      setCode("");
      return;
    }
    haptic.success();
    onLinked(response);
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (mode === "register") {
      const problems = registrationProblems(password, repeat);
      setErrors(problems);
      if (problems.password || problems.repeat) {
        document.getElementById(problems.password ? PASSWORD_ID : REPEAT_ID)?.focus();
        return;
      }
    }
    setBusy(true);
    try {
      if (mode === "register") {
        const created = await register(email.trim(), password);
        if ("admission_required" in created) {
          setAdmission(created.detail);
          return;
        }
      }
      answer(await telegramLink(initData, email.trim(), password));
    } catch (error) {
      haptic.error();
      showToast(error instanceof Error ? error.message : "Не удалось связать Telegram с учёткой", "error");
    } finally {
      setBusy(false);
    }
  }

  async function submitCode(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      answer(await telegramAdmit(initData, email.trim(), password, code.trim()));
    } catch (error) {
      haptic.error();
      showToast(error instanceof Error ? error.message : "Не удалось проверить код", "error");
    } finally {
      setBusy(false);
    }
  }

  if (admission !== null) {
    return (
      <main className="authCardReact cabinetLink">
        <div className="eyebrow">OilTech Digest</div>
        <h1>Код допуска</h1>
        <p>{admission}</p>
        <form noValidate onSubmit={(event) => void submitCode(event)}>
          <label className="field">
            <span>Код допуска</span>
            <input value={code} onChange={(event) => setCode(event.target.value)} placeholder="8 цифр"
              inputMode="numeric" autoComplete="one-time-code" spellCheck={false} />
          </label>
          <div className="authActions">
            <button type="submit" className="primaryButton" disabled={busy}>Подтвердить и связать</button>
            <button type="button" className="ghostButton" onClick={() => setAdmission(null)}>Назад</button>
          </div>
        </form>
      </main>
    );
  }

  const registering = mode === "register";
  return (
    <main className="authCardReact cabinetLink">
      <div className="eyebrow">OilTech Digest</div>
      <h1>{registering ? "Регистрация" : "Кабинет в Telegram"}</h1>
      <p>
        {registering
          ? "Создайте учётку платформы. После регистрации нужен код допуска: его передадут подтверждающие."
          : reason || "Свяжите Telegram с учёткой платформы: войдите почтой и паролем один раз, дальше кабинет открывается без пароля."}
      </p>
      <form noValidate onSubmit={(event) => void submit(event)}>
        <label className="field">
          <span>Эл. почта</span>
          <input type="email" name="email" value={email} onChange={(event) => setEmail(event.target.value)}
            placeholder="you@example.com" autoComplete="username" inputMode="email" spellCheck={false} />
        </label>
        <PasswordField
          key={mode}
          id={PASSWORD_ID}
          label="Пароль"
          name="password"
          value={password}
          onChange={(value) => {
            setPassword(value);
            setErrors({});
          }}
          placeholder={`Не короче ${MIN_PASSWORD_LENGTH} символов`}
          autoComplete={registering ? "new-password" : "current-password"}
          error={registering ? errors.password : undefined}
          hint={registering ? PASSWORD_HINT : undefined}
        />
        {registering ? (
          <PasswordField id={REPEAT_ID} label="Повторите пароль" name="password-repeat" value={repeat}
            onChange={(value) => {
              setRepeat(value);
              setErrors({});
            }}
            placeholder="Тот же пароль" autoComplete="new-password" error={errors.repeat} />
        ) : null}
        <div className="authActions">
          <button type="submit" className="primaryButton" disabled={busy}>
            {registering ? "Зарегистрироваться" : "Войти и связать"}
          </button>
        </div>
      </form>
      {registrationOpen ? (
        <div className="authSwitchText">
          {registering ? "Уже есть учётка?" : "Нет учётки?"}{" "}
          <button type="button" className="authSwitchLink" onClick={() => {
            setMode(registering ? "link" : "register");
            setPassword("");
            setRepeat("");
            setErrors({});
          }}>
            {registering ? "Войдите" : "Зарегистрируйтесь"}
          </button>
        </div>
      ) : null}
    </main>
  );
}
