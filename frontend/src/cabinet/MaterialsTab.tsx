import { useEffect, useRef, useState } from "react";
import { ApiError } from "../api/client";
import { getMyMaterials } from "../api/cabinet";
import type { CabinetMaterial, Verdict } from "../api/cabinet";
import { useBackButton } from "../telegram/buttons";
import { haptic } from "../telegram/webApp";
import { MaterialForm } from "./MaterialForm";
import { EmptyState, ErrorState, LoadingState, failureOf, type LoadFailure } from "../features/shared/ScreenState";

// «Материалы»: свои материалы (из кабинета и из бота связанного номера) с путём «прислан, «Отбор», сигнал, выпуск»,
// форма нового материала; администратор переключается на все материалы.

type Props = {
  isAdmin: boolean;
  onUnauthorized: () => void;
  showToast: (text: string, tone?: "default" | "error") => void;
  onOpenCard?: (signalId: number) => void;
};

const STATE_MARK: Record<string, string> = { done: "✓", waiting: "…", stopped: "×" };

function formatDay(value: string | null): string {
  if (!value) return "";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? ""
    : date.toLocaleDateString("ru-RU", { day: "numeric", month: "long", timeZone: "Europe/Moscow" });
}

export function MaterialsTab({ isAdmin, onUnauthorized, showToast, onOpenCard }: Props) {
  const [scope, setScope] = useState<"mine" | "all">("mine");
  const [rows, setRows] = useState<CabinetMaterial[] | null>(null);
  const [total, setTotal] = useState(0);
  const [verdicts, setVerdicts] = useState<Verdict[]>([]);
  const [failed, setFailed] = useState<LoadFailure>(null);
  const [formOpen, setFormOpen] = useState(false);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const formWasOpen = useRef(false);
  // Форма закрылась («Назад», отправка): фокус на заголовок списка, а не на страницу.
  useEffect(() => {
    if (formWasOpen.current && !formOpen) headingRef.current?.focus();
    formWasOpen.current = formOpen;
  }, [formOpen]);
  const [attempt, setAttempt] = useState(0);
  useBackButton(formOpen ? () => setFormOpen(false) : null);

  useEffect(() => {
    let cancelled = false;
    setRows(null);
    setFailed(null);
    getMyMaterials(scope)
      .then((body) => {
        if (cancelled) return;
        setRows(body.materials);
        setTotal(body.total);
        setVerdicts(body.verdicts);
      })
      .catch((error) => {
        if (cancelled) return;
        if (error instanceof ApiError && error.status === 401) {
          onUnauthorized();
          return;
        }
        setFailed(failureOf(error));
      });
    return () => {
      cancelled = true;
    };
  }, [scope, attempt]);

  async function more() {
    try {
      const body = await getMyMaterials(scope, rows?.length ?? 0);
      setRows((current) => [...(current ?? []), ...body.materials]);
    } catch (error) {
      showToast(error instanceof Error ? error.message : "Не удалось загрузить материалы", "error");
    }
  }

  if (formOpen) {
    return (
      <MaterialForm verdicts={verdicts} showToast={showToast} onCancel={() => setFormOpen(false)}
        onSent={() => {
          setFormOpen(false);
          setScope("mine");
          setAttempt((value) => value + 1);
        }} />
    );
  }

  return (
    <section className="cabinetMaterials" aria-labelledby="cabinet-materials-heading">
      <div className="cabinetSectionHeader">
        <h1 id="cabinet-materials-heading" ref={headingRef} tabIndex={-1}>
          {scope === "all" ? "Все материалы" : "Мои материалы"}
        </h1>
        {/* Шкала оценок приходит со списком: пока её нет, форма открылась бы с пустой «Вашей оценкой». */}
        <button type="button" className="primaryButton" disabled={!verdicts.length} onClick={() => setFormOpen(true)}>
          Прислать материал
        </button>
      </div>
      {isAdmin ? (
        <div className="cabinetSegment" role="group" aria-label="Чьи материалы">
          {(["mine", "all"] as const).map((value) => (
            <button key={value} type="button" aria-pressed={scope === value}
              className={scope === value ? "cabinetSegmentButton active" : "cabinetSegmentButton"}
              onClick={() => {
                haptic.selection();
                setScope(value);
              }}>
              {value === "mine" ? "Мои" : "Все"}
            </button>
          ))}
        </div>
      ) : null}
      {failed ? (
        <ErrorState what="материалы" offline={failed === "offline"} onRetry={() => setAttempt((value) => value + 1)} />
      ) : rows === null ? (
        <LoadingState label="Загружаем материалы" onRetry={() => setAttempt((value) => value + 1)} />
      ) : !rows.length ? (
        <EmptyState>
          {scope === "all" ? "Материалов пока нет." : "Материалов пока нет. Пришлите ссылку, файл или событие со своей оценкой."}
        </EmptyState>
      ) : (
        <>
          <ul className="cabinetList">
            {rows.map((row) => (
              <li key={row.id} className="cabinetMaterial panel">
                <div className="cabinetMaterialHead">
                  <h2>{row.title}</h2>
                  <span className="metaText">
                    {row.kind_label} · {formatDay(row.created_at)} · {row.origin === "bot" ? "из бота" : "из кабинета"}
                    {scope === "all" ? ` · ${row.author}` : ""}
                  </span>
                </div>
                <ol className="cabinetPath" aria-label="Путь материала">
                  {row.path.map((step) => (
                    <li key={step.step} className={`cabinetPathStep ${step.state}`}>
                      <span className="cabinetPathMark" aria-hidden="true">{STATE_MARK[step.state]}</span>
                      {step.signal_id && onOpenCard ? (
                        <button type="button" className="authSwitchLink" onClick={() => onOpenCard(step.signal_id!)}>
                          {step.label}
                        </button>
                      ) : (
                        <span>{step.label}</span>
                      )}
                    </li>
                  ))}
                </ol>
                <p className="metaText">Оценка автора: {row.verdict_label}</p>
              </li>
            ))}
          </ul>
          {rows.length < total ? (
            <button type="button" className="ghostButton" onClick={() => void more()}>Показать ещё</button>
          ) : null}
        </>
      )}
    </section>
  );
}
