import { Icon, type IconName } from "../feedbackJournal/icons";
import type { Origin } from "./entries";

// Разметка материала и документа: подпись, значение и уточнение. Ячейки одной строки держат общие базовые линии, даже
// когда одно из значений занимает две строки.

export type Mark = { label: string; value: string; note?: string; icon?: IconName; tone?: Origin["tone"] | "warn" };

export function Passport({ cells }: { cells: Mark[] }) {
  return (
    <dl className="mlPass">
      {cells.map(({ label, value, note, icon, tone }) => (
        <div key={label} className={tone ? `mlFrom-${tone}` : undefined}>
          <dt>{label}</dt>
          <dd><b>{icon ? <Icon name={icon} size={16} /> : null}<span>{value}</span></b>{note ? <small>{note}</small> : null}</dd>
        </div>
      ))}
    </dl>
  );
}
