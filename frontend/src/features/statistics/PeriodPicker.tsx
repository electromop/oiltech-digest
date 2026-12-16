import { useEffect, useState } from "react";
import { daysBetween } from "./period";
import type { Range } from "./period";
import styles from "./Statistics.module.css";

// Период «Статистики»: две даты в строке фильтров, по умолчанию последние 30 дней. Границы те же, что у сервера: с 2020
// года, не позже сегодня, не длиннее двух лет. Верный период применяется сразу, неверный показывает причину.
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

type Props = { range: Range; today: string; onChange: (range: Range) => void };

export function PeriodPicker({ range, today, onChange }: Props) {
  const [draft, setDraft] = useState<Range>(range);
  const problem = rangeProblem(draft, today);

  useEffect(() => setDraft(range), [range.since, range.until]);

  const change = (next: Range) => {
    setDraft(next);
    if (!rangeProblem(next, today)) onChange(next);
  };

  return (
    <>
      <div className="field">
        <label htmlFor="stats-since" className={styles.periodLabel}><span>Период с</span></label>
        <input id="stats-since" type="date" value={draft.since} min={EARLIEST} max={today} aria-invalid={problem != null}
          onChange={(event) => change({ ...draft, since: event.target.value })} />
      </div>
      {/* Причина неверного периода под полем, но не в подписи: подпись остаётся именем поля. */}
      <div className="field">
        <label htmlFor="stats-until" className={styles.periodLabel}><span>по</span></label>
        <input id="stats-until" type="date" value={draft.until} min={draft.since || EARLIEST} max={today}
          aria-invalid={problem != null} aria-describedby={problem ? "stats-range-problem" : undefined}
          onChange={(event) => change({ ...draft, until: event.target.value })} />
        {problem && <span id="stats-range-problem" className={styles.rangeProblem} role="status">{problem}</span>}
      </div>
    </>
  );
}
