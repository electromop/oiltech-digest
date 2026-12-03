import { useState } from "react";
import type { JournalEntry, ProposalDecision, RuleDecisionExtra } from "../../api/feedbackJournal";
import { verdictName } from "../signals/SignalFeedbackForm";
import { DETAIL_LABELS, Details, Wording } from "./JournalEntryDetails";
import { CheckSummary, type DiscrepancyLabel, DiscrepancyLabels, FlowSummary, percent, RuleSummary } from "./RuleProposalView";

// Строка журнала ОС: первым заголовок карточки ссылкой в витрину, под ним
// мета (время, кто, витрина), одна строка итога, статус по тому, что произошло; тексты отметки свёрнуты под
// «Обоснование и рекомендации» с превью. Кнопки решений, отмены и закрытия задачи сервер разрешает только
// администратору: экран показывает их по флагам строки (can_decide, undo, can_close, can_rollback, can_label). У правки
// участника только «Принять» и «Отклонить» и словами поля, которые администратор уже менял после отметки участника. У
// предложения правила «Согласовать» по итогу проверки набора агента (approval): при «хуже» недоступно, при «эффект не
// виден» с причиной словами; подсказка словами под строкой.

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
  set_check: "Проверка набора: раз в месяц",
  list_check: "Проверка набора: недельный список",
  watch_alarm: "Тревога сторожа",
  participant_edit: "Правка участника",
  consumer_reactions: "Отклики потребителя",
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
  info: "info",
};

type Props = {
  entry: JournalEntry;
  highlighted: boolean;
  busy: boolean;
  onDecide: (entry: JournalEntry, decision: ProposalDecision, changes?: Array<{ field: string; value: string }>,
    extra?: RuleDecisionExtra) => void;
  onUndo: (entry: JournalEntry, change?: number) => void;
  onClose: (entry: JournalEntry) => void;
  onRollback?: (entry: JournalEntry) => void;
  onLabel?: (checkId: number, labels: DiscrepancyLabel[]) => void;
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

export function JournalEntryCard({ entry, highlighted, busy, onDecide, onUndo, onClose, onRollback, onLabel }: Props) {
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState(false);
  const [wording, setWording] = useState<Record<string, string>>({});
  // Предложение правила при «эффект не виден»: согласование с причиной словами. Формулировку правила администратор
  // не меняет: только «Согласовать» и «Отклонить».
  const [askReason, setAskReason] = useState(false);
  const [reason, setReason] = useState("");
  const [askRollback, setAskRollback] = useState(false);
  const isRule = entry.kind === "rule_proposal";
  const isEdit = entry.kind === "participant_edit";
  const approval = isRule ? entry.approval : null;
  const touched = (entry.changes ?? []).filter((change) => change.admin_changed).map((change) => change.label);
  const meta = [formatMoment(entry.at), [entry.role_label, entry.author].filter(Boolean).join(" "),
    entry.showcase ? SHOWCASE_LABELS[entry.showcase] ?? entry.showcase : null,
    // У откликов потребителя номер строки: номер карточки, он уже в ссылке заголовка.
    entry.signal_id && entry.kind !== "consumer_reactions"
      ? (entry.event_id ? `отметка №${entry.event_id}` : `${KIND_LABELS[entry.kind].toLowerCase()} №${entry.id}`)
      : null]
    .filter(Boolean).join(" · ");
  const preview = DETAIL_LABELS.map(([key]) => entry.details?.[key]).find(Boolean) as string | undefined;
  const hasDetails = Boolean(preview || entry.details?.attributes_json || entry.refused?.length
    || entry.basis?.length || entry.reactions?.length || entry.changes?.length);

  function startEdit() {
    setWording(Object.fromEntries((entry.changes ?? []).map((change) => [change.field, change.shown ?? ""])));
    setEditing(true);
  }

  function saveWording() {
    onDecide(entry, "modify", Object.entries(wording).map(([field, value]) => ({ field, value })));
    setEditing(false);
  }

  // Согласование правила по итогу проверки набора: при «эффект не виден» сначала причина словами (сервер без неё
  // отказывает), при «хуже» кнопка недоступна.
  function approveRule() {
    if (approval?.needs_reason) {
      setAskReason(true);
      return;
    }
    onDecide(entry, "approve");
  }

  function approveWithReason() {
    onDecide(entry, "approve", [], { reason: reason.trim() });
    setAskReason(false);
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
      {entry.accepted_from ? (
        <p className="metaText">Принята правка участника {entry.accepted_from.author ?? "без имени"}</p>
      ) : null}
      {entry.result || entry.verdict ? (
        <p className="journalEntryResult" aria-label="Итог">
          {entry.verdict ? <span className="miniPill info">{verdictName(entry.verdict)}</span> : null}
          {entry.verdict && entry.result ? " " : null}
          {entry.result}
        </p>
      ) : null}
      {isEdit && touched.length ? (
        <p className="journalTouched" role="note">Поле уже менял администратор: {touched.join(", ")}</p>
      ) : null}
      <Body entry={entry} editing={editing} wording={wording} onWording={setWording} busy={busy} onLabel={onLabel} />
      {approval?.hint && entry.status === "pending" ? <p className="journalHint" role="note">{approval.hint}</p> : null}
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
      {askReason ? (
        <div className="journalConfirm">
          <label className="field">
            <span>Причина согласования</span>
            <textarea aria-label="Причина согласования" value={reason} maxLength={1000}
              placeholder="Почему согласовать, хотя эффект на эталоне не виден"
              onChange={(event) => setReason(event.target.value)} />
          </label>
          <div className="journalActions">
            <button type="button" className="primaryButton compactButton" disabled={busy || !reason.trim()}
              onClick={approveWithReason}>
              Согласовать с причиной
            </button>
            <button type="button" className="ghostButton compactButton" onClick={() => setAskReason(false)}>Отмена</button>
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
        {entry.can_decide && isEdit ? (
          <>
            <button type="button" className="primaryButton compactButton" disabled={busy}
              onClick={() => onDecide(entry, "approve")}>Принять</button>
            <button type="button" className="ghostButton compactButton" disabled={busy}
              onClick={() => onDecide(entry, "dismiss")}>Отклонить</button>
          </>
        ) : null}
        {entry.can_decide && !isEdit && !editing && !askReason ? (
          <>
            <button type="button" className="primaryButton compactButton"
              disabled={busy || (isRule && !approval?.allowed)}
              onClick={() => (isRule ? approveRule() : onDecide(entry, "approve"))}>Согласовать</button>
            {isRule ? null : (
              <button type="button" className="ghostButton compactButton" disabled={busy} onClick={startEdit}>Изменить</button>
            )}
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

// Подтверждение отката версии набора правил: какие версии снимутся (из тревоги сторожа: всё согласованное подряд из
// того же недельного списка), правила, которые перестанут действовать, и те, что снова будут действовать; вернуть
// снятые можно только новым предложением, поэтому кнопка опасного вида.
export function RollbackConfirm({ preview, busy, onConfirm, onCancel }: {
  preview: NonNullable<JournalEntry["rollback"]>;
  busy: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const rules = preview.stops.map((rule) => `№${rule.id}`).join(", ");
  const versions = preview.versions ?? [];
  const returns = preview.returns ?? [];
  return (
    <div className="documentAlert warn journalConfirm" role="alertdialog" aria-label="Подтверждение отката">
      <p>
        Откатить {preview.agent_label} к версии {preview.to_version}?{" "}
        {versions.length > 1
          ? `Снимутся версии ${versions.join(", ")}: всё согласованное подряд из того же недельного списка. ` : ""}
        {rules ? `Правила ${rules} перестанут действовать для новых решений, вернуть их можно только новым предложением.`
          : "Новые решения пойдут по прежней версии набора."}
      </p>
      {preview.stops.length ? (
        <ul className="journalLines" aria-label="Перестанут действовать">
          {preview.stops.map((rule) => <li key={rule.id}>№{rule.id}: {rule.text}</li>)}
        </ul>
      ) : null}
      {returns.length ? (
        <>
          <p className="metaText">Снова будут действовать:</p>
          <ul className="journalLines" aria-label="Снова будут действовать">
            {returns.map((rule) => <li key={rule.id}>№{rule.id}: {rule.text}</li>)}
          </ul>
        </>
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

function Body({ entry, editing, wording, onWording, busy, onLabel }: {
  entry: JournalEntry;
  editing: boolean;
  wording: Record<string, string>;
  onWording: (next: Record<string, string>) => void;
  busy: boolean;
  onLabel?: (checkId: number, labels: DiscrepancyLabel[]) => void;
}) {
  if (editing) return <Wording changes={entry.changes ?? []} wording={wording} onChange={onWording} />;
  if (entry.kind === "rule_proposal" && entry.rule) {
    return (
      <>
        {entry.seed ? <p className="metaText">{entry.seed}</p> : null}
        <RuleSummary rule={entry.rule} ruleKind={entry.rule_kind} replaced={entry.replaced} proposed={entry.proposed_rule}
          basis={entry} />
      </>
    );
  }
  if (entry.kind === "list_check") {
    return (
      <>
        <p className="metaText">Набор правил агента {entry.set_agent_label}: версия {entry.version ?? 0} и все
          предложения списка против неё.</p>
        <CheckSummary check={entry.check} />
        <FlowSummary flow={entry.check?.flow} />
        {entry.can_label && entry.check && onLabel ? (
          <DiscrepancyLabels check={entry.check} busy={busy} onLabel={onLabel} />
        ) : null}
      </>
    );
  }
  if (entry.kind === "watch_alarm") {
    return (
      <div aria-label="Сдвиг решений">
        <p className="metaText">Решений {entry.windows?.days ? `за ${entry.windows.days} дней ` : ""}до версии:{" "}
          {entry.windows?.before ?? 0}, на версии: {entry.windows?.after ?? 0}</p>
        <ul className="journalLines">
          {(entry.shifts ?? []).map((one) => (
            <li key={one.key}>
              {one.label}: {percent(one.before)}{one.unit} → {percent(one.after)}{one.unit} (решений {one.before_count} →
              {" "}{one.after_count})
            </li>
          ))}
        </ul>
      </div>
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
