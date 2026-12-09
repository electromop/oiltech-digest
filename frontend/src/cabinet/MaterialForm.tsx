import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { submitMaterial } from "../api/cabinet";
import type { MaterialForm as MaterialFields, Verdict } from "../api/cabinet";
import { useMainButton, useNativeButtonSet } from "../telegram/buttons";
import { haptic } from "../telegram/webApp";

// Форма материала в кабинете: те же поля и та же шкала из девяти оценок, что у бота; запись тем же путём. Ключ формы
// защищает от двойной отправки. В Telegram «Отправить» главной кнопкой Telegram.

const KINDS: Array<{ value: MaterialFields["kind"]; label: string }> = [
  { value: "link", label: "Ссылка с описанием" },
  { value: "file", label: "Файл с описанием" },
  { value: "event", label: "Событие своими словами" },
];
const FILE_ACCEPT = ".pdf,.docx,.xlsx,.pptx,.doc,.xls,.ppt,.png,.jpg,.jpeg,.webp";

function newKey(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `k-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

type Props = {
  verdicts: Verdict[];
  onSent: () => void;
  onCancel: () => void;
  showToast: (text: string, tone?: "default" | "error") => void;
};

export function MaterialForm({ verdicts, onSent, onCancel, showToast }: Props) {
  // Кнопки Telegram по каждой: «Отправить» главной кнопкой, «Отмена» кнопкой «Назад» (её ставит вкладка); чего клиент
  // Telegram не умеет, форма рисует своей кнопкой.
  const native = useNativeButtonSet();
  const key = useMemo(newKey, []);
  const headingRef = useRef<HTMLHeadingElement>(null);
  // Новый экран: фокус на его заголовок, чтение с экрана и клавиатура начинают с формы.
  useEffect(() => headingRef.current?.focus(), []);
  const [kind, setKind] = useState<MaterialFields["kind"]>("link");
  const [url, setUrl] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [companies, setCompanies] = useState("");
  const [verdict, setVerdict] = useState("");
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);

  async function send(event?: FormEvent) {
    event?.preventDefault();
    if (busy) return;
    setBusy(true);
    try {
      await submitMaterial({
        kind,
        url: kind === "link" ? url.trim() : undefined,
        title: title.trim(),
        description: description.trim(),
        companies: companies.split(/[,;\n]/).map((item) => item.trim()).filter(Boolean),
        verdict,
        verdict_comment: comment.trim() || undefined,
      }, key, kind === "file" ? file : null);
      haptic.success();
      showToast("Материал отправлен: его решит «Отбор», путь виден в списке");
      onSent();
    } catch (error) {
      haptic.error();
      showToast(error instanceof Error ? error.message : "Не удалось отправить материал", "error");
    } finally {
      setBusy(false);
    }
  }

  useMainButton(native.main ? { text: "Отправить материал", onClick: () => void send(), progress: busy } : null);

  return (
    <form className="cabinetForm panel" noValidate onSubmit={(event) => void send(event)}>
      <h2 ref={headingRef} tabIndex={-1}>Прислать материал</h2>
      <fieldset className="cabinetChoice">
        <legend>Что присылаете</legend>
        {KINDS.map((item) => (
          <label key={item.value} className="cabinetChoiceItem">
            <input type="radio" name="material-kind" value={item.value} checked={kind === item.value}
              onChange={() => setKind(item.value)} />
            <span>{item.label}</span>
          </label>
        ))}
      </fieldset>
      {kind === "link" ? (
        <label className="field">
          <span>Ссылка</span>
          <input type="url" inputMode="url" value={url} onChange={(event) => setUrl(event.target.value)}
            placeholder="https://…" autoComplete="off" />
        </label>
      ) : null}
      {kind === "file" ? (
        <label className="field">
          <span>Файл: PDF, документ, таблица, презентация или картинка, до 20 МБ</span>
          <input type="file" accept={FILE_ACCEPT} onChange={(event) => setFile(event.target.files?.[0] ?? null)} />
        </label>
      ) : null}
      <label className="field">
        <span>Заголовок одной строкой</span>
        <input value={title} onChange={(event) => setTitle(event.target.value)} maxLength={200}
          placeholder="о чём материал" />
      </label>
      <label className="field">
        <span>{kind === "event" ? "Что произошло, кто участники, когда и чем важно" : "Описание: что и чем важно"}</span>
        <textarea value={description} onChange={(event) => setDescription(event.target.value)} maxLength={4000} />
      </label>
      <label className="field">
        <span>Компании через запятую (можно пусто)</span>
        <input value={companies} onChange={(event) => setCompanies(event.target.value)} />
      </label>
      <label className="field">
        <span>Ваша оценка</span>
        <select value={verdict} onChange={(event) => setVerdict(event.target.value)}>
          <option value="">Выберите по шкале платформы</option>
          {verdicts.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
        </select>
      </label>
      <label className="field">
        <span>Комментарий к оценке (можно пусто)</span>
        <input value={comment} onChange={(event) => setComment(event.target.value)} maxLength={1000} />
      </label>
      {native.main && native.back ? null : (
        <div className="authActions">
          {native.main ? null : <button type="submit" className="primaryButton" disabled={busy}>Отправить материал</button>}
          {native.back ? null : <button type="button" className="ghostButton" onClick={onCancel}>Отмена</button>}
        </div>
      )}
    </form>
  );
}
