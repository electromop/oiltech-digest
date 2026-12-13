import { useEffect, useState } from "react";
import { ApiError } from "../api/client";
import { getProfile, unlinkTelegram, updateProfile } from "../api/cabinet";
import type { Profile, Society } from "../api/cabinet";
import type { ThemePreference } from "../api/types";
import { applyTheme } from "../theme/theme";
import { confirmAction, haptic, inTelegram } from "../telegram/webApp";
import { ErrorState, LoadingState, failureOf, type LoadFailure } from "../features/shared/ScreenState";
import { TelegramExtras } from "./TelegramExtras";
import { TelegramLinkPanel } from "./TelegramLinkPanel";

// «Профиль»: настройки учётки (имя по желанию, общество из списка администратора, тема), связка с Telegram (у
// связанной: пояс и тихие часы бота, разрешение писать в личку, канал сигналов) и выход.
// Подборки, отчёт о вкладе, подписки и вклад встают сюда же следующими разделами.

type Props = {
  onUnauthorized: () => void;
  onLogout: () => void;
  onProfile: (profile: Profile) => void;
  showToast: (text: string, tone?: "default" | "error") => void;
  botUsername?: string | null;
  channelUrl?: string | null;
};

const THEMES: Array<{ value: ThemePreference; label: string }> = [
  { value: "system", label: inTelegram() ? "Как в Telegram" : "Как в системе" },
  { value: "light", label: "Светлая" },
  { value: "dark", label: "Тёмная" },
];

export function MineTab({ onUnauthorized, onLogout, onProfile, showToast, botUsername = null, channelUrl = null }: Props) {
  const [profile, setProfile] = useState<Profile | null>(null);
  const [societies, setSocieties] = useState<Society[]>([]);
  const [name, setName] = useState("");
  const [failed, setFailed] = useState<LoadFailure | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setFailed(null);
    getProfile()
      .then((body) => {
        if (cancelled) return;
        setProfile(body.profile);
        setSocieties(body.societies);
        setName(body.profile.display_name ?? "");
      })
      .catch((error) => {
        if (cancelled) return;
        if (error instanceof ApiError && error.status === 401) {
          onUnauthorized();
          return;
        }
        setFailed(failureOf(error));
      });
    return () => {
      cancelled = true;
    };
  }, [attempt]);

  async function save(patch: Parameters<typeof updateProfile>[0], done: string) {
    setSaving(true);
    try {
      const body = await updateProfile(patch);
      setProfile(body.profile);
      onProfile(body.profile);
      haptic.success();
      showToast(done);
    } catch (error) {
      haptic.error();
      showToast(error instanceof Error ? error.message : "Не удалось сохранить", "error");
    } finally {
      setSaving(false);
    }
  }

  async function unlink() {
    const ok = await confirmAction("Чтобы снова открыть кабинет в Telegram, свяжите его здесь заново.",
      { title: "Отвязать Telegram от учётки?", confirm: "Отвязать" });
    if (!ok) return;
    try {
      await unlinkTelegram();
      showToast("Telegram отвязан");
      if (inTelegram()) onLogout();
      else setAttempt((value) => value + 1);
    } catch (error) {
      showToast(error instanceof Error ? error.message : "Не удалось отвязать Telegram", "error");
    }
  }

  if (failed) {
    return <ErrorState what="настройки" offline={failed === "offline"} onRetry={() => setAttempt((value) => value + 1)} />;
  }
  if (!profile) return <LoadingState label="Загружаем настройки" onRetry={() => setAttempt((value) => value + 1)} />;

  return (
    <section className="cabinetMine" aria-labelledby="cabinet-mine-heading">
      <div className="cabinetSectionHeader">
        <h1 id="cabinet-mine-heading">Профиль</h1>
      </div>
      <form className="panel cabinetForm" noValidate onSubmit={(event) => {
        event.preventDefault();
        void save({ display_name: name.trim() }, name.trim() ? "Имя сохранено" : "Имя стёрто: автор показан почтой");
      }}>
        <h2>Учётка</h2>
        <p className="metaText">{profile.email}</p>
        <label className="field">
          <span>Имя (по желанию): его видят на ваших отметках и материалах вместо почты; администратор видит и почту</span>
          <input value={name} onChange={(event) => setName(event.target.value)} maxLength={80} autoComplete="name" />
        </label>
        <div className="authActions">
          <button type="submit" className="primaryButton" disabled={saving}>Сохранить имя</button>
        </div>
        <label className="field">
          <span>Общество</span>
          <select value={profile.society_id ?? ""} disabled={saving}
            onChange={(event) => void save({ society_id: event.target.value ? Number(event.target.value) : null },
              "Общество сохранено")}>
            <option value="">{societies.length ? "Не выбрано" : "Список обществ ещё не заполнен"}</option>
            {societies.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
          </select>
        </label>
      </form>

      <fieldset className="panel cabinetChoice">
        <legend>Тема</legend>
        {THEMES.map((item) => (
          <label key={item.value} className="cabinetChoiceItem">
            <input type="radio" name="theme" value={item.value} checked={profile.theme === item.value}
              disabled={saving}
              onChange={() => {
                applyTheme(item.value);
                void save({ theme: item.value }, "Тема сохранена");
              }} />
            <span>{item.label}</span>
          </label>
        ))}
      </fieldset>

      <section className="panel cabinetForm" aria-labelledby="cabinet-telegram-heading">
        <h2 id="cabinet-telegram-heading">Telegram</h2>
        {profile.telegram_linked ? (
          <>
            <p>Связан{profile.telegram_username ? ` с @${profile.telegram_username}` : ""}: кабинет в Telegram открывается без пароля.</p>
            <TelegramExtras timezone={profile.timezone} botUsername={botUsername} channelUrl={channelUrl}
              showToast={showToast} />
            <button type="button" className="dangerButton" onClick={() => void unlink()}>Отвязать Telegram</button>
          </>
        ) : (
          <TelegramLinkPanel showToast={showToast} onDone={() => setAttempt((value) => value + 1)} />
        )}
      </section>

      {inTelegram() ? null : (
        <button type="button" className="ghostButton cabinetLogout" onClick={onLogout}>Выйти</button>
      )}
    </section>
  );
}
