import { useEffect, useState } from "react";
import { createSociety, deleteSociety, listSocieties, renameSociety } from "../../api/cabinet";
import type { Society } from "../../api/cabinet";
import { ErrorState, LoadingState, failureOf, type LoadFailure } from "../shared/ScreenState";
import { askConfirm } from "../shared/confirm";

// «Общества»: список ведёт администратор, человек выбирает своё в настройках учётки. Вклад обществ виден только в
// «Статистике» администратора. Удаление очищает общество у учёток.

type Props = {
  onUnauthorized: () => void;
  showToast: (text: string, tone?: "default" | "error") => void;
};

function peopleWord(count: number): string {
  const tail = count % 100;
  if (tail >= 11 && tail <= 14) return "человек";
  if ([2, 3, 4].includes(count % 10)) return "человека";
  return "человек";
}

export function SocietiesPage({ onUnauthorized, showToast }: Props) {
  const [rows, setRows] = useState<Society[] | null>(null);
  const [failed, setFailed] = useState<LoadFailure>(null);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);

  function handleError(error: unknown, fallback: string) {
    if ((error as { status?: number } | null)?.status === 401) {
      onUnauthorized();
      return;
    }
    showToast(error instanceof Error ? error.message : fallback, "error");
  }

  async function reload() {
    setFailed(null);
    try {
      setRows((await listSocieties()).societies);
    } catch (error) {
      if ((error as { status?: number } | null)?.status === 401) {
        onUnauthorized();
        return;
      }
      setFailed(failureOf(error));
    }
  }

  useEffect(() => {
    void reload();
  }, []);

  async function run(action: () => Promise<unknown>, done: string, fallback: string) {
    setBusy(true);
    try {
      await action();
      showToast(done);
      await reload();
    } catch (error) {
      handleError(error, fallback);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="screenStack">
      <header className="screenHeader">
        <div><h1>Общества</h1></div>
        <div className="statusPill">{rows?.length ?? 0} в списке</div>
      </header>
      <section className="panel">
        <form className="userAddGrid" noValidate onSubmit={(event) => {
          event.preventDefault();
          void run(() => createSociety(name.trim()), "Общество добавлено", "Не удалось добавить общество")
            .then(() => setName(""));
        }}>
          <label className="field">
            <span>Название общества</span>
            <input value={name} onChange={(event) => setName(event.target.value)} maxLength={120} />
          </label>
          <button type="submit" className="primaryButton userAddButton" disabled={busy || !name.trim()}>Добавить</button>
        </form>
      </section>
      <section className="panel">
        {failed && rows === null ? (
          <ErrorState what="общества" offline={failed === "offline"} onRetry={() => void reload()} />
        ) : rows === null ? (
          <LoadingState label="Загружаем общества" onRetry={() => void reload()} />
        ) : !rows.length ? (
          <div className="emptyState">Список пуст. Добавьте общества: люди выберут своё в разделе «Профиль», в панели «Учётка».</div>
        ) : (
          <div className="settingsStack">
            {rows.map((row) => (
              <div className="tagGroupCard userRow" key={row.id}>
                <label className="field">
                  <span>Название</span>
                  <input defaultValue={row.name} maxLength={120} onBlur={(event) => {
                    const next = event.target.value.trim();
                    if (next && next !== row.name) {
                      void run(() => renameSociety(row.id, next), "Название сохранено", "Не удалось переименовать");
                    }
                  }} />
                </label>
                <span className="metaText">{row.members ?? 0} {peopleWord(row.members ?? 0)}</span>
                <button type="button" className="ghostButton dangerButton" disabled={busy} onClick={async () => {
                  if (await askConfirm(`У людей с обществом «${row.name}» оно станет пустым.`,
                    { title: "Убрать общество из списка?", confirm: "Убрать" })) {
                    void run(() => deleteSociety(row.id), "Общество убрано", "Не удалось убрать общество");
                  }
                }}>
                  Убрать
                </button>
              </div>
            ))}
          </div>
        )}
      </section>
    </section>
  );
}
