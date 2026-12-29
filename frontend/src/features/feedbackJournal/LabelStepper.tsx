import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { getCards, type CardInfo, type Check, type DiscrepancyAnswer } from "../../api/feedbackJournal";
import { CardNumber } from "./cards";
import { plainValue } from "./decisionParts";
import { labelled } from "./lanes";

// Разметка карточек по одной: прежний ответ агента против ответа с новыми правилами. Каждый ответ сохраняется сразу,
// поэтому разметку можно прервать и продолжить с того же места.

// Порядок кнопок как у ответов над ними: слева прежний, справа новый.
const CHOICES: Array<[DiscrepancyAnswer, string]> = [["old", "Верно прежнее"], ["new", "Верно новое"], ["neither", "Оба неверны"]];
const FOOT = {
  answering: "Ответы сохраняются сразу, можно прерваться и продолжить позже.",
  counting: "Все карточки размечены, пересчитываем проверку.",
  unsaved: "Нет связи, ответы ещё не записаны.",
};

// Клавиши 1, 2, 3 работают во всём шаге разметки, вместе с вопросом над ним (children): фокус приходит на вопрос.
export function LabelStepper({ check, again, onAnswer, onFinish, children }: {
  check: Check;
  // Меняют готовые ответы: карточки листают сколько нужно и заканчивают кнопкой «Готово».
  again: boolean;
  onAnswer: (key: string, answer: DiscrepancyAnswer) => void;
  // Ответы дописываются, проверка пересчитывается. Нет: связи не было, ответы не записаны.
  onFinish: () => Promise<boolean>;
  children: ReactNode;
}) {
  const rows = check.flow?.discrepancies ?? [];
  const { answers } = check;
  const [index, setIndex] = useState(Math.max(0, rows.findIndex((one) => !answers[one.key])));
  const [cards, setCards] = useState<Map<number, CardInfo>>(new Map());
  const [state, setState] = useState<keyof typeof FOOT>("answering");
  // Сколько раз карточку сменили: после каждого фокус на заголовке новой, клавиши и чтение с экрана идут от него.
  const [turn, setTurn] = useState(again ? 1 : 0);
  const head = useRef<HTMLHeadingElement>(null);
  const hint = useId();
  const one = rows[Math.min(index, rows.length - 1)];
  const { done } = labelled(check);
  const counting = state === "counting";

  // Судить ответ агента по одному заголовку нельзя: показываем суть. Не пришла: вопрос остаётся, карточка открывается по номеру.
  useEffect(() => {
    let left = false;
    getCards([], rows.map((row) => row.signal_id))
      .then((found) => { if (!left) setCards(new Map(found.cards.map((card) => [card.id, card]))); })
      .catch(() => undefined);
    return () => { left = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [check.id]);
  useEffect(() => { if (turn) head.current?.focus({ preventScroll: true }); }, [turn]);

  function go(next: number) {
    setIndex(next);
    setTurn((now) => now + 1);
  }

  async function finish() {
    setState("counting");
    setState(await onFinish() ? "answering" : "unsaved");
  }

  function choose(answer: DiscrepancyAnswer) {
    if (!one || counting) return;
    onAnswer(one.key, answer);
    if (again) {
      if (index < rows.length - 1) go(index + 1);
      return;
    }
    const open = (row: { key: string }) => row.key !== one.key && !answers[row.key];
    const ahead = rows.findIndex((row, at) => at > index && open(row));
    const next = ahead >= 0 ? ahead : rows.findIndex(open);
    if (next < 0) void finish();
    else go(next);
  }

  function onKey(event: KeyboardEvent) {
    // Клавишу держат: повторы разметили бы карточки, которых человек не видел.
    if (event.repeat || event.metaKey || event.ctrlKey || event.altKey) return;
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
          <h4 key={one.key} ref={head} tabIndex={-1}>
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
            <button type="button" className="fdLink" disabled={index === 0} onClick={() => go(index - 1)}>Предыдущая</button>
            <button type="button" className="fdLink" disabled={index >= rows.length - 1} onClick={() => go(index + 1)}>Следующая</button>
          </span>
          <span role="status">{FOOT[state]}</span>
          {again || state === "unsaved" ? (
            <button type="button" className="ghostButton compactButton" aria-disabled={counting || undefined}
              onClick={() => { if (!counting) void finish(); }}>{state === "unsaved" ? "Записать ещё раз" : "Готово"}</button>
          ) : null}
        </p>
      </div>
    </div>
  );
}
