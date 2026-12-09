import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { admit, getAuthOptions, login, register } from "../api/auth";
import type { AuthResponse, User } from "../api/types";
import { PasswordField } from "../features/shared/PasswordField";
import {
  MIN_PASSWORD_LENGTH,
  PASSWORD_HINT,
  registrationProblems,
  type RegistrationErrors,
} from "../features/shared/passwordRules";

// Поля пароля формы входа и регистрации: id нужен и разметке, и переносу фокуса к ошибке.
const PASSWORD_FIELD_ID = "auth-password";
const PASSWORD_REPEAT_FIELD_ID = "auth-password-repeat";

type Props = {
  onEnter: (user: User, message: string) => void;
  showToast: (text: string, tone?: "default" | "error") => void;
  toastRegion: ReactNode;
};

// Вход, регистрация и шаг кода допуска на сайте. В кабинете Telegram входа почтой и паролем нет.
export function AuthScreen({ onEnter, showToast, toastRegion }: Props) {
  const [authMode, setAuthMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  // Регистрация (решение владельца 16.11): повтор пароля и ошибки полей видны до запроса. Ссылка на неё
  // видна, пока сервер не закрыл регистрацию флагом (/api/auth/options).
  const [passwordRepeat, setPasswordRepeat] = useState("");
  const [authErrors, setAuthErrors] = useState<RegistrationErrors>({});
  const [registrationOpen, setRegistrationOpen] = useState(true);
  // Шаг «код допуска» (#113): пароль верный, учётка ждёт допуска: пояснение сервера и поле кода.
  const [admissionNotice, setAdmissionNotice] = useState<string | null>(null);
  const [admissionCode, setAdmissionCode] = useState("");

  // Экран входа: открыта ли регистрация. Сбой запроса оставляет ссылку: закрытую сервер всё равно не пустит (403).
  useEffect(() => {
    let cancelled = false;
    getAuthOptions()
      .then((options) => {
        if (cancelled) return;
        const open = options.self_registration !== false;
        setRegistrationOpen(open);
        if (!open) setAuthMode("login");
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, []);

  async function submitAuth(event?: FormEvent) {
    event?.preventDefault();
    if (authMode === "register") {
      const problems = registrationProblems(password, passwordRepeat);
      setAuthErrors(problems);
      if (problems.password || problems.repeat) {
        document.getElementById(problems.password ? PASSWORD_FIELD_ID : PASSWORD_REPEAT_FIELD_ID)?.focus();
        return;
      }
    }
    try {
      // Новая учётка не допущена: сервер отвечает «нужен код допуска», и форма переходит к шагу кода (#113).
      const payload = authMode === "register" ? await register(email.trim(), password) : await login(email.trim(), password);
      if ("admission_required" in payload) {
        setAdmissionCode("");
        setAdmissionNotice(payload.detail);
        return;
      }
      // Сессию открывает только вход допущенной учётки: регистрация всегда ведёт к шагу кода.
      enter(payload, "Вход выполнен");
    } catch (error) {
      const fallback = authMode === "register" ? "Не удалось зарегистрироваться" : "Не удалось выполнить вход";
      showToast(error instanceof Error ? error.message : fallback, "error");
    }
  }

  // Вход и регистрация на одной карточке: почта переходит между ними, пароли и ошибки нет.
  function switchAuthMode() {
    setAuthMode((mode) => (mode === "login" ? "register" : "login"));
    clearPasswords();
  }

  function clearPasswords() {
    setPassword("");
    setPasswordRepeat("");
    setAuthErrors({});
  }

  async function submitAdmission(event?: FormEvent) {
    event?.preventDefault();
    try {
      enter(await admit(email.trim(), password, admissionCode), "Допуск получен, вход выполнен");
    } catch (error) {
      showToast(error instanceof Error ? error.message : "Не удалось проверить код", "error");
    }
  }

  // После регистрации учётка уже есть: «Назад ко входу» ведёт ко входу, а не к повторной регистрации.
  function leaveAdmission() {
    setAdmissionNotice(null);
    setAdmissionCode("");
    setAuthMode("login");
    clearPasswords();
  }

  // Учётка вошла: экран уходит вместе со своим состоянием, пароли в памяти не остаются.
  function enter(payload: AuthResponse, message: string) {
    onEnter(payload.user, message);
  }

  if (admissionNotice !== null) {
    return (
      <div className="authShellReact">
        <main className="authCardReact">
          <div className="eyebrow">OilTech Digest</div>
          <h1>Код допуска</h1>
          <p>{admissionNotice}</p>
          <p>Учётка ещё не допущена к платформе. Введите код, который передали подтверждающие: он действует сутки, попыток ввода — пять.</p>
          <form noValidate onSubmit={(event) => void submitAdmission(event)}>
            <label className="field">
              <span>Код допуска</span>
              <input
                name="admission-code"
                value={admissionCode}
                onChange={(event) => setAdmissionCode(event.target.value)}
                placeholder="8 цифр"
                inputMode="numeric"
                autoComplete="one-time-code"
                spellCheck={false}
              />
            </label>
            <div className="authActions">
              <button type="submit" className="primaryButton">
                Подтвердить
              </button>
              <button type="button" className="ghostButton" onClick={leaveAdmission}>
                Назад ко входу
              </button>
            </div>
          </form>
        </main>
        {toastRegion}
      </div>
    );
  }

  const registering = authMode === "register";
  return (
    <div className="authShellReact">
      <main className="authCardReact">
        <div className="eyebrow">OilTech Digest</div>
        <h1>{registering ? "Регистрация" : "Вход в админ-панель"}</h1>
        <p>
          {registering
            ? "Создайте аккаунт. После регистрации понадобится код допуска: его передадут подтверждающие."
            : "Войдите в аккаунт, чтобы продолжить работу с редакторской панелью."}
        </p>
        {/* Форма: Enter в поле пароля отправляет вход (раньше срабатывала только кнопка). */}
        <form noValidate onSubmit={(event) => void submitAuth(event)}>
          <label className="field">
            <span>Эл. почта</span>
            <input
              type="email"
              name="email"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              placeholder="you@example.com"
              autoComplete="username"
              inputMode="email"
              spellCheck={false}
            />
          </label>
          <PasswordField
            key={authMode}
            id={PASSWORD_FIELD_ID}
            label="Пароль"
            name="password"
            value={password}
            onChange={(value) => {
              setPassword(value);
              setAuthErrors({});
            }}
            placeholder={`Не короче ${MIN_PASSWORD_LENGTH} символов`}
            autoComplete={registering ? "new-password" : "current-password"}
            error={registering ? authErrors.password : undefined}
            hint={registering ? PASSWORD_HINT : undefined}
          />
          {registering ? (
            <PasswordField
              id={PASSWORD_REPEAT_FIELD_ID}
              label="Повторите пароль"
              name="password-repeat"
              value={passwordRepeat}
              onChange={(value) => {
                setPasswordRepeat(value);
                setAuthErrors({});
              }}
              placeholder="Тот же пароль"
              autoComplete="new-password"
              error={authErrors.repeat}
            />
          ) : null}
          <div className="authActions">
            <button type="submit" className="primaryButton">
              {registering ? "Зарегистрироваться" : "Войти"}
            </button>
          </div>
        </form>
        {/* Самостоятельная регистрация снова открыта (решение владельца 16.11): ворота теперь код
            допуска (#113), а не закрытый путь регистрации (#33). Флаг на сервере её закрывает, и ссылки нет. */}
        {registrationOpen ? (
          <div className="authSwitchText">
            {registering ? "Уже есть аккаунт?" : "Нет аккаунта?"}{" "}
            <button type="button" className="authSwitchLink" onClick={switchAuthMode}>
              {registering ? "Войдите" : "Зарегистрируйтесь"}
            </button>
          </div>
        ) : null}
      </main>
      {toastRegion}
    </div>
  );
}
