import { useState } from "react";
import type {
  DiscrepancyAnswer, JournalCheck, JournalCheckSample, JournalEntry, JournalFlow, JournalRule,
} from "../../api/feedbackJournal";

// Правило эксперта и проверка набора агента в строке журнала ОС: что предлагается какому агенту и шагу, что уточняет,
// сводит или снимает; что показала проверка набора на эталоне ОС (сдвиги к эталону и от него, итог по тесту Макнемара
// и вероятность большего перевеса случайно) и на выборке потока (сколько решений агента за неделю поменяется и куда);
// у «Сути и перевода» «было / стало» без числа, у поиска сверка повторного поиска с ТОП-списком темы. Расхождения
// потока администратор размечает (верно новое, верно прежнее, оба неверны): ответы идут в тест, итог и числа теста
// считает сервер без моделей.

const RULE_KINDS: Record<string, string> = {
  new: "Добавить правило",
  refine: "Уточнить правило",
  merge: "Свести правила",
  remove: "Снять правило",
};

// «на 3 карточках, 4 отметках» (недельный список правил: на чём стоит предложение).
function basisLine(cards: number, marks: number): string {
  const word = (count: number, one: string, few: string, many: string) => {
    const tail = count % 100;
    if (tail >= 11 && tail <= 14) return many;
    return count % 10 === 1 ? one : count % 10 >= 2 && count % 10 <= 4 ? few : many;
  };
  return `на ${cards} ${word(cards, "карточке", "карточках", "карточках")}, ${marks} ${word(marks, "отметке",
    "отметках", "отметках")}`;
}

const VALUE_LABELS: Record<string, string> = {
  accept: "брать",
  reject: "не брать",
  business: "бизнес",
  technology: "технология",
  other: "другое",
  strong: "сильный",
  useful: "полезный",
  watch: "наблюдать",
  weak: "слабый",
  true: "одно событие",
  false: "разные события",
};

const CHECK_STATE: Record<string, string> = {
  queued: "Проверка набора идёт: итог появится в журнале.",
  postponed: "Проверка набора отложена.",
  failed: "Проверка набора не выполнена.",
};

const VERDICT_TONE: Record<string, string> = { better: "ok", worse: "warn", unseen: "info" };
const SIDE: Record<string, string> = { toward: "к эталону", away: "от эталона" };
const ANSWERS: Array<[DiscrepancyAnswer, string]> = [["new", "Верно новое"], ["old", "Верно прежнее"],
  ["neither", "Оба неверны"]];

// Доля в процентах по-русски: 7, 6,3.
export function percent(value: number): string {
  return String(Math.round(value * 10) / 10).replace(".", ",");
}

// «1 раз», «2 раза», «5 раз».
function times(count: number): string {
  const tail = count % 100;
  return count % 10 >= 2 && count % 10 <= 4 && (tail < 12 || tail > 14) ? "раза" : "раз";
}

export function valueLabel(value: unknown): string {
  if (value === null || value === undefined || value === "") return "нет ответа";
  const text = String(value);
  return VALUE_LABELS[text] ?? text;
}

// Где действует правило: шаг, категория, тема поиска (строка журнала и набор правил агента).
export function ruleWhere(rule: JournalRule): string {
  return [rule.step_label, rule.category_label ? `категория «${rule.category_label}»` : null,
    rule.topic ? `тема «${rule.topic}»` : null].filter(Boolean).join(" · ");
}

export function RuleSummary({ rule, ruleKind, replaced, proposed, basis }: {
  rule: JournalRule;
  ruleKind?: string;
  replaced?: Array<JournalRule & { id: number }>;
  proposed?: JournalRule | null;
  basis?: Pick<JournalEntry, "cards" | "marks" | "quotes" | "against" | "dropped_marks">;
}) {
  const where = ruleWhere(rule);
  const removing = ruleKind === "remove";
  return (
    <div className="ruleSummary" aria-label="Правило">
      <p className="metaText">
        {RULE_KINDS[ruleKind ?? "new"] ?? ruleKind} для агента {rule.agent_label}: {where}
        {basis?.cards ? ` · ${basisLine(basis.cards, basis.marks ?? 0)}` : ""}
        {basis?.dropped_marks ? `; номеров отметок не из разметок этой ошибки отброшено: ${basis.dropped_marks}` : ""}
      </p>
      {removing ? <p className="metaText">Перестанет действовать:</p> : null}
      <p className="ruleText">{rule.text}</p>
      {proposed && proposed.text !== rule.text ? (
        <p className="metaText">Разбор ОС предлагал: {proposed.text}</p>
      ) : null}
      {replaced?.length && !removing ? (
        <ul className="journalLines" aria-label="Прежний текст">
          {replaced.map((one) => <li key={one.id}>Было, правило №{one.id}: {one.text}</li>)}
        </ul>
      ) : null}
      {removing && basis?.against?.length ? (
        <p className="metaText">Противоречат отметки: {basis.against.map((one) => `№${one}`).join(", ")}</p>
      ) : null}
      {basis?.quotes?.length ? (
        <ul className="journalLines" aria-label="Цитаты отметок">
          {basis.quotes.map((quote) => <li key={quote}>«{quote}»</li>)}
        </ul>
      ) : null}
    </div>
  );
}

export function CheckSummary({ check }: { check: JournalCheck | null | undefined }) {
  if (!check) return <p className="metaText">Проверки набора ещё не было.</p>;
  if (check.status !== "done") {
    return (
      <p className="metaText" aria-label="Автопроверка">
        {CHECK_STATE[check.status] ?? check.status}{check.note ? ` Причина: ${check.note}.` : ""}
      </p>
    );
  }
  const labeled = check.labeled ?? { new: 0, old: 0, neither: 0 };
  const marked = labeled.new + labeled.old + labeled.neither;
  return (
    <div className="ruleCheck" aria-label="Автопроверка">
      <p>
        <span className={`miniPill ${VERDICT_TONE[check.verdict ?? "unseen"] ?? "info"}`}>
          {check.verdict_label ?? "эффект не виден"}
        </span>
        {check.no_count ? (
          <span className="metaText"> Числа нет: сравните «было / стало» с текстом эксперта.</span>
        ) : (
          <span className="metaText">
            {" "}к эталону: {check.toward} · от эталона: {check.away} · без изменений: {check.unchanged} · строк
            эталона ОС: {check.rows}
          </span>
        )}
      </p>
      {marked ? (
        <p className="metaText">
          С разметкой расхождений потока (верно новое {labeled.new}, верно прежнее {labeled.old}, оба неверны{" "}
          {labeled.neither}) в тесте: к эталону {check.toward_total}, от эталона {check.away_total}.
          {check.relabeled ? ` Разметку меняли ${check.relabeled} ${times(check.relabeled)}.` : ""}
        </p>
      ) : null}
      {!check.no_count ? (
        <p className="metaText">
          {check.p !== null && check.p_side
            ? `Перевес ${SIDE[check.p_side]}: случайно такой получается с вероятностью ${percent(check.p * 100)}% `
              + `(итог «лучше» или «хуже» при ${percent(check.level_pct ?? 10)}% и меньше).`
            : `Сдвигов меньше ${check.min_shifts ?? 4}: вывода нет.`}
        </p>
      ) : null}
      {check.errors ? <p className="metaText">Прогоны не ответили на строк эталона: {check.errors}.</p> : null}
      {check.baseline && !check.no_count && !check.search ? (
        <p className="metaText">
          Ответ без новых правил: из принятых решений {check.baseline.accepted}, посчитан заново {check.baseline.computed}.
        </p>
      ) : null}
      {check.note ? <p className="metaText">{check.note}</p> : null}
      <Samples check={check} />
    </div>
  );
}

export function FlowSummary({ flow }: { flow: JournalFlow | null | undefined }) {
  if (!flow) return null;
  if (flow.no_count) {
    return (
      <div className="ruleCheck" aria-label="Выборка потока">
        <p className="metaText">Последние тексты агента с новым набором правил (числа нет):</p>
        <ul className="journalLines" aria-label="Тексты потока: было и стало">
          {(flow.texts ?? []).map((one) => (
            <li key={`${one.signal_id}-${one.field}`}>
              <span className="metaText">№{one.signal_id} {one.label}</span>
              <br />Было: {one.before}
              <br />Стало: {one.after}
            </li>
          ))}
        </ul>
      </div>
    );
  }
  const examples = flow.examples ?? [];
  return (
    <div className="ruleCheck" aria-label="Выборка потока">
      <p>
        {flow.sample_pct !== undefined && flow.sample_pct !== flow.pct
          ? `Поменяется ${flow.changed ?? 0} из ${flow.total ?? 0} решений выборки за неделю (${percent(flow.sample_pct)}%),`
            + ` по всему потоку недели около ${percent(flow.pct ?? 0)}%`
          : `Поменяется ${flow.changed ?? 0} из ${flow.total ?? 0} решений агента за неделю (${percent(flow.pct ?? 0)}%)`}
      </p>
      {flow.moves?.length ? (
        <ul className="journalLines" aria-label="Куда сдвинутся решения">
          {flow.moves.map((move) => <li key={`${move.before}-${move.after}`}>{move.before} → {move.after}: {move.count}</li>)}
        </ul>
      ) : null}
      {examples.length ? <p className="metaText">Примеры «было / стало»:</p> : null}
      {examples.length ? (
        <ul className="journalLines" aria-label="Было и стало в потоке">
          {examples.map((one) => (
            <li key={one.key}>№{one.signal_id} {one.label}: {one.before} → {one.after}</li>
          ))}
        </ul>
      ) : null}
      {flow.errors ? <p className="metaText">Не посчитано из-за сбоя прогона: {flow.errors}</p> : null}
    </div>
  );
}

export type DiscrepancyLabel = { key: string; answer: DiscrepancyAnswer };

// Разметка расхождений выборки потока: у каждого, какое решение верно; сохранить можно, когда отмечены все (сервер
// частичную разметку не принимает). Новая разметка заменяет прежнюю целиком.
export function DiscrepancyLabels({ check, busy, onLabel }: {
  check: JournalCheck;
  busy: boolean;
  onLabel: (checkId: number, labels: DiscrepancyLabel[]) => void;
}) {
  const shown = check.flow?.discrepancies ?? [];
  const [answers, setAnswers] = useState<Record<string, DiscrepancyAnswer>>(check.labels ?? {});
  if (!shown.length) return null;
  const complete = shown.every((one) => one.key in answers);
  const before = Object.keys(check.labels ?? {}).length > 0;
  return (
    <fieldset className="ruleLabels" aria-label="Разметка расхождений">
      <legend className="journalLabel">
        Сдвиг потока большой: у каждого расхождения отметьте, какое решение верно. «Верно новое» пойдёт в тест к
        эталону, «верно прежнее» от эталона, «оба неверны» не сдвиг.
      </legend>
      {shown.map((one) => (
        <div key={one.key} className="ruleLabel" role="radiogroup" aria-label={`№${one.signal_id} ${one.label}`}>
          <span>№{one.signal_id} {one.label}: {one.before} → {one.after}</span>
          {ANSWERS.map(([value, label]) => (
            <label key={value} className="checkboxRow">
              <input type="radio" name={`label-${check.id}-${one.key}`} checked={answers[one.key] === value}
                onChange={() => setAnswers({ ...answers, [one.key]: value })} />
              <span>{label}</span>
            </label>
          ))}
        </div>
      ))}
      <button type="button" className="primaryButton compactButton" disabled={busy || !complete}
        onClick={() => onLabel(check.id, shown.map((one) => ({ key: one.key, answer: answers[one.key] })))}>
        {before ? "Сохранить новую разметку" : "Сохранить разметку"}
      </button>
    </fieldset>
  );
}

function Samples({ check }: { check: JournalCheck }) {
  if (!check.samples.length) return null;
  if (check.no_count) {
    return (
      <table className="journalChanges" aria-label="Было и стало">
        <thead><tr><th>Карточка</th><th>Текст эксперта</th><th>Было (без правила)</th><th>Стало (с правилом)</th></tr></thead>
        <tbody>
          {check.samples.map((sample, index) => (
            <tr key={`${sample.signal_id}-${sample.field ?? index}`}>
              <td>№{sample.signal_id} {sample.label}</td>
              <td>{sample.expert}</td>
              <td>{valueLabel(sample.before)}</td>
              <td>{valueLabel(sample.after)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    );
  }
  if (check.search) {
    return (
      <table className="journalChanges" aria-label="ТОП-список темы">
        <thead><tr><th>Карточка ТОП-списка</th><th>С подсказками</th><th>Без подсказок</th></tr></thead>
        <tbody>
          {check.samples.map((sample) => (
            <tr key={sample.signal_id}>
              <td>№{sample.signal_id} {sample.label}</td>
              <td>{sample.with ? "найдена" : "не найдена"}</td>
              <td>{sample.without ? "найдена" : "не найдена"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    );
  }
  return (
    <table className="journalChanges" aria-label="Решения, которые сдвинулись">
      <thead><tr><th>Карточка</th><th>Эталон</th><th>Без правила</th><th>С правилом</th><th>Сдвиг</th></tr></thead>
      <tbody>
        {check.samples.map((sample: JournalCheckSample, index) => (
          <tr key={`${sample.signal_id}-${sample.field ?? index}`}>
            <td>№{sample.signal_id} {sample.label}</td>
            <td>{valueLabel(sample.expected)}</td>
            <td>{valueLabel(sample.before)}</td>
            <td>{valueLabel(sample.after)}</td>
            <td>{sample.direction === "toward" ? "к эталону" : sample.direction === "away" ? "от эталона" : "без изменений"}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
