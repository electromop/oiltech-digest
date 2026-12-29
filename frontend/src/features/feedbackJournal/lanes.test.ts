import { describe, expect, it } from "vitest";
import type { Check, RuleDecision } from "../../api/feedbackJournal";
import { check, edit, rule } from "./feedbackTestServer";
import { buildLanes, verdict } from "./lanes";

// Слова о проверке: числа согласованы с существительными, иначе вывод читается как ошибка.
const say = (approval: Partial<NonNullable<RuleDecision["approval"]>>, fields: Partial<Check>, rules = 1, decided = false) => {
  const decisions = Array.from({ length: rules }, (_, index) => rule(index + 1, `Правило ${index + 1}`, decided
    ? { approval: null, outcome: { id: "dismiss", at: null, by: null, reason: null } }
    : { approval: { verdict: "unseen", allowed: true, needs_reason: false, labels_needed: 0, ...approval } }));
  const [lane] = buildLanes({ checks: { 5: check(5, fields) }, decisions, edits_later: 0 });
  const { label, text } = verdict(lane);
  return `${label}. ${text}`;
};
const answered = (total: number, answers: Record<string, "new" | "old" | "neither">): Partial<Check> => ({ answers,
  flow: { total: 38, changed: 12, discrepancies: Array.from({ length: total }, (_, index) => (
    { key: `flow:${index}`, signal_id: index, label: "", before: "брать", after: "не брать" })) } });

it("правок больше, чем пришло за раз: лента говорит, сколько придёт следом", () => {
  const note = (later: number) => buildLanes({ checks: {}, decisions: [edit(7)], edits_later: later })[0].note;
  expect([note(0), note(3)]).toEqual(["изменят карточку, если принять", "ещё 3 правки следом за этими"]);
});

describe("что показала проверка", () => {
  it("за и против", () => {
    expect(say({ verdict: "better" }, { rows: 21, toward_total: 1, away_total: 0 }))
      .toBe("Проверка за. С этим правилом ближе к эксперту стал 1 ответ из 21, дальше 0.");
    expect(say({ verdict: "worse", allowed: false }, { verdict: "worse", rows: 150, toward_total: 2, away_total: 9 }))
      .toBe("Проверка против. С этим правилом ближе к эксперту стали 2 ответа из 150, дальше 9.");
  });

  it("правила агента мерили вместе: против набора, а не каждого из них", () => {
    expect(say({ verdict: "worse", allowed: false }, { verdict: "worse", rows: 150, toward_total: 2, away_total: 9 }, 7)).toBe(
      "Проверка против. Со всеми 7 новыми правилами сразу ближе к эксперту стали 2 ответа из 150, дальше 9. Отклоните лишние, остальные подождут следующего разбора.");
  });

  it("размеченные карточки входят в число ответов", () => {
    expect(say({ verdict: "better" }, { rows: 5, toward_total: 9, away_total: 2,
      ...answered(12, Object.fromEntries(Array.from({ length: 12 }, (_, index) => [`flow:${index}`, index < 9 ? "new" : "old"]))) }))
      .toBe("Проверка за. С этим правилом ближе к эксперту стали 9 ответов из 17, дальше 2.");
  });

  it("правила уже решены, а итог проверки остался каким был", () => {
    expect(say({}, { verdict: "worse", rows: 150, toward_total: 2, away_total: 9 }, 1, true))
      .toBe("Проверка против. С этим правилом ближе к эксперту стали 2 ответа из 150, дальше 9.");
    expect(say({}, { verdict: "unseen", rows: 150, toward_total: 1, away_total: 1, ...answered(12, { "flow:0": "new" }) }, 1, true))
      .toBe("Проверка не дала ответа. Ближе к эксперту стал 1 ответ из 150, дальше 1. Для вывода этого мало.");
  });

  it("ответа не дала или сначала разметка", () => {
    expect(say({ needs_reason: true }, { verdict: "unseen", rows: 1, toward_total: 0, away_total: 0 }))
      .toBe("Проверка не дала ответа. Ближе к эксперту стали 0 ответов из 1, дальше 0. Для вывода этого мало.");
    const discrepancies = [101, 102].map((id) => ({ key: `flow:${id}`, signal_id: id, label: "", before: "брать", after: "не брать" }));
    expect(say({ labels_needed: 2 }, { verdict: "unseen", flow: { total: 21, changed: 3, discrepancies } })).toBe(
      "Сначала разметка. За неделю поменялись бы 3 решения из 21, а оценок эксперта для вывода мало. Посмотрите 2 карточки, и проверка пересчитается.");
  });
});
