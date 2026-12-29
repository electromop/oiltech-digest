// Группа кнопок-фильтров: клавишей Tab в неё один заход, дальше стрелками. Без этого до первого решения пришлось бы пройти
// каждую плашку.

import { useEffect, useRef, type KeyboardEvent, type ReactNode, type RefObject } from "react";
import { Icon } from "./icons";

export function Toolbar({ label, className, children }: { label: string; className: string; children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const items = [...(box.current?.querySelectorAll<HTMLButtonElement>("button") ?? [])];
    const open = items.filter((one) => !one.disabled);
    const main = open.find((one) => one.getAttribute("aria-pressed") === "true") ?? open[0];
    for (const one of items) one.tabIndex = one === main ? 0 : -1;
  });

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    const step = event.key === "ArrowRight" ? 1 : event.key === "ArrowLeft" ? -1 : 0;
    if (!step && event.key !== "Home" && event.key !== "End") return;
    const open = [...event.currentTarget.querySelectorAll<HTMLButtonElement>("button:not(:disabled)")];
    const at = open.indexOf(document.activeElement as HTMLButtonElement);
    if (at < 0) return;
    event.preventDefault();
    open[event.key === "Home" ? 0 : event.key === "End" ? open.length - 1 : (at + step + open.length) % open.length].focus();
  }

  return <div ref={box} role="toolbar" aria-label={label} className={className} onKeyDown={onKeyDown}>{children}</div>;
}

const SHOWCASES = [["", "Обе витрины", "Обе"], ["business", "Бизнес-лента", "Бизнес"], ["technology", "Технологический радар", "Радар"]] as const;

// short: рядом ещё одно поле, полные имена витрин помещаются только на большом экране.
export function ShowcaseSwitch({ value, onChange, short = false }: { value: string; onChange: (key: string) => void; short?: boolean }) {
  return (
    <Toolbar label="Витрина" className={short ? "fdSwitch fdSwitchShort" : "fdSwitch"}>
      {SHOWCASES.map(([key, title, short]) => (
        <button key={key} type="button" aria-pressed={value === key} aria-label={title} onClick={() => onChange(key)}>
          <span className="fdWide">{title}</span><span className="fdShort">{short}</span></button>
      ))}
    </Toolbar>
  );
}

export function SearchField({ value, onChange, placeholder, label, autoFocus = false, field: given }: {
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
  label: string;
  autoFocus?: boolean;
  // Поле нужно снаружи: «Сбросить» возвращает в него фокус.
  field?: RefObject<HTMLInputElement>;
}) {
  const own = useRef<HTMLInputElement>(null);
  const field = given ?? own;
  useEffect(() => { if (autoFocus) field.current?.focus({ preventScroll: true }); }, [autoFocus, field]);
  return (
    <label className="fdSearch">
      <Icon name="radar" size={20} />
      <input ref={field} value={value} placeholder={placeholder} aria-label={label} onChange={(event) => onChange(event.target.value)} />
      {value ? (
        <button type="button" aria-label="Очистить поиск" onClick={() => { onChange(""); field.current?.focus(); }}>
          <Icon name="cross" size={18} />
        </button>
      ) : null}
    </label>
  );
}
