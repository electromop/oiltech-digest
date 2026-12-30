import { useEffect, useRef, useState } from "react";
import { ApiError } from "../../api/client";
import { getDocument } from "../../api/documents";
import type { DocumentDetails, DocumentFact } from "../../api/types";
import { ErrorBoundary } from "../../app/ErrorBoundary";
import { anchorText, asList, NO_VALUE, toText } from "../documents/documentUtils";
import { count, plural } from "../feedbackJournal/wording";
import { ErrorState, failureOf, type LoadFailure } from "../shared/ScreenState";
import { SkeletonList } from "../shared/Skeleton";
import { Passport, type Mark } from "./Passport";

// Разбор документа. Главное в нём факты: число, которое модель не нашла в тексте документа, нельзя показывать так же,
// как проверенное, люди переносят эти числа в отчёт. Такой факт отмечен цветом и словами, и о нём говорит
// предупреждение над списком.

export function DocumentView({ id, onUnauthorized }: { id: number; onUnauthorized: () => void }) {
  const [details, setDetails] = useState<DocumentDetails | null>(null);
  const [failed, setFailed] = useState<LoadFailure>(null);
  const [attempt, setAttempt] = useState(0);
  // Обработчик App меняется с каждой его перерисовкой: документ от этого не перечитывается.
  const outer = useRef(onUnauthorized);
  outer.current = onUnauthorized;
  useEffect(() => {
    let gone = false;
    setFailed(null);
    getDocument(id).then((found) => { if (!gone) setDetails(found); }).catch((error) => {
      if (gone) return;
      if (error instanceof ApiError && error.status === 401) outer.current();
      else setFailed(failureOf(error));
    });
    return () => { gone = true; };
  }, [id, attempt]);
  if (failed) return <ErrorState what="сведения о документе" offline={failed === "offline"} onRetry={() => setAttempt((now) => now + 1)} />;
  if (!details) return <SkeletonList rows={2} label="Открываем разбор" />;
  return <ErrorBoundary title="Разбор документа отобразить не удалось"><DocumentText details={details} /></ErrorBoundary>;
}

const UNITS: Record<string, [string, string, string]> = {
  страница: ["страница", "страницы", "страниц"], слайд: ["слайд", "слайда", "слайдов"], блок: ["блок", "блока", "блоков"],
};
const units = (value: number, unit: string | null) => count(value, ...(UNITS[unit ?? ""] ?? UNITS.блок));

function aboutOf({ document, card }: DocumentDetails): Mark[] {
  const { anchor_count, anchor_unit, empty_anchors, text_chars } = document;
  const fromName = card?.date_source === "имя файла";
  return [
    { label: "Тип", value: toText(card?.doc_type ?? document.doc_type), note: card?.language ? `язык ${card.language}` : undefined },
    { label: "Издатель", value: toText(card?.publisher ?? document.publisher) },
    // Дата из названия файла не так надёжна, как дата из текста: источник стоит рядом с ней.
    { label: "Дата документа", value: toText(card?.doc_date), note: card?.doc_date && fromName ? "из названия файла" : undefined, tone: fromName ? "warn" : undefined },
    { label: "Объём", value: anchor_count ? units(anchor_count, anchor_unit) : NO_VALUE, note: text_chars ? count(text_chars, "знак", "знака", "знаков") : undefined,
      tone: empty_anchors ? "warn" : undefined },
  ];
}

function Points({ name, items }: { name: string; items: string[] }) {
  return items.length ? <section><h3>{name}</h3><ul>{items.map((item, index) => <li key={index}>{item}</li>)}</ul></section> : null;
}

function DocumentText({ details }: { details: DocumentDetails }) {
  const { document, card } = details;
  const essence = card?.essence ?? document.essence;
  return (
    <>
      <Passport cells={aboutOf(details)} />
      {/* Сервис модели отвечает на сбой страницей: её разметка человеку ничего не скажет. */}
      {document.error_message ? <div className="documentAlert bad">{document.error_message.replace(/:?\s*<[\s\S]*$/, "")}</div> : null}
      {document.empty_anchors ? (
        <div className="documentAlert warn">
          Без текста {units(document.empty_anchors, document.anchor_unit)} из {document.anchor_count}, разбор неполный.
        </div>
      ) : null}
      <div className="mlDoc">
        {essence ? <section><h3>Суть</h3><p>{toText(essence)}</p></section> : null}
        <Points name="Сводка" items={asList(card?.summary_json)} />
        <Points name="Заявления" items={asList(card?.claims_json)} />
      </div>
      <Facts facts={Array.isArray(details.facts) ? details.facts : []} unit={document.anchor_unit} />
    </>
  );
}

function Facts({ facts, unit }: { facts: DocumentFact[]; unit: string | null }) {
  // Неподтверждённые числа видны сразу, а не спрятаны; фильтр нужен, когда фактов больше сотни.
  const [onlyVerified, setOnlyVerified] = useState(false);
  const doubts = facts.filter((fact) => !fact.verified).length;
  if (!facts.length) return null;
  return (
    <section className="mlFacts">
      <header>
        <h3>Факты <span>{facts.length}</span></h3>
        {doubts ? (
          <label>
            <input type="checkbox" checked={onlyVerified} onChange={(event) => setOnlyVerified(event.target.checked)} />
            Только подтверждённые
          </label>
        ) : null}
      </header>
      {doubts ? (
        <div className="documentAlert warn">
          В тексте документа не нашлось {doubts} {plural(doubts, "числа", "чисел", "чисел")} из {facts.length}. Сверьте с оригиналом, прежде чем переносить в отчёт.
        </div>
      ) : null}
      <ul>
        {facts.filter((fact) => fact.verified || !onlyVerified).map((fact, index) => (
          <li key={index} className={fact.verified ? undefined : "mlDoubt"}>
            <b>{toText(fact.value)}{fact.unit ? ` ${fact.unit}` : ""}</b>
            <span className={fact.verified ? "miniPill ok" : "miniPill bad"}>{fact.verified ? "подтверждён" : "не подтверждён"}</span>
            <p>{toText(fact.context)}<small>{anchorText(fact.anchor ?? null, unit)}</small></p>
          </li>
        ))}
      </ul>
    </section>
  );
}
