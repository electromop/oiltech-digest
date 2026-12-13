import { useEffect, useState } from "react";
import { getProfile, updateProfile } from "../api/cabinet";
import type { Profile, Society } from "../api/cabinet";
import { Dialog } from "../features/shared/Dialog";

// Общество выбирается в «Профиле»: список обществ не уходит без входа. Пока общество не выбрано, после входа один раз
// окно «Выберите общество»; «Позже» больше не спрашивает на этом устройстве, выбор остаётся в «Профиле». Списка обществ
// нет (администратор его не завёл): окна нет. Кабинет открыт на карточке (ссылка «Отправить коллеге»): не перебивать,
// спросить при следующем входе.

type Props = {
  userId: number;
  societyId: number | null | undefined;
  // Не спрашивать сейчас (кабинет открыт ссылкой на карточку).
  hold?: boolean;
  onChosen: (profile: Profile) => void;
  showToast: (text: string, tone?: "default" | "error") => void;
};

const ASKED = "oiltech.society-asked.";

function asked(userId: number): boolean {
  try {
    return window.localStorage.getItem(ASKED + userId) === "1";
  } catch {
    return false;
  }
}

function remember(userId: number) {
  try {
    window.localStorage.setItem(ASKED + userId, "1");
  } catch {
    // хранилища нет (приватное окно): спросим снова при следующем входе
  }
}

export function SocietyPrompt({ userId, societyId, hold = false, onChosen, showToast }: Props) {
  const [societies, setSocieties] = useState<Society[] | null>(null);
  const [choice, setChoice] = useState("");
  const [busy, setBusy] = useState(false);
  const due = !hold && societyId == null && !asked(userId);

  useEffect(() => {
    if (!due) return undefined;
    let cancelled = false;
    getProfile()
      .then((body) => {
        if (!cancelled && body.profile.society_id == null && body.societies.length) setSocieties(body.societies);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [userId, due]);

  function later() {
    remember(userId);
    setSocieties(null);
  }

  async function save() {
    if (!choice || busy) return;
    setBusy(true);
    try {
      const body = await updateProfile({ society_id: Number(choice) });
      remember(userId);
      setSocieties(null);
      onChosen(body.profile);
      showToast("Общество сохранено");
    } catch (error) {
      showToast(error instanceof Error ? error.message : "Не удалось сохранить общество", "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={societies !== null} title="Выберите общество" onClose={later}>
      <div className="dialogBody">
        <p>Общество нужно для учёта вклада. Поменять его можно в разделе «Профиль».</p>
        <label className="field">
          <span>Общество</span>
          <select value={choice} onChange={(event) => setChoice(event.target.value)}>
            <option value="">Выберите из списка</option>
            {(societies ?? []).map((society) => <option key={society.id} value={society.id}>{society.name}</option>)}
          </select>
        </label>
        <div className="dialogActions">
          <button type="button" className="ghostButton" onClick={later}>Позже</button>
          <button type="button" className="primaryButton" disabled={!choice || busy} onClick={() => void save()}>
            Сохранить
          </button>
        </div>
      </div>
    </Dialog>
  );
}
