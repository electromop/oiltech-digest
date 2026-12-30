import { useMemo, useState } from "react";
import type { IndustryEvent } from "../../api/industryEvents";
import { orderKey } from "./dates";
import { eventId } from "./EventRow";
import { areaOf } from "./geo";
import { scrollToElement } from "./measure";
import { inScope, isHome, type Scope } from "./model";
import { monthOf } from "./Months";

// Что показано в разделе: вкладка «Впереди», «Прошли» или «Мои», карта России или мира, выбранная область, раскрытые
// месяцы. Одно и то же на компьютере и в телефоне.

export type Tab = "next" | "past" | "mine";
export const TABS: [Tab, string][] = [["next", "Впереди"], ["past", "Прошли"], ["mine", "Мои"]];

const byStart = (a: IndustryEvent, b: IndustryEvent) => orderKey(a).localeCompare(orderKey(b)) || a.name.localeCompare(b.name, "ru");
const lastFirst = (a: IndustryEvent, b: IndustryEvent) => (b.ends_on ?? b.month ?? "").localeCompare(a.ends_on ?? a.month ?? "")
  || a.name.localeCompare(b.name, "ru");
const monthsOf = (list: IndustryEvent[]) => [...new Set(list.map(monthOf))];

export function useEventsView(events: IndustryEvent[]) {
  const [tab, setTab] = useState<Tab>("next");
  const [scope, setScope] = useState<Scope>("ru");
  const [theme, setTheme] = useState("");
  const [area, setArea] = useState<string | null>(null);
  // null: месяцы по умолчанию, в «Моих» все раскрыты, иначе все свёрнуты.
  const [opened, setOpened] = useState<string[] | null>(null);
  const [lit, setLit] = useState<number[]>([]);

  const inTab = useMemo(() => {
    const list = events.filter((e) => (tab === "mine" ? e.planned : e.past === (tab === "past")));
    return list.sort(tab === "past" ? lastFirst : byStart);
  }, [events, tab]);
  // Темы, у которых на открытой карте есть мероприятия. Тема, которой здесь нет, отбор не держит: иначе экран был бы пуст.
  const themes = useMemo(() => new Set(inTab.filter((e) => tab === "mine" || inScope(e, scope)).map((e) => e.theme)), [inTab, tab, scope]);
  const chosen = themes.has(theme) ? theme : "";
  const side = useMemo(() => inTab.filter((e) => !chosen || e.theme === chosen), [inTab, chosen]);
  const here = useMemo(() => side.filter((e) => inScope(e, scope)), [side, scope]);
  const there = useMemo(() => side.filter((e) => !inScope(e, scope)), [side, scope]);
  // «Мои» показывают в списке сразу Россию и мир, остальные вкладки идут за открытой картой.
  const shown = useMemo(() => (tab === "mine" && !area ? side : here.filter((e) => !area || areaOf(e) === area)), [side, here, area, tab]);
  const areas = useMemo(() => [...new Set(here.map(areaOf))].filter(Boolean).sort((a, b) => a.localeCompare(b, "ru")), [here]);
  const open = opened ?? (tab === "mine" ? monthsOf(shown) : []);

  const reset = () => {
    setArea(null);
    setOpened(null);
    setLit([]);
  };

  return {
    tab, scope, other: (scope === "ru" ? "world" : "ru") as Scope, theme: chosen, themes, area, areas, side, here, there, shown, open, lit, setLit, setTheme,
    counts: { next: events.filter((e) => !e.past).length, past: events.filter((e) => e.past).length, mine: events.filter((e) => e.planned).length } as Record<Tab, number>,
    turn(to: Tab) { setTab(to); setTheme(""); reset(); },
    swap(to: Scope) { setScope(to); reset(); },
    // Выбор области раскрывает её месяцы, снятие выбора снова всё сворачивает.
    pick(name: string | null, where: Scope = scope) {
      setScope(where);
      setArea(name);
      setOpened(name ? monthsOf(side.filter((e) => inScope(e, where) && areaOf(e) === name)) : null);
    },
    toggle(key: string) { setOpened(open.includes(key) ? open.filter((one) => one !== key) : [...open, key]); },
    setOpen: (keys: string[]) => setOpened(keys),
    // Показать мероприятие строкой: на его вкладке и карте, месяц раскрыт, строка подсвечена и видна.
    reveal(e: IndustryEvent) {
      const fits = tab === "mine" ? e.planned : e.past === (tab === "past");
      const stays = fits && (tab === "mine" || inScope(e, scope));
      if (!fits) setTab(e.past ? "past" : "next");
      if (!inScope(e, scope)) setScope(isHome(e) ? "ru" : "world");
      if (area && areaOf(e) !== area) setArea(null);
      if (chosen && e.theme !== chosen) setTheme("");
      setOpened(stays ? [...new Set([...open, monthOf(e)])] : [monthOf(e)]);
      setLit([e.id]);
      scrollToElement(eventId(e.id), "center");
    },
  };
}
