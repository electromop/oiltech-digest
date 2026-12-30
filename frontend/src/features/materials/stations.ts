import type { Material } from "../../api/cabinet";
import type { Tone } from "../feedbackJournal/Chip";
import type { IconName } from "../feedbackJournal/icons";
import { dayMonth, plural } from "../feedbackJournal/wording";

// Путь материала по четырём станциям. Сервер говорит, где материал сейчас и что с ним там; здесь это слова, значок и
// тон каждой станции. Значок станции один и тот же в шапке и в строках, у «Отбора» и балла он тот же, что в «Обратной
// связи»: где материал, видно по значку, месту и подсветке, а не по одному цвету.

export type StationId = "sent" | "otbor" | "score" | "issue";

export const STATIONS: Array<{ id: StationId; icon: IconName; name: string }> = [
  { id: "sent", icon: "inbox", name: "Прислан" },
  { id: "otbor", icon: "funnel", name: "«Отбор»" },
  { id: "score", icon: "gauge", name: "Балл" },
  { id: "issue", icon: "issue", name: "Выпуск" },
];

// Станция в строке: пройдена (done), материал сейчас на ней (now) или она впереди (next).
export type Cell = {
  station: StationId;
  icon: IconName;
  state: "done" | "now" | "next";
  tone: Tone;
  label: string;
  note: string;
};

const WHO = { otbor: "«Отбор» взял", returned: "Администратор вернул", moved: "Администратор перенёс" };
const WHERE: Record<string, string> = { business: " в бизнес-ленту", technology: " в технологии", other: " в «Другое»" };
const monthName = (key: string) =>
  new Date(`${key}-15T12:00:00Z`).toLocaleDateString("ru-RU", { month: "long", timeZone: "UTC" });
const sentence = (text: string) => `${text.charAt(0).toUpperCase()}${text.slice(1)}${/[.!?…]$/.test(text) ? "" : "."}`;

function scoreCell({ score, score_step, category }: Material["progress"]): [string, string] {
  if (score === null) return category === "other" ? ["Без балла", "раздел «Другое» не оценивают"] : ["Балла пока нет", "считает платформа"];
  const shown = Math.round(score);
  const step = score_step ? `${score_step.charAt(0).toUpperCase()}${score_step.slice(1)}` : "";
  return [`${shown} ${plural(shown, "балл", "балла", "баллов")}`, step ? `ступень «${step}»` : ""];
}

// Что с материалом на его станции: тон и пояснение. Само слово («Ждёт выпуска») говорит сервер, оно же в боте.
function current(material: Material): [Tone, string] {
  const { station, state, cause, reason, why, month, open_until } = material.progress;
  if (state === "stopped") {
    if (cause === "reject") return ["bad", why || (reason ? sentence(reason) : "Причину «Отбор» не назвал.")];
    if (cause === "failed") return ["bad", "Материал сохранён, решение за администратором."];
    if (cause === "removed") return ["bad", reason ? sentence(reason) : "Администратор снял материал с лент."];
    return ["muted", "Материал в архиве и в ленты не идёт."];
  }
  if (station === "otbor") return ["info", "обычно это несколько часов"];
  if (station === "score") return state === "skipped" ? ["muted", reason ? sentence(reason) : ""] : ["info", "считает платформа"];
  const issue = month ? monthName(month) : "";
  if (state === "arrived") return ["ok", `вышел за ${issue}`];
  if (state === "marked") return ["ok", `войдёт в выпуск за ${issue}`];
  if (state === "skipped") return ["muted", `выпуск за ${issue} закрыт`];
  return ["info", open_until ? `в выпуск отмечают до ${dayMonth(open_until)}` : `выпуск за ${issue}`];
}

export function cellsOf(material: Material): Cell[] {
  const { progress } = material;
  const at = STATIONS.findIndex((one) => one.id === progress.station);
  const passed: Record<"sent" | "otbor" | "score", () => [string, string]> = {
    // Номер материала называет бот: по нему человек находит здесь то, о чём бот написал.
    sent: () => ["Прислан", `${material.created_at ? `${dayMonth(material.created_at)}, ` : ""}материал №${material.id}`],
    otbor: () => [`${WHO[progress.taken_by]}${WHERE[progress.category ?? ""] ?? ""}`,
      material.signal_id ? `${progress.merged ? "вошёл в карточку" : "карточка"} №${material.signal_id}` : ""],
    score: () => scoreCell(progress),
  };
  const cells = STATIONS.slice(0, at).map(({ id, icon }): Cell => {
    const [label, note] = passed[id as "sent" | "otbor" | "score"]();
    return { station: id, icon, state: "done", tone: "info", label, note };
  });
  const [tone, note] = current(material);
  cells.push({ station: progress.station, icon: STATIONS[at].icon, state: "now", tone, label: progress.label, note });
  // Дальше пути нет у остановленного и пропущенного; у ждущего видно, что впереди.
  if (progress.state !== "waiting") return cells;
  const ahead: Record<string, string> = { score: "поставит платформа", issue: "отметят эксперты" };
  return [...cells, ...STATIONS.slice(at + 1).map(({ id, icon, name }): Cell => (
    { station: id, icon, state: "next", tone: "muted", label: name, note: ahead[id] ?? "" }))];
}

// Ждёт ли материал платформу: пока ждёт, список обновляется сам.
export const waitsForPlatform = ({ progress }: Material) => progress.state === "waiting" && progress.station !== "issue";
