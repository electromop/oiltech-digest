import { useId, useState } from "react";
import type { SignalDictionaries, SignalSort } from "../../api/signals";
import { CHOICE_FIELDS, COUNTRY_FILTER } from "./SignalCardChips";
import {
  ARRIVAL_FILTER_LABEL, COLLECTED_VIA_LABEL, CompanyGroupHint, FEEDBACK_FILTER, SignalCardFilters, arrivalPeriod,
  collectedViaText,
} from "./SignalCardFilters";
import type { CardFilterValues } from "./SignalCardFilters";
import { MATURITY_LABELS } from "./signalCardFormat";
import { haptic } from "../../telegram/webApp";

type Props = {
  searchIn: string;
  search: string;
  onSearch: (value: string) => void;
  theme: string;
  themes: string[];
  onTheme: (value: string) => void;
  sort: SignalSort;
  onSort: (value: SignalSort) => void;
  maturity: string;
  onMaturity: (value: string) => void;
  cardFilters: CardFilterValues;
  onCardFilters: (patch: Partial<CardFilterValues>) => void;
  dictionaries: SignalDictionaries | null;
  companyGroup?: string[];
  onReset: () => void;
  // Узкий экран: под поиском сразу «Фильтры», тема и порядок в панели (как в выбранном виде), выбранная тема чипом.
  narrow?: boolean;
};

// Поиск, тема и порядок на виду, остальные фильтры в панели «Фильтры · N», включённые чипами со снятием.
export function ShowcaseToolbar(props: Props) {
  const { cardFilters, onCardFilters, dictionaries } = props;
  const [open, setOpen] = useState(false);
  const panelId = useId();
  const narrow = Boolean(props.narrow);
  const themeField = (
    <label className="field">
      <span>Тема</span>
      <select value={props.theme} onChange={(event) => props.onTheme(event.target.value)}>
        <option value="">Все темы</option>
        {props.themes.map((item) => <option value={item} key={item}>{item}</option>)}
      </select>
    </label>
  );
  const sortField = (
    <label className="field">
      <span>Сортировка</span>
      <select value={props.sort} onChange={(event) => props.onSort(event.target.value as SignalSort)}>
        <option value="score_desc">Балл: по убыванию</option>
        <option value="date_desc">Сначала новые</option>
        <option value="score_asc">Балл: по возрастанию</option>
      </select>
    </label>
  );
  const active: Array<{ key: string; label: string; clear: () => void }> = [
    // На узком экране тема в панели: выбранную видно чипом.
    ...(narrow && props.theme ? [{ key: "theme", label: `Тема: ${props.theme}`, clear: () => props.onTheme("") }] : []),
    ...(props.maturity
      ? [{ key: "maturity", label: `Решение платформы: ${MATURITY_LABELS[props.maturity] || props.maturity}`, clear: () => props.onMaturity("") }]
      : []),
    ...CHOICE_FIELDS.filter(({ filter }) => cardFilters[filter]).map(({ filter, label }) => ({
      key: filter, label: `${label}: ${cardFilters[filter]}`, clear: () => onCardFilters({ [filter]: "" }),
    })),
    ...(cardFilters.country
      ? [{ key: "country", label: `${COUNTRY_FILTER.label}: ${cardFilters.country}`, clear: () => onCardFilters({ country: "" }) }]
      : []),
    ...(cardFilters.company.trim()
      ? [{ key: "company", label: `Компания: ${cardFilters.company.trim()}`, clear: () => onCardFilters({ company: "" }) }]
      : []),
    // Период как один фильтр: один чип снимает обе границы.
    ...(cardFilters.arrivalFrom || cardFilters.arrivalTo
      ? [{
          key: "arrival", label: `${ARRIVAL_FILTER_LABEL}: ${arrivalPeriod(cardFilters)}`,
          clear: () => onCardFilters({ arrivalFrom: "", arrivalTo: "" }),
        }]
      : []),
    ...(cardFilters.feedback
      ? [{ key: "feedback", label: FEEDBACK_FILTER.choices[cardFilters.feedback], clear: () => onCardFilters({ feedback: "" }) }]
      : []),
    // Несколько способов: один фильтр, один чип снимает весь выбор.
    ...(cardFilters.collectedVia.length
      ? [{
          key: "collectedVia",
          label: `${COLLECTED_VIA_LABEL}: ${collectedViaText(cardFilters.collectedVia, dictionaries?.collected_via)}`,
          clear: () => onCardFilters({ collectedVia: [] }),
        }]
      : []),
  ];
  return (
    <>
      <div className={narrow ? "articlesFiltersRow signalToolbar signalToolbarNarrow" : "articlesFiltersRow signalToolbar"}>
        <label className="field">
          <span>Поиск</span>
          <input
            value={props.search}
            onChange={(event) => props.onSearch(event.target.value)}
            placeholder={`Поиск по ${props.searchIn}: название, суть, источник, #номер`}
            // Не длиннее, чем принимает API (q ≤ 200): иначе 422 с сырым текстом ошибки.
            maxLength={200}
          />
        </label>
        {narrow ? null : themeField}
        {narrow ? null : sortField}
        <button
          type="button"
          className={open ? "primaryButton signalFiltersButton" : "ghostButton signalFiltersButton"}
          aria-expanded={open}
          aria-controls={panelId}
          onClick={() => {
            haptic.selection();
            setOpen((current) => !current);
          }}
        >
          {active.length ? `Фильтры · ${active.length}` : "Фильтры"}
        </button>
      </div>

      {active.length ? (
        <div className="signalActiveFilters" role="group" aria-label="Включённые фильтры">
          {active.map((item) => (
            <button type="button" key={item.key} className="signalChip signalFilterChip" aria-label={`Снять: ${item.label}`}
              onClick={item.clear}>
              {item.label} <span aria-hidden="true">×</span>
            </button>
          ))}
          <button type="button" className="ghostButton compactButton" onClick={props.onReset}>
            Сбросить
          </button>
        </div>
      ) : null}

      {open ? (
        <div className="signalFilterPanel revealIn" id={panelId} role="group" aria-label="Фильтры">
          {narrow ? themeField : null}
          {narrow ? sortField : null}
          <label className="field">
            <span>Решение платформы</span>
            <select value={props.maturity} onChange={(event) => props.onMaturity(event.target.value)}>
              <option value="">Любое решение</option>
              <option value="watch">Наблюдать</option>
              <option value="shortlist">Кандидат</option>
              <option value="proven">Подтверждено</option>
              <option value="reject">Отклонено</option>
            </select>
          </label>
          <SignalCardFilters dictionaries={dictionaries} values={cardFilters} onChange={onCardFilters} />
        </div>
      ) : null}
      {/* Кого добавил фильтр «всё про компанию» (дочки): видно и при закрытой панели. */}
      <CompanyGroupHint company={cardFilters.company} group={props.companyGroup} />
    </>
  );
}
