import { useState } from "react";
import type { FormEvent } from "react";
import { daysBetween, moscowToday, PRESETS, presetRange } from "./period";
import type { Preset, Range } from "./period";
import styles from "./Statistics.module.css";

// Период «Статистики»: «Сегодня», «Неделя» (7 дней), «Месяц» (30 дней) по сегодня или свои даты. Границы те же, что у
// сервера: с 2020 года, не позже сегодня, не длиннее двух лет.
const EARLIEST = "2020-01-01";
const MAX_DAYS = 731;

export function rangeProblem(range: Range, today: string): string | null {
  if (!range.since || !range.until) return "Укажите обе даты";
  if (range.until < range.since) return "Конец раньше начала";
  if (range.since < EARLIEST) return "Статистика есть с 2020 года";
  if (range.until > today) return "Конец не позже сегодня";
  if (daysBetween(range.since, range.until) > MAX_DAYS) return "Не длиннее двух лет";
  return null;
}

type Props = { preset: Preset; range: Range; today: string; onChange: (preset: Preset, range: Range) => void };

export function PeriodPicker({ preset, range, today, onChange }: Props) {
  const [open, setOpen] = useState(preset === "custom");
  const [draft, setDraft] = useState<Range>(range);
  const problem = rangeProblem(draft, today);

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!problem) onChange("custom", draft);
  }

  return (
    <div className={styles.picker}>
      <div className="periodSwitch" role="group" aria-label="Период">
        {PRESETS.map((item) => {
          const chosen = !open && preset === item.id;
          return (
            <button key={item.id} type="button" className={chosen ? "primaryButton" : "ghostButton"} aria-pressed={chosen}
              onClick={() => {
                setOpen(false);
                // «Сегодня» на момент нажатия: экран, открытый через полночь, берёт уже новые сутки.
                onChange(item.id, presetRange(item.id, moscowToday()));
              }}>
              {item.label}
            </button>
          );
        })}
        <button type="button" className={open ? "primaryButton" : "ghostButton"} aria-pressed={open}
          aria-expanded={open} aria-controls="stats-range"
          onClick={() => {
            setDraft(range);
            setOpen(true);
          }}>
          Период
        </button>
      </div>
      {open && (
        <form id="stats-range" className={styles.range} noValidate onSubmit={submit}>
          <label className="field">
            <span>С</span>
            <input type="date" value={draft.since} min={EARLIEST} max={today}
              onChange={(event) => setDraft((value) => ({ ...value, since: event.target.value }))} />
          </label>
          <label className="field">
            <span>По</span>
            <input type="date" value={draft.until} min={draft.since || EARLIEST} max={today}
              onChange={(event) => setDraft((value) => ({ ...value, until: event.target.value }))} />
          </label>
          <button type="submit" className="primaryButton" disabled={problem != null}>Показать</button>
          {problem && <span className={styles.rangeProblem} role="status">{problem}</span>}
        </form>
      )}
    </div>
  );
}
