import { useEffect, useMemo, useRef, useState, type FormEvent, type MutableRefObject } from "react";
import { ApiError } from "../../api/client";
import { submitMaterial, type Material, type Verdict } from "../../api/cabinet";
import { updateColleagueMaterial } from "../../api/materials";
import { haptic } from "../../telegram/webApp";
import { detailText } from "../documents/documentUtils";
import { Icon, type IconName } from "../feedbackJournal/icons";
import { FileField } from "./FileField";

// Материал: новый или правка присланного (правит администратор). У нового сначала выбор, что присылают, потом поля под
// него; у присланного вид, файл и автор не меняются. Поля и шкала те же, что у бота. Ключ формы защищает от двойной
// отправки.

type Kind = "link" | "file" | "event";
const KINDS: Array<{ value: Kind; icon: IconName; name: string; hint: string }> = [
  { value: "link", icon: "link", name: "Ссылка", hint: "новость, статья, страница компании" },
  { value: "file", icon: "file", name: "Файл", hint: "отчёт, презентация, таблица" },
  { value: "event", icon: "message", name: "Событие", hint: "расскажете своими словами" },
];
const FILE_ACCEPT = ".pdf,.docx,.xlsx,.pptx,.doc,.xls,.ppt,.png,.jpg,.jpeg,.webp";
const DESCRIPTION_MIN = 20;

const newKey = () => (typeof crypto !== "undefined" && "randomUUID" in crypto ? crypto.randomUUID()
  : `k-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`);
const titleOf = (file: File) => file.name.replace(/\.[^.]+$/, "").replace(/[_\s]+/g, " ").trim().slice(0, 200);
const fieldsOf = (material?: Material) => ({
  url: material?.url ?? "", title: material?.title ?? "", description: material?.description ?? "",
  companies: material?.companies.join(", ") ?? "", verdict: material?.verdict ?? "", comment: material?.verdict_comment ?? "",
});

// Набранное в новой форме. Окно закрылось само (Escape, нажатие мимо, «Назад»): при следующем открытии всё на месте.
export type Draft = { kind: Kind; file: File | null; fields: ReturnType<typeof fieldsOf> };

export function MaterialForm({ material, draft, verdicts, onDone, onCancel, onBusy, onUnauthorized }: {
  material?: Material;
  draft?: MutableRefObject<Draft | null>;
  verdicts: Verdict[];
  onDone: (id: number) => void;
  onCancel: () => void;
  // Пока форма отправляется, окно не закрывается: ответ пришёл бы в пустоту, а набранное пропало бы при отказе.
  onBusy: (busy: boolean) => void;
  onUnauthorized: () => void;
}) {
  const key = useMemo(newKey, []);
  const form = useRef<HTMLFormElement>(null);
  const [kind, setKind] = useState<Kind>(draft?.current?.kind ?? material?.kind ?? "link");
  const [file, setFile] = useState<File | null>(draft?.current?.file ?? null);
  const [fields, setFields] = useState(draft?.current?.fields ?? fieldsOf(material));
  const [checked, setChecked] = useState(false);
  const [refusal, setRefusal] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (draft) draft.current = { kind, file, fields }; }, [draft, kind, file, fields]);
  useEffect(() => {
    onBusy(busy);
    return () => onBusy(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [busy]);
  const set = (patch: Partial<typeof fields>) => setFields((now) => ({ ...now, ...patch }));

  const problems: Record<string, string | undefined> = {
    url: kind === "link" && !/^https?:\/\/[^\s/]+\.\S+$/i.test(fields.url.trim()) ? "Вставьте адрес, он начинается с http:// или https://" : undefined,
    file: !material && kind === "file" && !file ? "Выберите файл" : undefined,
    title: fields.title.trim() ? undefined : "Назовите материал одной строкой",
    description: fields.description.trim().length < DESCRIPTION_MIN ? `Напишите чуть подробнее, хотя бы ${DESCRIPTION_MIN} знаков` : undefined,
    verdict: fields.verdict ? undefined : "Выберите оценку",
  };
  const problem = (name: string) => (checked && problems[name] ? <span className="fieldError" id={`material-${name}`} role="alert">{problems[name]}</span> : null);
  const invalid = (name: string) => (checked && problems[name] ? { "aria-invalid": true, "aria-describedby": `material-${name}` } : {});

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setChecked(true);
    setRefusal(null);
    const worst = Object.keys(problems).find((name) => problems[name]);
    if (worst) {
      haptic.error();
      form.current?.querySelector<HTMLElement>(`[name="${worst}"]`)?.focus();
      return;
    }
    const url = fields.url.trim();
    const common = {
      title: fields.title.trim(), description: fields.description.trim(), verdict: fields.verdict,
      companies: fields.companies.split(/[,;\n]/).map((one) => one.trim()).filter(Boolean),
    };
    setBusy(true);
    try {
      const answer = material
        ? await updateColleagueMaterial(material.id, { ...common, verdict_comment: fields.comment.trim(), ...(kind === "link" ? { url } : {}) })
        : await submitMaterial({ ...common, kind, url: kind === "link" ? url : undefined, verdict_comment: fields.comment.trim() || undefined }, key,
          kind === "file" ? file : null);
      haptic.success();
      if (draft) draft.current = null;
      onDone(answer.material.id);
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        onUnauthorized();
        return;
      }
      haptic.error();
      setRefusal(detailText(error, `Не удалось ${material ? "сохранить" : "отправить"} материал. Проверьте связь и попробуйте ещё раз`));
      setBusy(false);
    }
  }

  return (
    <form ref={form} className="mlForm" noValidate onSubmit={(event) => void submit(event)}>
      {material ? null : (
        <div className="mlKinds" role="radiogroup" aria-label="Что присылаете">
          {KINDS.map((one) => (
            <label key={one.value} className="mlKind">
              <input type="radio" name="kind" value={one.value} checked={kind === one.value} onChange={() => setKind(one.value)} />
              <Icon name={one.icon} size={24} /><b>{one.name}</b><small>{one.hint}</small>
            </label>
          ))}
        </div>
      )}
      {kind === "link" ? (
        <label className="field"><span>Адрес страницы</span>
          <input name="url" type="url" inputMode="url" autoComplete="off" spellCheck={false} placeholder="https://" value={fields.url} onChange={(event) => set({ url: event.target.value })} {...invalid("url")} />
          {problem("url")}
        </label>
      ) : null}
      {kind === "file" && !material ? (
        <FileField label="Файл, до 20 МБ" accept={FILE_ACCEPT} file={file} error={checked ? problems.file : undefined} onPick={(picked) => {
          // Заголовок от имени файла сменяется вместе с файлом; написанный человеком остаётся.
          if (!fields.title.trim() || file && fields.title === titleOf(file)) set({ title: titleOf(picked) });
          setFile(picked);
        }} />
      ) : null}
      <label className="field"><span>Заголовок одной строкой</span>
        <input name="title" maxLength={200} value={fields.title} onChange={(event) => set({ title: event.target.value })} {...invalid("title")} />
        {problem("title")}
      </label>
      <label className="field"><span>{kind === "event" ? "Что произошло, кто участвует и чем это важно" : "О чём материал и чем он важен"}</span>
        <textarea name="description" maxLength={4000} rows={material ? 8 : 3} value={fields.description} onChange={(event) => set({ description: event.target.value })} {...invalid("description")} />
        {problem("description")}
      </label>
      <label className="field"><span>{material ? "Оценка автора" : "Ваша оценка"}</span>
        <select name="verdict" value={fields.verdict} onChange={(event) => set({ verdict: event.target.value })} {...invalid("verdict")}>
          <option value="">Выберите</option>
          {verdicts.map((one) => <option key={one.value} value={one.value}>{one.label}</option>)}
        </select>
        {problem("verdict")}
      </label>
      <label className="field"><span>Почему такая оценка, можно не писать</span>
        <textarea name="comment" maxLength={1000} rows={2} value={fields.comment} onChange={(event) => set({ comment: event.target.value })} />
      </label>
      <label className="field"><span>Компании через запятую, можно не писать</span>
        <input name="companies" value={fields.companies} onChange={(event) => set({ companies: event.target.value })} />
      </label>
      {refusal ? <div className="documentAlert bad" role="alert">{refusal}</div> : null}
      <div className="dialogActions">
        <button type="button" className="ghostButton" disabled={busy} onClick={() => { if (draft) draft.current = null; onCancel(); }}>Отмена</button>
        <button type="submit" className="primaryButton" disabled={busy}>
          {material ? (busy ? "Сохраняем…" : "Сохранить") : (busy ? "Отправляем…" : "Прислать")}
        </button>
      </div>
    </form>
  );
}
