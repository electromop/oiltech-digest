import type { Material } from "../../api/cabinet";
import type { UploadedDocument } from "../../api/types";
import { isDocumentPending } from "../documents/documentUtils";
import type { Tone } from "../feedbackJournal/Chip";
import { Icon, type IconName } from "../feedbackJournal/icons";
import { count } from "../feedbackJournal/wording";
import { cellsOf, STATIONS } from "./stations";

// Путь материала, подсказка рядом с ним. Коротко: четыре значка в строку и словами, где он сейчас. Подробно: шаги по
// порядку, у каждого что произошло.

export function Trail({ material }: { material: Material }) {
  const cells = cellsOf(material);
  const now = cells.find((cell) => cell.state === "now")!;
  return (
    <span className={`mlTrail fdTone-${now.tone}`}>
      <span className="mlDots" aria-hidden="true">
        {STATIONS.map(({ id, icon }) => {
          const state = cells.find((cell) => cell.station === id)?.state ?? "next";
          return <span key={id} className={`mlDot mlDot-${state}`}><Icon name={icon} size={14} /></span>;
        })}
      </span>
      <b>{now.label}</b>
    </span>
  );
}

// У документа пути нет: в той же строке видно, разобран ли он и сколько в нём фактов.
export function documentState(document: UploadedDocument): { tone: Tone; icon: IconName; text: string; ready?: boolean } {
  if (isDocumentPending(document)) return { tone: "info", icon: "clock", text: "Идёт разбор" };
  if (document.status === "failed") return { tone: "bad", icon: "alert", text: "Не разобран" };
  return { tone: "muted", icon: "list", ready: true, text: document.fact_count ? count(document.fact_count, "факт", "факта", "фактов") : "Фактов нет" };
}

export function DocumentTrail({ document }: { document: UploadedDocument }) {
  const { tone, icon, text, ready } = documentState(document);
  return (
    <span className={`mlTrail fdTone-${tone}`}>
      <span className="mlDots" aria-hidden="true"><span className={`mlDot mlDot-${ready ? "done" : "now"}`}><Icon name={icon} size={14} /></span></span>
      <b>{text}</b>
    </span>
  );
}

export function Steps({ material }: { material: Material }) {
  return (
    <ol className="mlSteps">
      {cellsOf(material).map((cell) => (
        <li key={cell.station} className={`mlStep mlStep-${cell.state} fdTone-${cell.tone}`} aria-current={cell.state === "now" ? "step" : undefined}>
          <span className={`mlDot mlDot-${cell.state}`}><Icon name={cell.icon} size={16} /></span>
          <span><b>{cell.label}</b><small>{cell.note}</small></span>
        </li>
      ))}
    </ol>
  );
}
