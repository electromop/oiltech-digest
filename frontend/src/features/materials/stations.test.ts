import { describe, expect, it } from "vitest";
import type { MaterialProgress } from "../../api/cabinet";
import { material, READY, WAITING } from "./materialsTestSupport";
import { cellsOf, waitsForPlatform } from "./stations";

// Путь материала: что пройдено, где он сейчас и что впереди. Слово о нынешней станции приходит с сервера.
const path = (progress: MaterialProgress, changes = {}) => cellsOf(material({ progress, ...changes })).map((cell) => [cell.state, cell.label, cell.note]);
const now = (changes: Partial<MaterialProgress>) => {
  const cell = cellsOf(material({ progress: { ...READY, ...changes } })).find((one) => one.state === "now")!;
  return [cell.station, cell.tone, cell.note];
};

describe("путь материала", () => {
  it("только прислан: «Отбор» читает, балл и выпуск впереди", () => {
    expect(path(WAITING)).toEqual([
      ["done", "Прислан", "20\u00a0декабря, материал №1"], ["now", "«Отбор» читает", "обычно это несколько часов"],
      ["next", "Балл", "поставит платформа"], ["next", "Выпуск", "отметят эксперты"],
    ]);
  });

  it("оценён и ждёт отметки: у каждой пройденной станции видно, чем кончилась", () => {
    expect(path(READY)).toEqual([
      ["done", "Прислан", "20\u00a0декабря, материал №1"], ["done", "«Отбор» взял в технологии", "карточка №15"],
      ["done", "72 балла", "ступень «Полезный»"], ["now", "Ждёт выпуска", "в выпуск отмечают до 10\u00a0января"],
    ]);
  });

  it.each([
    [{ taken_by: "returned" }, "Администратор вернул в технологии", "карточка №15"],
    [{ taken_by: "moved", category: "business" }, "Администратор перенёс в бизнес-ленту", "карточка №15"],
    [{ merged: true }, "«Отбор» взял в технологии", "вошёл в карточку №15"],
    [{ category: null }, "«Отбор» взял", "карточка №15"],
  ] as Array<[Partial<MaterialProgress>, string, string]>)("кто взял материал: %j", (changes, label, note) => {
    expect(path({ ...READY, ...changes })[1]).toEqual(["done", label, note]);
  });

  it.each([
    [{ category: "technology" }, ["done", "Балла пока нет", "считает платформа"]],
    [{ category: "other" }, ["done", "Без балла", "раздел «Другое» не оценивают"]],
  ] as Array<[Partial<MaterialProgress>, string[]]>)("отмечен в выпуск без балла: %j", (changes, expected) => {
    expect(path({ ...READY, state: "marked", score: null, ...changes })[2]).toEqual(expected);
  });

  it("остановка кончает путь: станций впереди нет, причина названа", () => {
    expect(path({ ...WAITING, state: "stopped", label: "«Отбор» не взял", cause: "reject", why: "Общая статистика." })).toEqual([
      ["done", "Прислан", "20\u00a0декабря, материал №1"], ["now", "«Отбор» не взял", "Общая статистика."]]);
  });

  it.each([
    [{ station: "otbor", state: "stopped", cause: "reject", why: null, reason: "не о нефтесервисе" }, ["otbor", "bad", "Не о нефтесервисе."]],
    [{ station: "otbor", state: "stopped", cause: "reject", why: null, reason: null }, ["otbor", "bad", "Причину «Отбор» не назвал."]],
    [{ station: "otbor", state: "stopped", cause: "failed" }, ["otbor", "bad", "Материал сохранён, решение за администратором."]],
    [{ station: "otbor", state: "stopped", cause: "removed", reason: "повтор" }, ["otbor", "bad", "Повтор."]],
    [{ station: "otbor", state: "stopped", cause: "archived" }, ["otbor", "muted", "Материал в архиве и в ленты не идёт."]],
    [{ station: "score", state: "waiting" }, ["score", "info", "считает платформа"]],
    [{ station: "score", state: "skipped", category: "other", reason: "раздел «Другое» не оценивают" }, ["score", "muted", "Раздел «Другое» не оценивают."]],
    [{ state: "marked" }, ["issue", "ok", "войдёт в выпуск за декабрь"]],
    [{ state: "arrived", month: "2026-11" }, ["issue", "ok", "вышел за ноябрь"]],
    [{ state: "skipped", month: "2026-10" }, ["issue", "muted", "выпуск за октябрь закрыт"]],
  ] as Array<[Partial<MaterialProgress>, string[]]>)("%j", (changes, expected) => {
    expect(now(changes)).toEqual(expected);
  });

  it("список обновляется сам, пока материал ждёт платформу, а не экспертов", () => {
    expect([WAITING, { ...READY, station: "score" as const, state: "waiting" as const }, READY].map((progress) => waitsForPlatform(material({ progress })))).toEqual([true, true, false]);
  });
});
