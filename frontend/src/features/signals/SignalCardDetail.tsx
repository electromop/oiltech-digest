import { useId, useState } from "react";
import type { ReactNode } from "react";
import type { SignalDictionaries } from "../../api/signals";
import type { Signal, SignalFeedbackBlock } from "../../api/types";
import { SignalAttributes, whyBlock } from "./SignalCardChips";
import {
  EDIT_STATUS_TEXT, MATURITY_LABELS, PUBLICATION_WORDS, evidenceSource, formatArrival, formatDay, pluralWord,
  scoreBreakdown,
} from "./signalCardFormat";
import { SignalDecisionLog } from "./SignalDecisionLog";
import { SignalFeedbackForm, attributesText, verdictName } from "./SignalFeedbackForm";
import type { FeedbackDraft } from "./SignalFeedbackForm";
import { SignalHypothesis } from "./SignalHypothesis";
import { usePresence } from "./usePresence";
import { useSheetDrag } from "./useSheetDrag";

// Публикаций в раскрытой карточке: первые пять, остальные числом «и ещё N» (обе витрины одинаково).
export const CARD_EVIDENCE_LIMIT = 5;

// Форма оценки карточки: одна у любой карточки обеих витрин и в «Отклонённых»; меняется только место кнопки.
export type FeedbackControls = {
  open: boolean;
  draft: FeedbackDraft;
  onToggle: () => void;
  onChange: (patch: Partial<FeedbackDraft>) => void;
  onCancel: () => void;
  onSubmit: () => void;
};

type Props = {
  signal: Signal;
  business: boolean;
  isAdmin: boolean;
  hypothesisEnabled: boolean;
  // Узкий экран: «Оценить» и «В дайджест» внизу экрана карточки, форма оценки листом снизу, полосы действий сверху нет.
  narrow: boolean;
  saving: boolean;
  dictionaries: SignalDictionaries | null;
  feedback: FeedbackControls;
  onCompany: (name: string) => void;
  onSaveHypothesis: (text: string) => void;
  // Места под «В подборку» и «Отправить коллеге»: их подключает кабинет.
  actions?: ReactNode;
};

export function SignalCardDetail({
  signal, business, isAdmin, hypothesisEnabled, narrow, saving, dictionaries, feedback, onCompany, onSaveHypothesis,
  actions,
}: Props) {
  const why = whyBlock(signal, business);
  // Лист оценки на узком экране закрывается с анимацией (каталог анимаций кабинета), при «уменьшить движение» сразу.
  const sheet = usePresence(narrow && feedback.open, "--ot-duration-sheet-out");
  const drag = useSheetDrag(() => {
    if (feedback.open) feedback.onToggle();
  });
  const form = (narrow ? sheet.mounted : feedback.open) ? (
    <SignalFeedbackForm
      signal={signal}
      draft={feedback.draft}
      saving={saving}
      dictionaries={dictionaries}
      onChange={feedback.onChange}
      onCancel={feedback.onCancel}
      onSubmit={feedback.onSubmit}
    />
  ) : null;
  return (
    <div className="signalCardDetail">
      {narrow ? (
        actions ? <div className="signalCardActions">{actions}</div> : null
      ) : (
        <div className="signalCardActions" role="group" aria-label="Действия с карточкой">
          <button type="button" className="primaryButton" aria-expanded={feedback.open} onClick={feedback.onToggle}>
            Оценить
          </button>
          {actions}
        </div>
      )}
      {narrow ? (
        form ? (
          <div className={[sheet.leaving ? "signalSheet leaving" : "signalSheet", drag.dragging ? "dragging" : ""].join(" ").trim()}
            role="dialog" aria-label="Оценка карточки" style={drag.style}>
            <div className="signalSheetGrabber" aria-hidden="true" {...drag.grabber}><span /></div>
            {form}
          </div>
        ) : null
      ) : (
        form
      )}

      <section className="signalCardSummary" aria-label="Суть">
        <h3 className="signalBlockHeading">Суть</h3>
        <p>{signal.summary || signal.thesis || "Суть сигнала ещё не сформирована."}</p>
      </section>

      <div className="signalCardBlocks">
        {why ? (
          <section>
            <h3 className="signalBlockHeading">{why.label}</h3>
            <p>{why.text}</p>
          </section>
        ) : null}
        {signal.oilfield_application || signal.oilfield_relevance === "direct" || signal.oilfield_relevance === "transferable" ? (
          <section>
            <h3 className="signalBlockHeading">Применение в нефтесервисе</h3>
            {signal.oilfield_relevance === "transferable" ? <p className="metaText">Перенос из другой отрасли</p> : null}
            {signal.oilfield_relevance === "direct" ? <p className="metaText">Прямая связь с нефтесервисом</p> : null}
            {signal.oilfield_application ? <p>{signal.oilfield_application}</p> : null}
          </section>
        ) : null}
        {hypothesisEnabled ? (
          <SignalHypothesis signal={signal} saving={saving} editable={isAdmin} onSave={onSaveHypothesis} />
        ) : null}
        <Publications signal={signal} />
        <PeopleMarks blocks={signal.feedback_blocks ?? []} />
      </div>

      <More signal={signal} onCompany={onCompany} />
    </div>
  );
}

function Publications({ signal }: { signal: Signal }) {
  const shown = (signal.evidence ?? []).slice(0, CARD_EVIDENCE_LIMIT);
  if (!shown.length) return null;
  const total = Math.max(Number(signal.evidence_count || 0), shown.length);
  const more = total - shown.length;
  return (
    <section className="signalEvidenceList">
      <h3 className="signalBlockHeading">
        Публикации <span className="signalBlockCount">{total}</span>
      </h3>
      {shown.map((item) => (
        <a className="signalEvidenceRow" href={item.source_url} target="_blank" rel="noreferrer" key={item.id}>
          <span>{evidenceSource(item)}</span>
          <strong>{item.title_ru || item.title}</strong>
          {item.summary_ru || item.extracted_fact ? <small>{item.summary_ru || item.extracted_fact}</small> : null}
        </a>
      ))}
      {more > 0 ? <div className="metaText">{`и ещё ${more} ${pluralWord(more, ...PUBLICATION_WORDS)}`}</div> : null}
    </section>
  );
}

// Оценки людей: каждый добавляет свою, чужие не перезаписываются; на отбор и показ они не влияют.
function PeopleMarks({ blocks }: { blocks: SignalFeedbackBlock[] }) {
  if (!blocks.length) return null;
  return (
    <section className="signalFeedbackBlocks">
      <h3 className="signalBlockHeading">
        Оценки людей <span className="signalBlockCount">{blocks.length}</span>
      </h3>
      <ul aria-label="Оценки людей">
        {blocks.map((block, index) => (
          <li key={block.id ?? `block-${index}`}>
            <span className="metaText">
              {[block.author, block.author_email && block.author_email !== block.author ? block.author_email : null,
                formatDay(block.created_at)].filter(Boolean).join(" · ")}
            </span>
            {block.verdict ? <strong>{verdictName(block.verdict)}</strong> : null}
            {block.reason ? <span>Причина: {block.reason}</span> : null}
            {block.comment ? <span>{block.comment}</span> : null}
            {/* Отметка участника без прав администратора: её правки и «Дубль» на карточку не легли, видно их здесь. */}
            {block.proposed_title ? <span>Предлагает заголовок: {block.proposed_title}</span> : null}
            {block.proposed_thesis ? <span>Предлагает суть: {block.proposed_thesis}</span> : null}
            {block.proposed_attributes && Object.keys(block.proposed_attributes).length ? (
              <span>Предлагает атрибуты: {attributesText(block.proposed_attributes)}</span>
            ) : null}
            {block.duplicate_of_signal_id ? <span>Предлагает главную: №{block.duplicate_of_signal_id}</span> : null}
            {block.edit_status ? (
              <span className="metaText">{EDIT_STATUS_TEXT[block.edit_status] ?? block.edit_status}</span>
            ) : null}
            {block.in_rules?.length ? <span className="metaText">Учтена в правиле: {block.in_rules.join(", ")}</span> : null}
          </li>
        ))}
      </ul>
    </section>
  );
}

// «Подробнее»: флаги, балл по критериям, ход решения и служебное администратора свёрнуты, главное не тонет в них.
function More({ signal, onCompany }: { signal: Signal; onCompany: (name: string) => void }) {
  const [open, setOpen] = useState(false);
  const panelId = useId();
  const breakdown = scoreBreakdown(signal);
  const arrival = formatArrival(signal);
  return (
    <div className="signalCardMore">
      <button
        type="button"
        className="signalMoreToggle"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen((current) => !current)}
      >
        <svg className="groupChevron" width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
          <path d="M4 6.5 8 10l4-3.5" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
        Подробнее: флаги, балл по критериям, ход решения
      </button>
      {open ? (
        <div className="signalMorePanel revealIn" id={panelId}>
          <SignalAttributes
            signal={signal}
            onCompany={onCompany}
            extra={[
              ...(signal.theme ? [{ key: "theme", label: "Тема", value: signal.theme }] : []),
              // Решение платформы считает код по баллу и числу публикаций: подпись, чтобы не путать со ступенью и
              // оценками людей. У «другого» его нет.
              ...(signal.maturity
                ? [{
                    key: "decision", label: "Решение платформы",
                    value: `${MATURITY_LABELS[signal.maturity] || signal.maturity} (по баллу и числу публикаций, не оценка людей)`,
                  }]
                : []),
              ...(arrival ? [{ key: "arrival", label: "Поступил", value: arrival }] : []),
              { key: "links", label: "Публикаций", value: String(Number(signal.evidence_count || 0)) },
              ...(Number(signal.merged_count || 0) > 0
                ? [{ key: "merged", label: "Объединено дублей", value: String(signal.merged_count) }]
                : []),
              // Служебное администратора: короткая причина «кто убрал → причина» или почему не на радаре.
              ...(signal.section_reason
                ? [{ key: "reason", label: "Причина", value: signal.section_reason, wide: true }]
                : signal.hidden_reason
                  ? [{ key: "hidden", label: "Не на радаре", value: signal.hidden_reason, wide: true }]
                  : []),
            ]}
          />
          {breakdown.length ? (
            <div className="signalScoreBreakdown">
              <span>Балл по критериям</span>
              <ul>
                {breakdown.map((item) => (
                  <li key={item.id}>
                    <span>{item.name}{item.weight ? ` · вес ${item.weight}` : ""}</span>
                    {item.excluded ? <strong title={item.excluded}>не входит</strong> : <strong>{item.score}</strong>}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
          <SignalDecisionLog signal={signal} />
        </div>
      ) : null}
    </div>
  );
}
