import { useRef, type KeyboardEvent } from "react";

// Вкладки раздела. Клавишей Tab в них один заход, дальше стрелками, как в «Статистике» и «Обратной связи».

type Item<Key> = { key: Key; title: string; count: number; off?: boolean };

export function Tabs<Key extends string>({ label, className, items, open, onOpen }: { label: string; className: string; items: Item<Key>[];
  open: Key; onOpen: (key: Key) => void }) {
  const box = useRef<HTMLDivElement>(null);
  function onKeyDown(event: KeyboardEvent) {
    const live = items.filter((one) => !one.off);
    const at = live.findIndex((one) => one.key === open);
    const to = { ArrowRight: at + 1, ArrowLeft: at - 1 + live.length, Home: 0, End: live.length - 1 }[event.key];
    if (to === undefined) return;
    event.preventDefault();
    const next = live[to % live.length].key;
    onOpen(next);
    box.current?.querySelector<HTMLElement>(`[data-tab="${next}"]`)?.focus();
  }
  return (
    <div ref={box} className={className} role="tablist" aria-label={label} onKeyDown={onKeyDown}>
      {items.map(({ key, title, count, off }) => (
        <button key={key} type="button" role="tab" data-tab={key} aria-selected={open === key} tabIndex={open === key ? 0 : -1} disabled={off}
          onClick={() => onOpen(key)}><span>{title}</span> <b>{count}</b></button>
      ))}
    </div>
  );
}
