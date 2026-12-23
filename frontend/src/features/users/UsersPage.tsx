import { useEffect, useState } from "react";
import { askConfirm } from "../shared/confirm";
import { MIN_PASSWORD_LENGTH, PASSWORD_TOO_SHORT } from "../shared/passwordRules";
import { SkeletonList } from "../shared/Skeleton";
import { createUser, deleteUser, listUsers, updateUser } from "../../api/users";
import { unlinkUserTelegram } from "../../api/cabinet";
import type { User } from "../../api/types";

type ToastWriter = (text: string, tone?: "default" | "error") => void;

type Props = {
  onUnauthorized: () => void;
  showToast: ToastWriter;
  currentUserId: number;
  // Человек снял права с себя: приложение перечитывает сессию.
  onOwnRoleChange: () => void;
};

const ROLE_LABEL: Record<string, string> = { admin: "Администратор", user: "Пользователь" };

// Допуск по коду (#113): есть с даты или ждёт кода, пока подтверждающие его не передали. Учётку из регистрации на
// экране входа (с 16.11) отмечает подпись под строкой: администратор за неё не ручался.
function admissionLabel(target: User) {
  return target.admitted_at ? `есть с ${formatDay(target.admitted_at)}` : "ждёт кода";
}

function originNote(target: User) {
  const day = target.created_at ? ` ${formatDay(target.created_at)}` : "";
  return `Учётку завели сами на экране входа${day}.`;
}

function formatDay(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleDateString("ru-RU", { timeZone: "Europe/Moscow" });
}

// Роль меняется сразу при выборе в списке, поэтому последствие названо до смены.
function roleChangeText(target: User, nextRole: "admin" | "user", self: boolean) {
  if (nextRole === "admin") {
    // Чужую учётку с похожей почтой легко принять за коллегу: откуда она и допущена ли, видно в самом вопросе.
    const origin = target.self_registered ? ` ${originNote(target)}` : "";
    const waiting = target.admitted_at ? "" : " Код допуска ещё не введён.";
    return `${target.email} сможет менять настройки платформы, роли и пароли других учёток.${origin}${waiting}`;
  }
  return self
    ? `Это ваша учётка ${target.email}. Настройки закроются сразу, вернуть права сможет только другой администратор.`
    : `${target.email} потеряет доступ к настройкам платформы и учёткам.`;
}

export function UsersPage({ onUnauthorized, showToast, currentUserId, onOwnRoleChange }: Props) {
  const [users, setUsers] = useState<User[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<"admin" | "user">("user");

  useEffect(() => {
    void reload();
  }, []);

  function handleError(error: unknown, fallback: string) {
    const status = typeof error === "object" && error && "status" in error ? Number((error as { status: number }).status) : 0;
    if (status === 401) {
      onUnauthorized();
      return;
    }
    showToast(error instanceof Error ? error.message : fallback, "error");
  }

  async function reload() {
    try {
      setLoading(true);
      setUsers(await listUsers());
    } catch (error) {
      handleError(error, "Не удалось загрузить пользователей");
    } finally {
      setLoading(false);
    }
  }

  async function handleCreate() {
    if (!email.trim() || password.length < MIN_PASSWORD_LENGTH) {
      showToast(`Укажите email и пароль не короче ${MIN_PASSWORD_LENGTH} символов`, "error");
      return;
    }
    try {
      setBusy(true);
      await createUser(email.trim(), password, role);
      setEmail("");
      setPassword("");
      setRole("user");
      showToast("Пользователь создан");
      await reload();
    } catch (error) {
      handleError(error, "Не удалось создать пользователя");
    } finally {
      setBusy(false);
    }
  }

  async function handleRoleChange(target: User, nextRole: "admin" | "user") {
    if (!(await askConfirm(roleChangeText(target, nextRole, target.id === currentUserId),
      nextRole === "admin" ? { title: "Дать права администратора?", confirm: "Дать права" }
        : { title: "Снять права администратора?", confirm: "Снять права" }))) return;
    try {
      setBusy(true);
      await updateUser(target.id, { role: nextRole });
      if (target.id === currentUserId) {
        // Список учёток этому человеку больше не отдадут: приложение перечитывает сессию и само закрывает разделы
        // администратора.
        showToast("Права администратора сняты");
        onOwnRoleChange();
        return;
      }
      showToast(`Роль ${target.email} → ${ROLE_LABEL[nextRole]}`);
      await reload();
    } catch (error) {
      handleError(error, "Не удалось изменить роль");
    } finally {
      setBusy(false);
    }
  }

  async function handleResetPassword(target: User) {
    // Смена чужого пароля снимает допуск и связку с Telegram, своего: закрывает остальные сессии и снимает связку;
    // администратор знает об этом до смены.
    const other = target.id !== currentUserId;
    const telegram = target.telegram_linked ? " Связанный Telegram отвяжется." : "";
    const note = other
      ? ` Вход снова через код допуска.${telegram}`
      : ` Сессии на других устройствах закроются.${telegram}`;
    const next = window.prompt(
      `Новый пароль для ${target.email} (не короче ${MIN_PASSWORD_LENGTH} символов).${note}`, "");
    if (next === null) return;
    if (next.length < MIN_PASSWORD_LENGTH) {
      showToast(PASSWORD_TOO_SHORT, "error");
      return;
    }
    try {
      setBusy(true);
      await updateUser(target.id, { password: next });
      showToast("Пароль обновлён");
      // Смена чужого пароля снимает допуск (#113): поле «Допуск» должно это показать сразу.
      await reload();
    } catch (error) {
      handleError(error, "Не удалось сменить пароль");
    } finally {
      setBusy(false);
    }
  }

  // Потерянный телефон: связка с Telegram и сессии кабинета этой учётки закрываются, сессии сайта остаются.
  async function handleUnlink(target: User) {
    if (!(await askConfirm(`Учётка ${target.email}: кабинет в Telegram откроется снова только после новой связки в разделе «Профиль».`,
      { title: "Отвязать Telegram?", confirm: "Отвязать" }))) return;
    try {
      setBusy(true);
      await unlinkUserTelegram(target.id);
      showToast("Telegram отвязан");
      await reload();
    } catch (error) {
      handleError(error, "Не удалось отвязать Telegram");
    } finally {
      setBusy(false);
    }
  }

  async function handleDelete(target: User) {
    if (!(await askConfirm(
      `Учётка ${target.email} удалится без возврата вместе со своими оценками статей и источников и записями о работе в `
        + "«Статистике». Оценки карточек, отметки и материалы останутся.",
      { title: "Удалить пользователя?", confirm: "Удалить" }))) return;
    try {
      setBusy(true);
      await deleteUser(target.id);
      showToast("Пользователь удалён");
      await reload();
    } catch (error) {
      handleError(error, "Не удалось удалить пользователя");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="screenStack">
      <header className="screenHeader">
        <div>
          <h1>Пользователи</h1>
        </div>
        <div className="statusPill">{users.length} пользователей</div>
      </header>

      <section className="panel">
        <div className="panelHeader">
          <h2>Добавить пользователя</h2>
        </div>
        <div className="userAddGrid">
          <label className="field">
            <span>Эл. почта</span>
            <input value={email} onChange={(event) => setEmail(event.target.value)} placeholder="user@example.com" />
          </label>
          <label className="field">
            <span>Пароль</span>
            <input type="password" value={password} onChange={(event) => setPassword(event.target.value)} placeholder={`Не короче ${MIN_PASSWORD_LENGTH} символов`} />
          </label>
          <label className="field">
            <span>Роль</span>
            <select value={role} onChange={(event) => setRole(event.target.value as "admin" | "user")}>
              <option value="user">Пользователь</option>
              <option value="admin">Администратор</option>
            </select>
          </label>
          <button type="button" className="primaryButton userAddButton" disabled={busy} onClick={() => void handleCreate()}>
            Создать
          </button>
        </div>
      </section>

      <section className="panel">
        <div className="panelHeader">
          <h2>Список пользователей</h2>
          <div className="settingsActions">
            <button type="button" className="ghostButton" onClick={() => void reload()}>Обновить</button>
          </div>
        </div>
        {loading ? (
          <SkeletonList rows={4} label="Загружаем пользователей…" />
        ) : (
          <div className="settingsStack">
            {users.map((target) => {
              const isSelf = target.id === currentUserId;
              return (
                <div className="tagGroupCard" key={target.id}>
                  <div className="userRow">
                    <label className="field">
                      <span>Эл. почта</span>
                      <input value={target.email} readOnly />
                    </label>
                    <label className="field">
                      <span>Роль</span>
                      <select
                        value={target.role || "user"}
                        onChange={(event) => void handleRoleChange(target, event.target.value as "admin" | "user")}
                      >
                        <option value="user">Пользователь</option>
                        <option value="admin">Администратор</option>
                      </select>
                    </label>
                    <label className="field">
                      <span>Допуск</span>
                      <input value={admissionLabel(target)} readOnly />
                    </label>
                    <label className="field">
                      <span>Telegram</span>
                      <input value={target.telegram_linked ? `связан с ${formatDay(target.telegram_linked_at || "")}` : "не связан"} readOnly />
                    </label>
                    <div className="settingsActions">
                      <button type="button" className="ghostButton" onClick={() => void handleResetPassword(target)}>
                        Сменить пароль
                      </button>
                      {target.telegram_linked ? (
                        <button type="button" className="ghostButton" disabled={busy} onClick={() => void handleUnlink(target)}>
                          Отвязать Telegram
                        </button>
                      ) : null}
                      <button
                        type="button"
                        className="ghostButton dangerButton"
                        disabled={isSelf}
                        title={isSelf ? "Нельзя удалить себя" : undefined}
                        onClick={() => void handleDelete(target)}
                      >
                        Удалить
                      </button>
                    </div>
                  </div>
                  {target.display_name || target.society ? (
                    <p className="userRowNote">
                      {[target.display_name ? `Имя: ${target.display_name}` : "", target.society ? `Общество: ${target.society}` : ""]
                        .filter(Boolean).join(" · ")}
                    </p>
                  ) : null}
                  {target.self_registered ? <p className="userRowNote">{originNote(target)}</p> : null}
                </div>
              );
            })}
          </div>
        )}
      </section>
    </section>
  );
}
