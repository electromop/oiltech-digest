import { useState } from "react";
import type { JournalChange, JournalEntry, ProposalDecision, RuleDecisionExtra } from "../../api/feedbackJournal";
import { ATTRIBUTE_FIELDS, verdictName } from "../signals/SignalFeedbackForm";
import { CheckSummary, RuleSummary } from "./RuleProposalView";

// Строка журнала ОС (#189; ОС v2 #220, разбор интерфейса строки): первым заголовок карточки ссылкой в витрину, под ним
// мета (время, кто, витрина), одна строка итога, статус по тому, что произошло; тексты отметки свёрнуты под
// «Обоснование и рекомендации» с превью. Кнопки решений, отмены и закрытия задачи сервер разрешает только
// администратору: экран показывает их по флагам строки (can_decide, undo, can_close, can_rollback).

export const STATUS_LABELS: Record<string, string> = {
  done: "сделано",
  pending: "ждёт решения",
  approved: "согласовано",
  modified: "изменено",
  dismissed: "отклонено",
  applied: "применено",
  undone: "отменено",
  stale: "устарело",
  refused: "не применено",
};

export const AGENT_LABELS: Record<string, string> = {
  otbor: "«Отбор»",
  summary: "«Суть и перевод»",
  card: "«Карточка»",
  scores: "Баллы",
  dedup: "«Дедуп»",
  search: "Поиск радара",
};

export const SHOWCASE_LABELS: Record<string, string> = {
  business: "Бизнес-лента",
  technology: "Технологический радар",
  other: "Другое",
};

const KIND_LABELS: Record<string, string> = {
  mark: "Отметка",
  signal_proposal: "Предложение разбора ОС",
  sample_task: "Задача выборки",
  immediate: "Действие администратора",
  rule_proposal: "Предложение правила",
  set_check: "Проверка набора правил",
};

const STATUS_TONE: Record<string, string> = {
  done: "ok",
  applied: "ok",
  pending: "warn",
  approved: "info",
  modified: "info",
  dismissed: "muted",
  undone: "muted",
  stale: "muted",
  refused: "warn",
};

const DETAIL_LABELS: Array<[keyof NonNullable<JournalEntry["details"]>, string]> = [
  ["reason", "Обоснование оценки"],
  ["comment", "Рекомендации AI-агенту"],
  ["corrected_title", "Рекомендуемый заголовок"],
  ["corrected_thesis", "Рекомендуемая суть"],
];

const LAYER_LABELS: Record<string, string> = { title: "Заголовок", summary: "Суть" };

type Props = {
  entry: JournalEntry;
  highlighted: boolean;
  busy: boolean;
  onDecide: (entry: JournalEntry, decision: ProposalDecision, changes?: Array<{ field: string; value: string }>,
    extra?: RuleDecisionExtra) => void;
  onUndo: (entry: JournalEntry, change?: number) => void;
  onClose: (entry: JournalEntry) => void;
  onRollback?: (entry: JournalEntry) => void;
  onRecheck?: (entry: JournalEntry) => void;
};

// Время по Москве, как на соседних экранах: срез и расписание считаются по МСК.
export function formatMoment(value: string | null | undefined): string {
  if (!value) return "";
  return new Date(value).toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", year: "numeric",
    hour: "2-digit", minute: "2-digit", timeZone: "Europe/Moscow" });
}

// Карточка в витрине: бизнес на бизнес-ленте, остальное на технологическом радаре; витрина ищет её по номеру.
export function cardHref(entry: Pick<JournalEntry, "signal_id" | "showcase">): string {
  const screen = entry.showcase === "business" ? "business-feed" : "signal-radar";
  return `?screen=${screen}&q=${encodeURIComponent(`#${entry.signal_id}`)}`;
}

function entryName(entry: JournalEntry): string {
  if (entry.signal_id) return entry.signal_title || `Карточка №${entry.signal_id}`;
  return `${KIND_LABELS[entry.kind]} №${entry.id}`;
}

// Статус строки словами: что произошло на самом деле (сервер пишет его по вкладке), иначе по статусу действия.
function statusLabel(entry: JournalEntry): string {
  return entry.status_label || STATUS_LABELS[entry.status] || entry.status;
}

export function JournalEntryCard({ entry, highlighted, busy, onDecide, onUndo, onClose, onRollback, onRecheck }: Props) {
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState(false);
  const [wording, setWording] = useState<Record<string, string>>({});
  // Предложение правила (#190): новая формулировка и шаг отдельного подтверждения (мало данных, перевес «от эталона»).
  const [ruleText, setRuleText] = useState("");
  const [confirming, setConfirming] = useState<null | { decision: ProposalDecision; text?: string }>(null);
  const [askRollback, setAskRollback] = useState(false);
  const isRule = entry.kind === "rule_proposal";
  const reasons = entry.confirm_reasons ?? [];
  const meta = [formatMoment(entry.at), [entry.role_label, entry.author].filter(Boolean).join(" "),
    entry.showcase ? SHOWCASE_LABELS[entry.showcase] ?? entry.showcase : null,
    entry.signal_id ? (entry.event_id ? `отметка №${entry.event_id}` : `${KIND_LABELS[entry.kind].toLowerCase()} №${entry.id}`)
      : null]
    .filter(Boolean).join(" · ");
  const preview = DETAIL_LABELS.map(([key]) => entry.details?.[key]).find(Boolean) as string | undefined;
  const hasDetails = Boolean(preview || entry.details?.attributes_json || entry.refused?.length
    || entry.basis?.length || entry.reactions?.length || entry.changes?.length);

  function startEdit() {
    if (isRule) setRuleText(entry.rule?.text ?? "");
    else setWording(Object.fromEntries((entry.changes ?? []).map((change) => [change.field, change.shown ?? ""])));
    setEditing(true);
  }

  function saveWording() {
    if (isRule) {
      decideRule("modify", ruleText);
    } else {
      onDecide(entry, "modify", Object.entries(wording).map(([field, value]) => ({ field, value })));
    }
    setEditing(false);
  }

  // Согласование правила без готовой проверки, с «мало данных» или с перевесом «от эталона», и новая формулировка (её
  // проверка не мерила): сначала отдельное подтверждение (сервер без него отказывает).
  function decideRule(decision: ProposalDecision, text?: string) {
    if (decision === "modify" || (decision === "approve" && reasons.length)) {
      setConfirming({ decision, text });
      return;
    }
    onDecide(entry, decision, [], text === undefined ? {} : { text });
  }

  function confirm() {
    if (!confirming) return;
    onDecide(entry, confirming.decision, [], { ...(confirming.text === undefined ? {} : { text: confirming.text }),
      confirm: true });
    setConfirming(null);
  }

  return (
    <article className={`journalEntry${highlighted ? " journalEntryHighlighted" : ""}`} id={`journal-${entry.key}`}
      aria-label={entryName(entry)} aria-current={highlighted ? "true" : undefined}>
      <header className="journalEntryHead">
        <h3 className="journalEntryTitle">
          {entry.signal_id ? <a href={cardHref(entry)}>{entryName(entry)}</a> : entryName(entry)}
        </h3>
        <span className={`miniPill ${STATUS_TONE[entry.status] ?? "muted"}`}>{statusLabel(entry)}</span>
      </header>
      <p className="metaText journalEntryMeta">{meta}</p>
      {highlighted && entry.signal_id ? <p className="journalOpened">Открыто с карточки №{entry.signal_id}</p> : null}
      {entry.result || entry.verdict ? (
        <p className="journalEntryResult" aria-label="Итог">
          {entry.verdict ? <span className="miniPill info">{verdictName(entry.verdict)}</span> : null}
          {entry.verdict && entry.result ? " " : null}
          {entry.result}
        </p>
      ) : null}
      <Body entry={entry} editing={editing} wording={wording} onWording={setWording} ruleText={ruleText}
        onRuleText={setRuleText} />
      {hasDetails ? (
        <div className="journalDetails">
          <button type="button" className="ghostButton compactButton" aria-expanded={open} onClick={() => setOpen(!open)}>
            Обоснование и рекомендации
          </button>
          {open ? <Details entry={entry} /> : preview ? <p className="journalPreview" aria-label="Превью">{preview}</p> : null}
        </div>
      ) : null}
      {entry.path?.length ? (
        <ol className="journalPath" aria-label="Путь действия">
          {entry.path.map((step, index) => (
            <li key={`${step.label}-${index}`}>
              {step.label}
              {step.author || step.at ? (
                <span className="metaText"> · {[step.author, formatMoment(step.at)].filter(Boolean).join(", ")}</span>
              ) : null}
            </li>
          ))}
        </ol>
      ) : null}
      {confirming ? (
        <div className="documentAlert warn" role="alert">
          Нужно отдельное подтверждение: {[...reasons, ...(confirming.decision === "modify"
            ? ["новая формулировка не проходила автопроверку"] : [])].join("; ")}.
          <div className="journalActions">
            <button type="button" className="primaryButton compactButton" disabled={busy} onClick={confirm}>
              Подтверждаю, согласовать
            </button>
            <button type="button" className="ghostButton compactButton" onClick={() => setConfirming(null)}>Отмена</button>
          </div>
        </div>
      ) : null}
      {askRollback ? (
        <RollbackConfirm preview={entry.rollback ?? { agent_label: entry.rule?.agent_label ?? "",
          from_version: entry.version ?? 0, to_version: Math.max((entry.version ?? 1) - 1, 0), stops: [] }}
          busy={busy} onCancel={() => setAskRollback(false)}
          onConfirm={() => { setAskRollback(false); onRollback?.(entry); }} />
      ) : null}
      <div className="journalActions">
        {entry.can_decide && !editing && !confirming ? (
          <>
            <button type="button" className="primaryButton compactButton" disabled={busy}
              onClick={() => (isRule ? decideRule("approve") : onDecide(entry, "approve"))}>Согласовать</button>
            <button type="button" className="ghostButton compactButton" disabled={busy} onClick={startEdit}>Изменить</button>
            <button type="button" className="ghostButton compactButton" disabled={busy}
              onClick={() => onDecide(entry, "dismiss")}>Отклонить</button>
          </>
        ) : null}
        {editing ? (
          <>
            <button type="button" className="primaryButton compactButton" disabled={busy} onClick={saveWording}>
              Применить новую формулировку
            </button>
            <button type="button" className="ghostButton compactButton" onClick={() => setEditing(false)}>Отмена</button>
          </>
        ) : null}
        {(entry.undo ?? []).map((one) => (
          <button type="button" className="ghostButton compactButton" disabled={busy} key={one.change}
            onClick={() => onUndo(entry, one.change)}>
            {one.label}
          </button>
        ))}
        {entry.can_undo && !entry.undo ? (
          <button type="button" className="ghostButton compactButton" disabled={busy} onClick={() => onUndo(entry)}>
            Отменить
          </button>
        ) : null}
        {entry.can_close ? (
          <button type="button" className="ghostButton compactButton" disabled={busy} onClick={() => onClose(entry)}>
            Просмотрено
          </button>
        ) : null}
        {entry.can_recheck && onRecheck && !editing && !confirming ? (
          <button type="button" className="ghostButton compactButton" disabled={busy} onClick={() => onRecheck(entry)}>
            Проверить снова
          </button>
        ) : null}
        {entry.can_rollback && onRollback && !askRollback ? (
          <button type="button" className="ghostButton compactButton dangerButton" disabled={busy}
            onClick={() => setAskRollback(true)}>
            Откатить к версии {entry.rollback?.to_version ?? Math.max((entry.version ?? 1) - 1, 0)}
          </button>
        ) : null}
      </div>
    </article>
  );
}

// Подтверждение отката версии набора правил: версия и правила, которые перестанут действовать; вернуть их можно
// только новым предложением, поэтому кнопка опасного вида.
export function RollbackConfirm({ preview, busy, onConfirm, onCancel }: {
  preview: NonNullable<JournalEntry["rollback"]>;
  busy: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const rules = preview.stops.map((rule) => `№${rule.id}`).join(", ");
  return (
    <div className="documentAlert warn journalConfirm" role="alertdialog" aria-label="Подтверждение отката">
      <p>
        Откатить {preview.agent_label} к версии {preview.to_version}?{" "}
        {rules ? `Правила ${rules} перестанут действовать для новых решений, вернуть их можно только новым предложением.`
          : "Новые решения пойдут по прежней версии набора."}
      </p>
      {preview.stops.length ? (
        <ul className="journalLines">
          {preview.stops.map((rule) => <li key={rule.id}>№{rule.id}: {rule.text}</li>)}
        </ul>
      ) : null}
      <div className="journalActions">
        <button type="button" className="ghostButton compactButton dangerButton" disabled={busy} onClick={onConfirm}>
          Откатить к версии {preview.to_version}
        </button>
        <button type="button" className="ghostButton compactButton" onClick={onCancel}>Отмена</button>
      </div>
    </div>
  );
}

function Body({ entry, editing, wording, onWording, ruleText, onRuleText }: {
  entry: JournalEntry;
  editing: boolean;
  wording: Record<string, string>;
  onWording: (next: Record<string, string>) => void;
  ruleText: string;
  onRuleText: (next: string) => void;
}) {
  if (entry.kind === "rule_proposal" && editing) {
    return (
      <label className="field">
        <span>Новая формулировка правила</span>
        <textarea value={ruleText} rows={3} onChange={(event) => onRuleText(event.target.value)} />
      </label>
    );
  }
  if (editing) return <Wording changes={entry.changes ?? []} wording={wording} onChange={onWording} />;
  if (entry.kind === "rule_proposal" && entry.rule) {
    return (
      <>
        {entry.seed ? <p className="metaText">{entry.seed}</p> : null}
        <RuleSummary rule={entry.rule} ruleKind={entry.rule_kind} replaced={entry.replaced} proposed={entry.proposed_rule} />
        <CheckSummary check={entry.check} />
      </>
    );
  }
  if (entry.kind === "set_check") {
    return (
      <>
        <p className="metaText">Первый понедельник месяца: весь набор правил агента {entry.set_agent_label} против
          голой инструкции.</p>
        <CheckSummary check={entry.check} />
      </>
    );
  }
  if (entry.kind === "sample_task") {
    return (
      <ul className="journalLines" aria-label="Публикации на просмотр">
        {(entry.publications ?? []).map((publication) => (
          <li key={publication.signal_id}>
            {publication.url ? <a href={publication.url} target="_blank" rel="noreferrer">{publication.title}</a>
              : publication.title}
            <span className="metaText"> · {publication.theme}{publication.reason ? ` · ${publication.reason}` : ""}</span>
          </li>
        ))}
      </ul>
    );
  }
  return null;
}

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

// Изменение «поле: было → стало»: у строки «Применено автоматически» готовым текстом, у предложения разбора ОС по
// полям.
function changeText(change: JournalChange): string {
  if (change.text) return change.text;
  return `${change.label ?? change.field}: ${change.previous ?? "не определено"} → ${change.shown ?? ""}`;
}

function Details({ entry }: { entry: JournalEntry }) {
  const details = entry.details ?? {};
  const attributes = Object.entries(details.attributes_json ?? {});
  const layered = (entry.changes ?? []).filter((change) => change.layers);
  return (
    <div className="journalDetailsBody">
      <ChangeList entry={entry} />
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
            <dd>{attributes.map(([field, value]) => `${ATTRIBUTE_FIELDS.find((one) => one.field === field)?.label
              ?? field}: ${value}`).join("; ")}</dd>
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

function Wording({ changes, wording, onChange }: { changes: JournalChange[]; wording: Record<string, string>;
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
