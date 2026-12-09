import { useEffect, useState } from "react";
import { ApiError } from "../api/client";
import { createDownload, getIssues } from "../api/cabinet";
import type { ClosedIssue } from "../api/cabinet";
import { downloadFile, haptic } from "../telegram/webApp";
import { EmptyState, ErrorState, LoadingState, failureOf, type LoadFailure } from "../features/shared/ScreenState";

// «Выпуски»: PDF выпусков закрытых месяцев, тот же, что на экране «Дайджест». Скачивание по одноразовой ссылке: в
// Telegram системным окном, в браузере обычным скачиванием; через чат файлы не идут.

type Props = {
  onUnauthorized: () => void;
  showToast: (text: string, tone?: "default" | "error") => void;
};

function materialsWord(count: number): string {
  const tail = count % 100;
  if (tail >= 11 && tail <= 14) return "материалов";
  if (count % 10 === 1) return "материал";
  if ([2, 3, 4].includes(count % 10)) return "материала";
  return "материалов";
}

export function IssuesTab({ onUnauthorized, showToast }: Props) {
  const [issues, setIssues] = useState<ClosedIssue[] | null>(null);
  const [failed, setFailed] = useState<LoadFailure>(null);
  const [attempt, setAttempt] = useState(0);
  const [busy, setBusy] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setIssues(null);
    setFailed(null);
    getIssues()
      .then((body) => {
        if (!cancelled) setIssues(body.issues);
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
  }, [attempt]);

  async function download(issue: ClosedIssue) {
    setBusy(issue.month);
    try {
      const link = await createDownload("issue_pdf", issue.month);
      // Отказ в системном окне Telegram: ничего не скачано, отклика успеха нет.
      if (await downloadFile(link.url, link.file_name)) haptic.success();
    } catch (error) {
      haptic.error();
      showToast(error instanceof Error ? error.message : "Не удалось скачать выпуск", "error");
    } finally {
      setBusy(null);
    }
  }

  return (
    <section className="cabinetIssues" aria-labelledby="cabinet-issues-heading">
      <div className="cabinetSectionHeader">
        <h1 id="cabinet-issues-heading">Выпуски</h1>
      </div>
      {failed ? (
        <ErrorState what="выпуски" offline={failed === "offline"} onRetry={() => setAttempt((value) => value + 1)} />
      ) : issues === null ? (
        <LoadingState label="Загружаем выпуски" onRetry={() => setAttempt((value) => value + 1)} />
      ) : !issues.length ? (
        <EmptyState action={
          <button type="button" className="ghostButton compactButton" onClick={() => setAttempt((value) => value + 1)}>
            Обновить
          </button>
        }>
          Выпусков закрытых месяцев пока нет. Выпуск месяца появится здесь после его закрытия.
        </EmptyState>
      ) : (
        <ul className="cabinetList">
          {issues.map((issue) => (
            <li key={issue.month} className="cabinetIssue panel">
              <div>
                {/* Подпись месяца с сервера для текста («октябрь 2026»), в заголовке строки с прописной. */}
                <h2>{issue.label.charAt(0).toUpperCase() + issue.label.slice(1)}</h2>
                <span className="metaText">{issue.materials} {materialsWord(issue.materials)}</span>
              </div>
              <button type="button" className="primaryButton" disabled={busy !== null}
                aria-label={`Скачать PDF выпуска: ${issue.label}`} onClick={() => void download(issue)}>
                {busy === issue.month ? "Готовим PDF…" : "Скачать PDF"}
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
