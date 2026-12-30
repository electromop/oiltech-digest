import { useRef } from "react";
import { formatSize } from "../documents/documentUtils";
import { Icon } from "../feedbackJournal/icons";

// Выбор файла одной кнопкой: родное поле браузера спрятано, имя и размер выбранного видны в самой кнопке.
export function FileField({ label, accept, file, error, onPick }: {
  label: string;
  accept: string;
  file: File | null;
  error?: string;
  onPick: (file: File) => void;
}) {
  const picker = useRef<HTMLInputElement>(null);
  return (
    <div className="field">
      <span id="material-file-label">{label}</span>
      <button type="button" name="file" id="material-file" className="mlFile" aria-labelledby="material-file-label material-file"
        aria-invalid={error ? true : undefined} aria-describedby={error ? "material-file-error" : undefined} onClick={() => picker.current?.click()}>
        <Icon name="clip" size={18} />{file ? <b>{file.name}</b> : "Выбрать файл"}{file ? <small>{formatSize(file.size)}, заменить</small> : null}
      </button>
      <input ref={picker} type="file" accept={accept} hidden tabIndex={-1} aria-hidden="true" onChange={(event) => {
        const [picked] = event.target.files ?? [];
        if (picked) onPick(picked);
        event.target.value = "";
      }} />
      {error ? <span className="fieldError" id="material-file-error" role="alert">{error}</span> : null}
    </div>
  );
}
