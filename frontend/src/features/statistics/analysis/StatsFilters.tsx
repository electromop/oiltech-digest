import type { StatsFilters, StatsShowcase } from "../../../api/statsAnalysis";
import styles from "./analysis.module.css";

const SHOWCASES: { value: StatsShowcase | null; label: string }[] = [
  { value: null, label: "Обе витрины" }, { value: "technology", label: "Техрадар" }, { value: "business", label: "Бизнес-лента" },
];

type Props = {
  filters: StatsFilters;
  options: { themes: string[]; countries: string[] } | null;
  onChange: (filters: StatsFilters) => void;
};

// Фильтры сверху: витрина, страна события, тема. Только они сужают выборку; нажатия на графиках её не меняют.
export function StatsFiltersBar({ filters, options, onChange }: Props) {
  const countries = withCurrent(options?.countries ?? [], filters.country);
  const themes = withCurrent(options?.themes ?? [], filters.theme);
  const active = Boolean(filters.showcase || filters.country || filters.theme);
  return (
    <section className={styles.filters} aria-label="Фильтры статистики">
      <div className="periodSwitch" role="group" aria-label="Витрина">
        {SHOWCASES.map((item) => (
          <button key={item.label} type="button" className={filters.showcase === item.value ? "primaryButton" : "ghostButton"}
            aria-pressed={filters.showcase === item.value} onClick={() => onChange({ ...filters, showcase: item.value })}>
            {item.label}
          </button>
        ))}
      </div>
      <label className="field">
        <span>Страна события</span>
        <select value={filters.country ?? ""} onChange={(event) => onChange({ ...filters, country: event.target.value || null })}>
          <option value="">Все страны</option>
          {countries.map((name) => <option key={name} value={name}>{name}</option>)}
        </select>
      </label>
      <label className="field">
        <span>Тема</span>
        <select value={filters.theme ?? ""} onChange={(event) => onChange({ ...filters, theme: event.target.value || null })}>
          <option value="">Все темы</option>
          {themes.map((name) => <option key={name} value={name}>{name}</option>)}
        </select>
      </label>
      {active && (
        <button type="button" className="ghostButton" onClick={() => onChange({ showcase: null, country: null, theme: null })}>
          Сбросить фильтры
        </button>
      )}
    </section>
  );
}

function withCurrent(values: string[], current: string | null): string[] {
  return current && !values.includes(current) ? [current, ...values] : values;
}
