import { useId, useRef, useState, type ReactNode, type RefObject } from "react";
import type { AlarmDecision, Decision, DiscrepancyAnswer, EditDecision, OutcomeId, RuleDecision } from "../../api/feedbackJournal";
import { CardNumber } from "./cards";
import {
  AlarmBars, AlarmFew, AlarmReason, AllShifts, CheckedRules, EditTable, Examples, Moves, Replaced, RuleEvidence, SampleList,
} from "./decisionParts";
import { Icon, type IconName } from "./icons";
import { LabelStepper } from "./LabelStepper";
import { RULE_KIND, effect, labelled, outcomeOf, titleOf, together, verdict, weekEffect, where, type Lane } from "./lanes";
import { Marked } from "./textSearch";
import { count, plural } from "./wording";

// Одно решение внутри раскрытой ленты: слева вопрос и правило, справа основания, ниже три плитки (что показала проверка,
// кого коснётся, что было бы за прошлую неделю) и две большие кнопки с последствием внутри.

type Heading = RefObject<HTMLHeadingElement>;

const KICKER: Record<Exclude<Decision["kind"], "rule">, string> = {
  alarm: "Сравнили решения до и после новых правил", edit: "Участник просит поправить карточку",
  sample: "Случайные публикации, которые «Отбор» отклонил за месяц", reaction: "Что ответил потребитель выпуска",
};

type Action = { id: OutcomeId; label: string; hint: string; tone: "main" | "plain" | "danger" };

// Эти поля правки кладёт на карточку агент, остальные ложатся сразу.
const BY_AGENT = new Set(["title", "summary", "scores"]);

function acceptHint(one: EditDecision): string {
  const slow = one.changes.filter((change) => BY_AGENT.has(change.field)).length;
  if (!slow) return "Карточка изменится сразу, отменить можно в «Уже применено»";
  return slow === one.changes.length ? "Карточку поправит агент, итог будет в «Уже применено»"
    : "Поля изменятся сразу, текст и баллы поправит агент";
}

function rollbackHint({ rollback }: AlarmDecision): string {
  const stops = rollback?.stops.length ?? 0;
  if (stops) return `${stops > 1 ? "Правила перестанут" : "Правило перестанет"} действовать, вернуть можно в «Истории правил»`;
  return (rollback?.returns.length ?? 0) > 1 ? "Прежние правила снова начнут действовать" : "Прежнее правило снова начнёт действовать";
}

function actionsFor(one: Decision, lane: Lane): Action[] {
  switch (one.kind) {
    case "rule": {
      const removing = one.rule_kind === "remove";
      const refuse: Action = { id: "dismiss", label: removing ? "Оставить правило" : "Отклонить", tone: lane.state === "blocked" ? "main" : "plain",
        hint: removing ? "Снять его больше не предложат, убрать можно в «Истории правил»" : "Больше не предложит, вернуть можно в «Истории правил»" };
      if (lane.state !== "ready" && lane.state !== "reason") return [refuse];
      const start = removing ? "Перестанет действовать сразу, для новых карточек" : "Начнёт действовать сразу, для новых карточек";
      return [{ id: "approve", label: removing ? "Снять правило" : "Согласовать правило", tone: "main",
        hint: lane.watched ? `${start}. Предупреждение о сдвиге агента закроется` : start }, refuse];
    }
    case "alarm":
      return [{ id: "keep", label: "Оставить правила", hint: "Сдвиг ожидаемый, предупреждение закроется", tone: "main" },
        { id: "rollback", label: "Откатить к прежним", tone: "danger", hint: rollbackHint(one) }];
    case "edit":
      return [{ id: "accept", label: "Принять правку", hint: acceptHint(one), tone: "main" },
        { id: "reject", label: "Отклонить", hint: "Карточка останется как есть, участник увидит отказ", tone: "plain" }];
    case "sample":
      return [{ id: "seen", label: "Просмотрено", hint: "Задача закроется, следующая придёт через месяц", tone: "main" }];
    default:
      return [{ id: "seen", label: "Понятно", hint: "Отклик уйдёт из ленты, на карточке останется", tone: "main" }];
  }
}

// Место под решение: ширина ленты и высота окна.
export type Room = { width: number; height: number };

export function DecisionCard({ one, lane, room, query, heading, busy, onAct, onLabels, onTakeBack }: {
  one: Decision;
  lane: Lane;
  room: Room;
  query: string;
  heading: Heading;
  busy: boolean;
  onAct: (one: Decision, id: OutcomeId, reason?: string) => void;
  onLabels: () => void;
  onTakeBack: () => void;
}) {
  const [reason, setReason] = useState("");
  const [asking, setAsking] = useState(false);
  // Согласовать нажали, а поле причины пустое.
  const [missing, setMissing] = useState(false);
  // Есть место: отметки раскрыты сразу, на большом и высоком экране вместе с подробностями проверки. На широком, но
  // невысоком подробности свёрнуты: раскрытые, они выше окна.
  const wide = room.width >= 860;
  const huge = room.width >= 1500 && room.height >= 1180;
  const publications = !wide ? 3 : room.height >= 880 ? 9 : 6;
  const field = useRef<HTMLTextAreaElement>(null);
  const foot = useRef<HTMLElement>(null);
  const reasonId = useId();
  const title = titleOf(one);
  const texts = one.kind === "rule" && Boolean(lane.check?.flow?.no_count);
  const toLabel = one.kind === "rule" && lane.state === "labels";

  function press(id: OutcomeId) {
    if (busy) return;
    if (id === "approve" && lane.state === "reason" && !reason.trim()) {
      setAsking(true);
      setMissing(asking);
      // Поле раздвигает ленту вниз: подводим к нему окно вместе с кнопками.
      window.setTimeout(() => {
        field.current?.focus({ preventScroll: true });
        foot.current?.scrollIntoView?.({ block: "nearest" });
      }, 0);
      return;
    }
    onAct(one, id, id === "approve" ? reason.trim() || undefined : undefined);
  }

  return (
    <div className={`lnBody lnKind-${one.kind}${texts ? " lnKind-texts" : ""}`}>
      <div className="lnMain">
        <p className="lnKicker">
          {one.kind === "rule" ? `${RULE_KIND[one.rule_kind]}, ${where(one)}` : KICKER[one.kind]}
          {one.kind === "edit" || one.kind === "reaction" ? (
            <CardNumber id={one.signal_id} mark={one.kind === "edit" ? one.event_id : null}>Карточка №{one.signal_id}</CardNumber>
          ) : null}
        </p>
        <h3 ref={heading} tabIndex={-1} className={title.length > 70 ? "lnLong" : undefined}><Marked text={title} query={query} /></h3>
        {one.kind === "rule" && one.rule.name ? <p className="lnRule"><Marked text={one.rule.text} query={query} /></p> : null}
        {one.kind === "rule" ? <Replaced rule={one} /> : null}
        {one.kind === "alarm" ? <><AlarmFew alarm={one} /><AlarmBars alarm={one} /></> : null}
        {one.kind === "edit" ? <EditTable edit={one} /> : null}
        {one.kind === "sample" ? <SampleList sample={one} limit={publications} /> : null}
      </div>
      <div className="lnRest">
        {one.kind === "rule" ? <Facts rule={one} lane={lane} /> : null}
        {texts ? <div className="lnTexts"><Examples check={lane.check} /></div> : null}
        <footer className="lnFoot" ref={foot}>
          {asking && !one.outcome ? (
            <div className="fdReason">
              <label htmlFor={reasonId}>Почему согласовать, если проверка не дала ответа</label>
              <textarea id={reasonId} ref={field} rows={2} maxLength={1000} value={reason} aria-invalid={missing}
                aria-describedby={`${reasonId}-hint`} placeholder="Например, эксперт пять раз поправил это вручную"
                onChange={(event) => { setReason(event.target.value); setMissing(false); }} />
              <p id={`${reasonId}-hint`} role="status">{missing ? "Напишите причину, без неё согласовать нельзя." : null}</p>
            </div>
          ) : null}
          {one.outcome ? <Result one={one} onTakeBack={onTakeBack} /> : !one.can_decide ? (
            <p className="lnNote">Решает администратор.</p>
          ) : (
            <div className="lnChoices">
              {one.kind === "sample" ? <p className="lnNote">Нашли нужную, верните её в ленту кнопкой «Вернуть» в «Отклонённых».</p>
                : one.kind === "reaction" ? <p className="lnNote">Карточку отклик не меняет. Согласны с ним, поправьте её своей отметкой.</p> : null}
              {toLabel ? (
                <Choice icon="list" label="Разметить карточки" hint="После этого откроется «Согласовать»" tone="main" onClick={onLabels} />
              ) : null}
              {actionsFor(one, lane).map((action) => (
                <Choice key={action.id} tone={action.tone} busy={busy} onClick={() => press(action.id)}
                  icon={action.tone === "danger" ? "back" : action.id === "dismiss" || action.id === "reject" ? "cross" : "check"}
                  label={asking && action.id === "approve" ? "Согласовать с причиной" : action.label}
                  hint={action.id === "approve" && lane.state === "reason" && !asking && !lane.watched ? "Спросит причину и начнёт действовать" : action.hint} />
              ))}
            </div>
          )}
        </footer>
      </div>
      {one.kind === "sample" ? null : (
        <div className="lnSide">
          {one.kind === "rule" ? <RuleEvidence rule={one} check={lane.check} open={wide} all={huge} /> : null}
          {one.kind === "alarm" ? <><AlarmReason alarm={one} /><AllShifts alarm={one} open={huge && one.shifts.length <= 12} /></> : null}
          {one.kind === "reaction" ? <Why title="Отклик" text={one.result} /> : null}
          {one.kind === "edit" ? (
            <Why title={`Почему, словами участника${one.author ? ` (${one.author})` : ""}`}
              text={one.details.reason || one.details.comment || "Обоснования нет"} />
          ) : null}
        </div>
      )}
    </div>
  );
}

function Result({ one, onTakeBack }: { one: Decision; onTakeBack: () => void }) {
  const outcome = outcomeOf(one);
  return (
    <p className="lnResult">
      <b><Icon name="check" />{outcome.done}</b>
      {one.can_undo ? <button type="button" className="ghostButton" onClick={onTakeBack}>{outcome.undo}</button> : null}
    </p>
  );
}

function Why({ title, text }: { title: string; text: string }) {
  return <div className="fdCause"><h4>{title}</h4><p className="fdQuote">{text}</p></div>;
}

const CHOICE_TONE = { main: " lnChoiceMain", plain: "", danger: " lnChoiceDanger" };

function Choice({ icon, label, hint, tone, busy = false, onClick }: {
  icon: IconName;
  label: string;
  hint: string;
  tone: Action["tone"];
  busy?: boolean;
  onClick: () => void;
}) {
  return (
    <button type="button" className={`lnChoice${CHOICE_TONE[tone]}`} aria-disabled={busy || undefined} onClick={onClick}>
      <b><Icon name={icon} />{label}</b><span>{hint}</span>
    </button>
  );
}

function Facts({ rule, lane }: { rule: RuleDecision; lane: Lane }) {
  const found = verdict(lane);
  const week = weekEffect(lane.check);
  const fact = (icon: IconName, title: string, text: ReactNode, tone = "") => (
    <div className={tone ? `lnFact lnToned fdTone-${tone}` : "lnFact"}><b><Icon name={icon} size={18} />{title}</b><span>{text}</span></div>
  );
  return (
    <div className="lnFacts">
      {rule.outcome ? null : fact(found.icon, found.label, found.text, found.tone)}
      {fact("bot", "Кого коснётся", effect(rule))}
      {week ? fact("week", "За прошлую неделю", <>{week} {together(lane)}<Moves check={lane.check} /></>) : null}
    </div>
  );
}

// Первый шаг ленты, где решения ждут разметки: одна разметка на все правила агента.
export function LabelsCard({ lane, open, heading, onAnswer, onFinish }: {
  lane: Lane;
  open: boolean;
  heading: Heading;
  onAnswer: (key: string, answer: DiscrepancyAnswer) => void;
  onFinish: () => Promise<boolean>;
}) {
  const [again, setAgain] = useState(false);
  const check = lane.check!;
  const rules = lane.decisions.length;
  const canLabel = lane.decisions.some((one) => one.can_decide);
  const { done, total } = labelled(check);
  const found = verdict(lane);
  const question = (
    <>
      <p className="lnKicker">
        {rules > 1 ? `Одна разметка на ${count(rules, "правило", "правила", "правил")}` : "Разметка одна"}, после неё откроется «Согласовать»
      </p>
      <h3 ref={heading} tabIndex={-1}>Чей ответ верный?</h3>
    </>
  );
  return (
    <div className="lnBody lnKind-labels">
      <div className="lnMain">
        {(open || again) && canLabel ? (
          <LabelStepper check={check} again={again} onAnswer={onAnswer} onFinish={onFinish}>{question}</LabelStepper>
        ) : (
          <>
            {question}
            <p className="lnRule">
              {open ? "Размечает администратор."
                : `Размечено ${done} ${done === total ? plural(done, "карточка", "карточки", "карточек") : `из ${total}`}. ${found.label}. ${found.text}`}
            </p>
            {canLabel ? <button type="button" className="ghostButton" onClick={() => setAgain(true)}>Изменить ответы</button> : null}
          </>
        )}
      </div>
      <div className="lnSide"><CheckedRules lane={lane} /></div>
    </div>
  );
}
