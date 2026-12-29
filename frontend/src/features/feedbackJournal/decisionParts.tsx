import { useState, type ReactNode } from "react";
import type { AlarmDecision, Check, EditDecision, RuleDecision, SampleDecision } from "../../api/feedbackJournal";
import { Basis, BasisLink, CardNumber } from "./cards";
import { Icon } from "./icons";
import { strongest, type Lane } from "./lanes";
import { useRevealed } from "./useRevealed";
import { count, percent } from "./wording";

// Содержание решения по частям: прежний текст, основания, как писал и как напишет, проверка, сдвиги, правка, выборка.

// Прежний текст у «Уточнить» и «Свести»: согласование заменит его.
export function Replaced({ rule }: { rule: RuleDecision }) {
  if (!rule.replaced.length || rule.rule_kind === "remove") return null;
  return (
    <div className="fdWas">
      <b>Сейчас действует</b>
      {rule.replaced.map((one) => <p key={one.id}>{one.text}</p>)}
    </div>
  );
}

export const plainValue = (text: string) => text.replace(/^(Тема|Дата события|Тип события|Регион): /, "");
// В плашке хватает начала темы: «Рынок», «Добыча», «Промысловая инфраструктура».
const brief = (text: string) => (/^Тема: /.test(text) ? plainValue(text).split(/,| \/ /)[0] : plainValue(text));

export function Moves({ check, limit = 3 }: { check: Check | null; limit?: number }) {
  const moves = check?.flow?.moves ?? [];
  if (!moves.length) return null;
  const rest = moves.slice(limit).reduce((sum, move) => sum + move.count, 0);
  return (
    <span className="fdMoves">
      {moves.slice(0, limit).map((move) => (
        <span className="fdMove" key={`${move.before}-${move.after}`}>
          {brief(move.before)}<Icon name="arrow" size={12} />{brief(move.after)}<b>{move.count}</b>
        </span>
      ))}
      {rest ? <span className="fdMove">ещё <b>{rest}</b></span> : null}
    </span>
  );
}

const quotesTitle = (rule: RuleDecision) => `${rule.rule_kind === "remove" ? "Почему снять" : "Откуда правило"}, ${
  count(rule.marks, "отметка", "отметки", "отметок")} эксперта на ${count(rule.cards, "карточке", "карточках", "карточках")}`;

export function Examples({ check }: { check: Check | null }) {
  const [index, setIndex] = useState(0);
  const texts = (check?.flow?.texts ?? []).filter((one) => one.before !== one.after);
  const one = texts[index % Math.max(1, texts.length)];
  if (!one) return null;
  return (
    <div className="fdCompare">
      <p className="fdCompareHead">
        <b>Как писал и как напишет</b><span><CardNumber id={one.signal_id} /> {one.label}</span>
        {texts.length > 1 ? (
          <button type="button" className="fdLink" onClick={() => setIndex((value) => (value + 1) % texts.length)}>
            Другой пример, {(index % texts.length) + 1} из {texts.length}
          </button>
        ) : null}
      </p>
      <div className="fdCompareTexts">
        <div className="fdBeforeAfter"><b>Было</b><p>{one.before}</p></div>
        <div className="fdBeforeAfter fdAfter"><b>Стало</b><p>{one.after}</p></div>
      </div>
    </div>
  );
}

const VALUES: Record<string, string> = { accept: "брать", reject: "не брать", business: "бизнес", technology: "технология",
  other: "другое", strong: "сильный", useful: "полезный", watch: "наблюдать", weak: "слабый", true: "одно событие",
  false: "разные события" };
const word = (value: unknown) => (value === null || value === undefined || value === "" ? "нет ответа" : VALUES[String(value)] ?? String(value));

function CheckDetails({ check }: { check: Check | null }) {
  if (!check) return <p>Проверки ещё не было.</p>;
  const samples = check.samples.filter((one) => one.direction);
  return (
    <div className="fdDetails">
      <ul>
        {check.rows ? <li>Сравнили {count(check.rows, "карточку", "карточки", "карточек")} с оценкой эксперта</li> : null}
        {check.rows && !check.no_count ? <li>Ближе стали {check.toward_total}, дальше {check.away_total}, без перемен {check.unchanged}</li> : null}
        {check.p !== null ? <li>Случайно такой перевес выходит в {percent(check.p * 100)} случаев</li> : null}
        {check.flow?.errors ? <li>Не посчитали {check.flow.errors}, агент не ответил</li> : null}
      </ul>
      {samples.length ? (
        <table>
          <thead><tr><th>Карточка</th><th>Эксперт</th><th>Было</th><th>Стало</th></tr></thead>
          <tbody>
            {samples.slice(0, 8).map((one, index) => (
              <tr key={`${one.signal_id}-${index}`}>
                <td><CardNumber id={one.signal_id} /> {one.label}</td><td>{word(one.expected)}</td><td>{word(one.before)}</td>
                <td className={one.direction === "toward" ? "fdCloser" : "fdFarther"}>{word(one.after)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}
    </div>
  );
}

function Fold({ title, open, children }: { title: string; open: boolean; children: ReactNode }) {
  return <details className="fdFold" open={open}><summary><Icon name="down" size={18} />{title}</summary><div>{children}</div></details>;
}

// open: есть место, отметки раскрыты сразу; all: большой экран, раскрыты и подробности проверки.
export function RuleEvidence({ rule, check, open, all }: { rule: RuleDecision; check: Check | null; open: boolean; all: boolean }) {
  return (
    <>
      <Fold title={quotesTitle(rule)} open={open}>
        <Basis items={rule.basis} limit={all ? 4 : 2} title={`Откуда правило «${rule.rule.name ?? rule.rule.text}»`} /></Fold>
      <Fold title="Подробности проверки" open={all}><CheckDetails check={check} /></Fold>
    </>
  );
}

// Правила, которые проверяет одна разметка: видно, ради чего она.
export function CheckedRules({ lane }: { lane: Lane }) {
  const rules = lane.decisions as RuleDecision[];
  return (
    <Fold title={`Что проверяем, ${count(rules.length, "правило", "правила", "правил")}`} open>
      <ol className="fdRulesList">
        {rules.map(({ key, rule }) => <li key={key}>{rule.name ? <b>{rule.name}</b> : null}<p>{rule.text}</p></li>)}
      </ol>
    </Fold>
  );
}

// --- Предупреждение сторожа ------------------------------------------------------------------------------------------

export function AlarmBars({ alarm }: { alarm: AlarmDecision }) {
  const [main] = strongest(alarm);
  if (!main) return null;
  const { windows } = alarm;
  const top = Math.max(main.before, main.after) * 1.05 || 1;
  const value = (number: number) => (main.unit ? percent(number) : String(number).replace(".", ","));
  // У поиска доля это новости за прогон, у остальных агентов решения из всех.
  const search = alarm.agent === "search";
  const row = (label: string, share: number, given: number, of: number, tone: string, when: string) => (
    <div className={`fdBar ${tone}`}>
      <span>{label}</span>
      <i><i style={{ width: `${(share / top) * 100}%` }} /></i>
      <b>{value(share)}</b>
      <small>
        {search ? `${count(given, "новость", "новости", "новостей")}, ${count(of, "прогон", "прогона", "прогонов")}`
          : `${given.toLocaleString("ru-RU")} из ${count(of, "решения", "решений", "решений")}`} {when}
      </small>
    </div>
  );
  return (
    <div className="fdBars">
      <div>
        {alarm.shifts.length > 3 ? <p className="fdBarTitle">Сильнее всего сдвинулся {main.label}, всего сдвигов {alarm.shifts.length}</p> : null}
        {row("Было", main.before, main.before_count, windows.before ?? 0, "fdBarBefore", `за ${windows.days ?? 14} дней до правил`)}
        {row("Стало", main.after, main.after_count, windows.after ?? 0, "fdBarAfter", "после них")}
      </div>
    </div>
  );
}

export function AlarmReason({ alarm }: { alarm: AlarmDecision }) {
  const { stops = [], returns = [] } = alarm.rollback ?? {};
  // Новых правил нет: сдвиг начался после того, как прежнее убрали.
  const rules = stops.length ? stops : returns;
  if (!rules.length) return null;
  const many = rules.length > 1;
  return (
    <div className="fdCause">
      <h4>{stops.length ? (many ? "Правила, после которых начался сдвиг" : "Правило, после которого начался сдвиг")
        : many ? "Правила, которые убрали перед сдвигом" : "Правило, которое убрали перед сдвигом"}</h4>
      {rules.map((rule) => (
        <div className="fdQuote" key={rule.id}>
          <p>{rule.text}</p>
          <BasisLink marks={rule.event_ids} quotes={rule.quotes} title={`Откуда правило «${rule.name ?? rule.text}»`} />
        </div>
      ))}
    </div>
  );
}

export function AlarmFew({ alarm }: { alarm: AlarmDecision }) {
  const after = alarm.windows.after ?? 0;
  if (after >= 100) return null;
  return (
    <div className="fdVerdict fdTone-warn">
      <b><Icon name="alert" />Мало решений</b>
      <p>После новых правил агент {alarm.agent === "search" ? "искал" : "решил"} всего {count(after, "раз", "раза", "раз")}.</p>
    </div>
  );
}

export function AllShifts({ alarm, open }: { alarm: AlarmDecision; open: boolean }) {
  if (alarm.shifts.length <= 3) return null;
  return (
    <Fold title={`Все сдвиги, ${alarm.shifts.length}`} open={open}>
      <table>
        <thead><tr><th>Что ставит</th><th>Было</th><th>Стало</th></tr></thead>
        <tbody>{strongest(alarm).map((one) => (
          <tr key={one.key}><td>{one.label}</td><td>{percent(one.before)}</td><td>{percent(one.after)}</td></tr>
        ))}</tbody>
      </table>
    </Fold>
  );
}

// --- Правка участника и выборка --------------------------------------------------------------------------------------

export function EditTable({ edit }: { edit: EditDecision }) {
  const touched = edit.changes.filter((one) => one.admin_changed && one.field !== "removed").map((one) => `«${one.label}»`);
  const judged = edit.changes.some((one) => one.admin_changed && one.field === "removed");
  return (
    <>
      <table>
        <thead><tr><th>Поле</th><th>Сейчас</th><th>Станет</th></tr></thead>
        <tbody>{edit.changes.map((one) => (
          <tr key={one.field}>
            <td>{one.label}</td><td>{one.previous || "нет"}</td><td><b>{one.shown ?? one.text}</b></td>
          </tr>
        ))}</tbody>
      </table>
      {touched.length ? (
        <p className="lnNote">
          После отметки участника администратор уже менял {touched.length > 1 ? "поля" : "поле"} {touched.join(", ")}.
        </p>
      ) : null}
      {judged ? <p className="lnNote">После отметки участника администратор уже решал, убирать ли карточку.</p> : null}
      {edit.refused.map((one) => <p className="lnNote" key={one.field}>{one.label} не изменится, {one.reason}.</p>)}
    </>
  );
}

export function SampleList({ sample, limit }: { sample: SampleDecision; limit: number }) {
  const rows = sample.publications;
  const [all, setAll] = useState(false);
  const { box, focusFrom } = useRevealed<HTMLOListElement>("li small button");
  return (
    <>
      <ol className="fdSample" ref={box}>
        {(all ? rows : rows.slice(0, limit)).map((one) => (
          <li key={one.signal_id}>
            {one.url ? <a href={one.url} target="_blank" rel="noopener noreferrer">{one.title}</a> : one.title}
            <small><CardNumber id={one.signal_id} title="Отклонённая публикация" /> {one.reason}</small>
          </li>
        ))}
      </ol>
      {!all && rows.length > limit ? (
        <button type="button" className="fdLink" onClick={() => { setAll(true); focusFrom(limit); }}>Показать все {rows.length}</button>
      ) : null}
    </>
  );
}
