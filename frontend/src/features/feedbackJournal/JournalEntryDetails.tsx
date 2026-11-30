import type { JournalChange, JournalEntry } from "../../api/feedbackJournal";
import { attributesText, verdictName } from "../signals/SignalFeedbackForm";

// Подробности строки журнала ОС (свёрнуты под «Обоснование и рекомендации»): изменения «поле: было → стало» с цитатой,
// тексты отметки, три слоя подогнанного текста, что не применено, основание и отклики потребителя. У правки участника
// (ОС v2): что на карточке сейчас рядом с предложенным и пометка «поле уже менял администратор».

export const DETAIL_LABELS: Array<[keyof NonNullable<JournalEntry["details"]>, string]> = [
  ["reason", "Обоснование оценки"],
  ["comment", "Рекомендации AI-агенту"],
  ["corrected_title", "Рекомендуемый заголовок"],
  ["corrected_thesis", "Рекомендуемая суть"],
];

const LAYER_LABELS: Record<string, string> = { title: "Заголовок", summary: "Суть" };
const TEXT_FIELDS = new Set(["title", "summary"]);

// Изменения «поле: было → стало» с цитатой и откуда значение; в строке они свёрнуты под подробностями, а строка итога
// называет первые из них.
function ChangeList({ entry }: { entry: JournalEntry }) {
  const changes = entry.changes ?? [];
  if (!changes.length) return null;
  return (
    <ul className="journalChangeList" aria-label="Изменения">
      {changes.map((change, index) => (
        <li key={`${change.field}-${change.change ?? index}`} className={change.undone ? "journalChangeUndone" : undefined}>
          <span>{changeText(change)}</span>
          {change.undone ? <span className="miniPill muted">отменено</span> : null}
          {change.admin_changed ? <span className="miniPill warn">поле уже менял администратор</span> : null}
          {change.quote || change.source === "agent" || change.event_ids?.length ? (
            <span className="metaText journalChangeBasis">
              {[change.source === "agent" ? "из рекомендаций, перенёс агент ОС" : null,
                change.quote ? `«${change.quote}»` : null,
                change.event_ids?.length ? `отметки №${change.event_ids.join(", №")}` : null].filter(Boolean).join(" · ")}
            </span>
          ) : null}
        </li>
      ))}
    </ul>
  );
}

// Изменение «поле: было → стало»: у строки «Применено автоматически» и у правки участника готовым текстом, у
// предложения разбора ОС по полям.
function changeText(change: JournalChange): string {
  if (change.text) return change.text;
  return `${change.label ?? change.field}: ${change.previous ?? "не определено"} → ${change.shown ?? ""}`;
}

// Заголовок и суть правки участника целиком: что на карточке сейчас и что он предлагает.
function TextProposals({ entry }: { entry: JournalEntry }) {
  if (entry.kind !== "participant_edit") return null;
  const texts = (entry.changes ?? []).filter((change) => TEXT_FIELDS.has(change.field) && change.shown);
  return (
    <>
      {texts.map((change) => (
        <div className="journalLayers" key={change.field} aria-label={`${change.label ?? change.field}: сейчас и предлагает`}>
          <p className="metaText">{change.label ?? change.field}</p>
          {change.previous !== undefined ? <p>Сейчас: {change.previous || "нет"}</p> : null}
          <p>Предлагает: {change.shown}</p>
        </div>
      ))}
    </>
  );
}

export function Details({ entry }: { entry: JournalEntry }) {
  const details = entry.details ?? {};
  const attributes = Object.entries(details.attributes_json ?? {});
  const layered = (entry.changes ?? []).filter((change) => change.layers);
  return (
    <div className="journalDetailsBody">
      <ChangeList entry={entry} />
      <TextProposals entry={entry} />
      <dl className="journalTexts">
        {DETAIL_LABELS.filter(([key]) => details[key]).map(([key, label]) => (
          <div key={key}>
            <dt>{label}</dt>
            <dd>{String(details[key])}</dd>
          </div>
        ))}
        {attributes.length ? (
          <div>
            <dt>Атрибуты сигнала</dt>
            <dd>{attributesText(attributes)}</dd>
          </div>
        ) : null}
      </dl>
      {layered.map((change) => Object.entries(change.layers ?? {}).map(([field, layer]) => (
        <div className="journalLayers" key={`${change.change}-${field}`} aria-label={`${LAYER_LABELS[field] ?? field}: три слоя`}>
          <p>Текст человека: {layer.human}</p>
          <p>Итог подгонки: {layer.fitted}</p>
          <p>Текст до подгонки: {layer.before || "нет"}</p>
        </div>
      )))}
      {entry.refused?.length ? (
        <ul className="journalLines" aria-label="Не применено">
          {entry.refused.map((one, index) => <li key={`${one.field}-${index}`}>{one.label}: {one.reason}</li>)}
        </ul>
      ) : null}
      {entry.basis?.length ? (
        <ul className="journalLines" aria-label="Основание">
          {entry.basis.map((mark) => (
            <li key={mark.id}>
              Отметка №{mark.id} · {mark.author ?? "без имени"}
              {mark.verdict ? ` · ${verdictName(mark.verdict)}` : ""}
              {[mark.reason, mark.comment, mark.corrected_title, mark.corrected_thesis].filter(Boolean).map((text) => (
                <span className="journalQuote" key={String(text)}> «{text}»</span>
              ))}
            </li>
          ))}
        </ul>
      ) : null}
      {/* Отклики потребителя выпуска (#200): отдельным списком рядом с отметками. */}
      {entry.reactions?.length ? (
        <ul className="journalLines" aria-label="Отклики потребителя">
          {entry.reactions.map((one) => (
            <li key={one.id}>Отклик №{one.id} · {one.role} · {one.reaction} · {one.day}</li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

export function Wording({ changes, wording, onChange }: { changes: JournalChange[]; wording: Record<string, string>;
  onChange: (next: Record<string, string>) => void }) {
  return (
    <div className="journalWording">
      {changes.map((change) => (
        <label className="field" key={change.field}>
          <span>{change.label ?? change.field}</span>
          {change.field === "summary" ? (
            <textarea value={wording[change.field] ?? ""} rows={4}
              onChange={(event) => onChange({ ...wording, [change.field]: event.target.value })} />
          ) : (
            <input value={wording[change.field] ?? ""}
              onChange={(event) => onChange({ ...wording, [change.field]: event.target.value })} />
          )}
        </label>
      ))}
    </div>
  );
}
