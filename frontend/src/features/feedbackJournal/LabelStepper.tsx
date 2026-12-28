import { useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import type { Check, DiscrepancyAnswer } from "../../api/feedbackJournal";
import { CardNumber } from "./cards";
import { plainValue } from "./decisionParts";
import { labelled } from "./lanes";

// Разметка карточек по одной: прежний ответ агента против ответа с новыми правилами. Каждый ответ сохраняется сразу,
// поэтому разметку можно прервать и продолжить с того же места.

const CHOICES: Array<[DiscrepancyAnswer, string]> = [["new", "Верно новое"], ["old", "Верно прежнее"], ["neither", "Оба неверны"]];

// Клавиши 1, 2, 3 работают во всём шаге разметки, вместе с вопросом над ним (children): фокус приходит на вопрос.
export function LabelStepper({ check, onAnswer, onFinish, children }: {
  check: Check;
  onAnswer: (key: string, answer: DiscrepancyAnswer) => void;
  onFinish: () => void;
  children: ReactNode;
}) {
  const rows = check.flow?.discrepancies ?? [];
  const { answers } = check;
  const [index, setIndex] = useState(Math.max(0, rows.findIndex((one) => !answers[one.key])));
  const head = useRef<HTMLHeadingElement>(null);
  const hint = useId();
  const one = rows[Math.min(index, rows.length - 1)];
  const { done } = labelled(check);

  function choose(answer: DiscrepancyAnswer) {
    if (!one) return;
    onAnswer(one.key, answer);
    const open = (row: { key: string }) => row.key !== one.key && !answers[row.key];
    const ahead = rows.findIndex((row, at) => at > index && open(row));
    const next = ahead >= 0 ? ahead : rows.findIndex(open);
    if (next < 0) onFinish();
    else {
      setIndex(next);
      head.current?.focus({ preventScroll: true });
    }
  }

  function onKey(event: KeyboardEvent) {
    if (event.metaKey || event.ctrlKey || event.altKey) return;
    const at = ["1", "2", "3"].indexOf(event.key);
    if (at < 0) return;
    event.preventDefault();
    choose(CHOICES[at][0]);
  }

  if (!one) return null;
  return (
    <div className="fdLabels" onKeyDown={onKey}>
      {children}
      <div className="fdStepper" aria-describedby={hint}>
        <div className="fdStepperTop">
          <span>Карточка {index + 1} из {rows.length}</span>
          <span className="fdProgress" role="progressbar" aria-valuemin={0} aria-valuemax={rows.length} aria-valuenow={done}
            aria-label="Размечено карточек"><i style={{ width: `${(done / rows.length) * 100}%` }} /></span>
          <span>размечено {done}</span>
        </div>
        <h4 ref={head} tabIndex={-1}><span className="fdNumber"><CardNumber id={one.signal_id} title="Карточка на разметку" /></span> {one.label}</h4>
        <div className="fdPair">
          <p><small>Прежний ответ</small>{plainValue(one.before)}</p>
          <p><small>Ответ с новыми правилами</small>{plainValue(one.after)}</p>
        </div>
        <div className="fdChoices3">
          {CHOICES.map(([value, label], at) => (
            <button key={value} type="button" className={`ghostButton${answers[one.key] === value ? " fdChosen" : ""}`}
              aria-pressed={answers[one.key] === value} onClick={() => choose(value)}>{label}<kbd>{at + 1}</kbd></button>
          ))}
        </div>
        <p className="fdStepperFoot" id={hint}>
          <span className="fdStepperNav">
            <button type="button" className="fdLink" disabled={index === 0} onClick={() => setIndex(index - 1)}>Предыдущая</button>
            <button type="button" className="fdLink" disabled={index >= rows.length - 1} onClick={() => setIndex(index + 1)}>Следующая</button>
          </span>
          <span>Ответы сохраняются сразу, можно прерваться и продолжить позже.</span>
        </p>
      </div>
    </div>
  );
}
