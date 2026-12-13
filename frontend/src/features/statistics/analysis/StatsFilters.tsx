import type { StatsFilters, StatsShowcase } from "../../../api/statsAnalysis";
import { PeriodPicker } from "../PeriodPicker";
import type { Range } from "../period";
import styles from "./analysis.module.css";

type Props = {
  range: Range;
  today: string;
  onRangeChange: (range: Range) => void;
  filters: StatsFilters;
  options: { themes: string[]; countries: string[] } | null;
  onChange: (filters: StatsFilters) => void;
};

// Фильтры одной строкой: период, витрина, страна события, тема. Только они задают выборку; нажатия на графиках её не
// меняют.
export function StatsFiltersBar({ range, today, onRangeChange, filters, options, onChange }: Props) {
  const countries = withCurrent(options?.countries ?? [], filters.country);
  const themes = withCurrent(options?.themes ?? [], filters.theme);
  const active = Boolean(filters.showcase || filters.country || filters.theme);
  return (
    <section className={styles.filters} aria-label="Фильтры статистики">
      <PeriodPicker range={range} today={today} onChange={onRangeChange} />
      <label className="field">
        <span>Витрина</span>
        <select value={filters.showcase ?? ""}
          onChange={(event) => onChange({ ...filters, showcase: (event.target.value || null) as StatsShowcase | null })}>
          <option value="">Обе витрины</option>
          <option value="technology">Технологический радар</option>
          <option value="business">Бизнес-лента</option>
        </select>
      </label>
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
          Сбросить
        </button>
      )}
    </section>
  );
}

function withCurrent(values: string[], current: string | null): string[] {
  return current && !values.includes(current) ? [current, ...values] : values;
}
