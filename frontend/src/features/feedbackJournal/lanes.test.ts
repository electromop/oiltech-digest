import { describe, expect, it } from "vitest";
import type { Check, RuleDecision } from "../../api/feedbackJournal";
import { check, rule } from "./feedbackTestServer";
import { buildLanes, verdict } from "./lanes";

// Слова о проверке: числа согласованы с существительными, иначе вывод читается как ошибка.
const say = (approval: Partial<NonNullable<RuleDecision["approval"]>>, fields: Partial<Check>) => {
  const [lane] = buildLanes({ checks: { 5: check(5, fields) }, decisions: [rule(1, "Рядовые контракты",
    { approval: { verdict: "unseen", allowed: true, needs_reason: false, labels_needed: 0, ...approval } })] });
  return verdict(lane).text;
};

describe("что показала проверка", () => {
  it("за и против", () => {
    expect(say({ verdict: "better" }, { rows: 21, toward_total: 1, away_total: 0 })).toBe("Из 21 ответа 1 стал ближе к эксперту, 0 дальше.");
    expect(say({ verdict: "better" }, { rows: 150, toward_total: 17, away_total: 2 })).toBe("Из 150 ответов 17 стали ближе к эксперту, 2 дальше.");
    expect(say({ verdict: "worse", allowed: false }, { toward_total: 2, away_total: 9 })).toBe("С этим правилом 2 ответа стали ближе к эксперту, 9 дальше.");
  });

  it("ответа не дала или сначала разметка", () => {
    expect(say({ needs_reason: true }, { rows: 1, toward_total: 0, away_total: 0 }))
      .toBe("Из 1 ответа ближе к эксперту стали 0, дальше 0. Для вывода этого мало.");
    const discrepancies = [101, 102].map((id) => ({ key: `flow:${id}`, signal_id: id, label: "", before: "брать", after: "не брать" }));
    expect(say({ labels_needed: 2 }, { flow: { total: 21, changed: 3, discrepancies } })).toBe(
      "За неделю поменялись бы 3 решения из 21, а оценок эксперта для вывода мало. Посмотрите 2 карточки, и проверка пересчитается.");
  });
});
