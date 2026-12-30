import { useEffect, useState, type FormEvent } from "react";
import { ApiError } from "../../api/client";
import { uploadDocument } from "../../api/documents";
import { detailText } from "../documents/documentUtils";
import { FileField } from "./FileField";

// Текст ДОСЛОВНО совпадает с ATTESTATION_TEXT в oiltech_digest/api.py: в базу
// пишется то, что человек реально прочитал. Аттестация: фиксация ответственности,
// и расхождение формулировок обесценивает её как доказательство.
const ATTESTATION_LABEL =
  "Подтверждаю, что вправе загрузить этот материал и передать его в обработку, " +
  "и что мне известно: его текст покидает контур для разбора моделью";

// Отчёт на разбор. Кнопка доступна всегда, условия проверяются при отправке и называются у своего поля.
export function ReportForm({ onDone, onCancel, onBusy, onUnauthorized }: {
  // id пуст, если сервер не назвал документ; again: такой файл уже загружали.
  onDone: (id: number | null, again: boolean) => void;
  onCancel: () => void;
  // Пока файл уходит, окно не закрывается (как в MaterialForm).
  onBusy: (busy: boolean) => void;
  onUnauthorized: () => void;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [attested, setAttested] = useState(false);
  const [checked, setChecked] = useState(false);
  const [refusal, setRefusal] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    onBusy(busy);
    return () => onBusy(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [busy]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const form = event.currentTarget;
    setChecked(true);
    setRefusal(null);
    if (!file || !attested) {
      form.querySelector<HTMLElement>(file ? "[name=attested]" : "[name=file]")?.focus();
      return;
    }
    setBusy(true);
    try {
      const answer = await uploadDocument(file, attested);
      onDone(answer.document?.id ? Number(answer.document.id) : null, answer.duplicate);
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        onUnauthorized();
        return;
      }
      // Тело ответа показываем как есть: 400/413/415/422/503 приходят с осмысленным detail, и подменять его общей
      // фразой значит скрыть причину отказа.
      setRefusal(detailText(error, "Не удалось загрузить файл. Проверьте связь и попробуйте ещё раз"));
      setBusy(false);
    }
  }

  return (
    <form className="mlForm" noValidate onSubmit={(event) => void submit(event)}>
      <p>Платформа выпишет из отчёта суть, заявления и числа с номерами страниц. Скан без распознанного текста разобрать нельзя. Отчёт и разбор увидите только вы.</p>
      <FileField label="PDF, PPTX или DOCX, до 25 МБ" accept=".pdf,.pptx,.docx" file={file} error={checked && !file ? "Выберите файл" : undefined}
        onPick={(picked) => { setFile(picked); setRefusal(null); }} />
      <div className="field">
        <label className="mlAttest">
          <input type="checkbox" name="attested" checked={attested} onChange={(event) => setAttested(event.target.checked)}
            aria-invalid={checked && !attested ? true : undefined} aria-describedby={checked && !attested ? "material-attested" : undefined} />
          {ATTESTATION_LABEL}
        </label>
        {checked && !attested ? <span className="fieldError" id="material-attested" role="alert">Без подтверждения файл в разбор не уйдёт</span> : null}
      </div>
      {refusal ? <div className="documentAlert bad" role="alert">{refusal}</div> : null}
      <div className="dialogActions">
        <button type="button" className="ghostButton" disabled={busy} onClick={onCancel}>Отмена</button>
        <button type="submit" className="primaryButton" disabled={busy}>{busy ? "Загружаем…" : "Разобрать"}</button>
      </div>
    </form>
  );
}
