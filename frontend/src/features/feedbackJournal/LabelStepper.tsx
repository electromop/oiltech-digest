import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { getCards, type CardInfo, type Check, type DiscrepancyAnswer } from "../../api/feedbackJournal";
import { CardNumber } from "./cards";
import { plainValue } from "./decisionParts";
import { labelled } from "./lanes";

// Разметка карточек по одной: прежний ответ агента против ответа с новыми правилами. Каждый ответ сохраняется сразу,
// поэтому разметку можно прервать и продолжить с того же места.

// Порядок кнопок как у ответов над ними: слева прежний, справа новый.
const CHOICES: Array<[DiscrepancyAnswer, string]> = [["old", "Верно прежнее"], ["new", "Верно новое"], ["neither", "Оба неверны"]];

// Клавиши 1, 2, 3 работают во всём шаге разметки, вместе с вопросом над ним (children): фокус приходит на вопрос.
export function LabelStepper({ check, onAnswer, onFinish, children }: {
  check: Check;
  onAnswer: (key: string, answer: DiscrepancyAnswer) => void;
  // Ответ дан на все карточки: ответы записываются, проверка пересчитывается.
  onFinish: () => Promise<void>;
  children: ReactNode;
}) {
  const rows = check.flow?.discrepancies ?? [];
  const { answers } = check;
  const [index, setIndex] = useState(Math.max(0, rows.findIndex((one) => !answers[one.key])));
  const [cards, setCards] = useState<Map<number, CardInfo>>(new Map());
  const [counting, setCounting] = useState(false);
  const head = useRef<HTMLHeadingElement>(null);
  const hint = useId();
  const one = rows[Math.min(index, rows.length - 1)];
  const { done } = labelled(check);

  // Судить ответ агента по одному заголовку нельзя: показываем суть. Не пришла: вопрос остаётся, карточка открывается по номеру.
  useEffect(() => {
    let left = false;
    getCards([], rows.map((row) => row.signal_id))
      .then((found) => { if (!left) setCards(new Map(found.cards.map((card) => [card.id, card]))); })
      .catch(() => undefined);
    return () => { left = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [check.id]);

  function choose(answer: DiscrepancyAnswer) {
    if (!one || counting) return;
    onAnswer(one.key, answer);
    const open = (row: { key: string }) => row.key !== one.key && !answers[row.key];
    const ahead = rows.findIndex((row, at) => at > index && open(row));
    const next = ahead >= 0 ? ahead : rows.findIndex(open);
    if (next < 0) {
      setCounting(true);
      void onFinish().finally(() => setCounting(false));
    } else {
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
  const card = cards.get(one.signal_id);
  return (
    <div className="fdLabels" onKeyDown={onKey}>
      {children}
      <div className="fdStepper" role="group" aria-label="Карточка на разметку" aria-describedby={hint}>
        <div className="fdStepperTop">
          <span>Карточка {index + 1} из {rows.length}</span>
          <span className="fdProgress" role="progressbar" aria-label="Размечено карточек" aria-valuemin={0} aria-valuemax={rows.length}
            aria-valuenow={done}>
            {rows.map((row, at) => <i key={row.key} className={at === index ? "fdNow" : answers[row.key] ? "fdDone" : undefined} />)}
          </span>
          <span>размечено {done}</span>
        </div>
        <div className="fdAbout">
          <h4 ref={head} tabIndex={-1}>
            <span className="fdNumber"><CardNumber id={one.signal_id} title="Карточка на разметку" /></span> {card?.title ?? one.label}
          </h4>
          <p className="fdSummary">{card?.summary}</p>
        </div>
        <div className="fdPair">
          <p><small>Прежний ответ</small>{plainValue(one.before)}</p>
          <p><small>Ответ с новыми правилами</small>{plainValue(one.after)}</p>
        </div>
        <div className="fdChoices3">
          {CHOICES.map(([value, label], at) => (
            <button key={value} type="button" className={`ghostButton${answers[one.key] === value ? " fdChosen" : ""}`}
              aria-pressed={answers[one.key] === value} aria-disabled={counting || undefined}
              onClick={() => choose(value)}>{label}<kbd>{at + 1}</kbd></button>
          ))}
        </div>
        <p className="fdStepperFoot" id={hint}>
          <span className="fdStepperNav">
            <button type="button" className="fdLink" disabled={index === 0} onClick={() => setIndex(index - 1)}>Предыдущая</button>
            <button type="button" className="fdLink" disabled={index >= rows.length - 1} onClick={() => setIndex(index + 1)}>Следующая</button>
          </span>
          <span role="status">
            {counting ? "Все карточки размечены, пересчитываем проверку." : "Ответы сохраняются сразу, можно прерваться и продолжить позже."}
          </span>
        </p>
      </div>
    </div>
  );
}
