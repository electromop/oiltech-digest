import { useEffect, useId, useState } from "react";
import { useNativeButtons } from "../../telegram/buttons";
import { listSignals, type SignalDictionaries } from "../../api/signals";
import type { Signal, SignalFeedbackPayload } from "../../api/types";

// Форма ОС (#188, спека #187; ОС v2): одна, как в технологическом радаре, у любой карточки обеих витрин и в
// «Отклонённых», при любом происхождении (находка поиска, сигнал ленты, материал коллеги) и категории. Действия по
// полям формы сразу применяет только отметка администратора; это решает сервер. Раскрывающееся поле «Атрибуты
// сигнала» правит атрибут карточки значением из справочников витрин.

// Атрибуты карточки в поле «Атрибуты сигнала»: поле отметки, подпись, справочник (choice) или строка (text); hint: как
// вписать строку, видимой подсказкой под полем.
export type AttributeField = "theme" | "event_type" | "region" | "event_countries" | "technology_class"
  | "technology_maturity" | "participants" | "event_date" | "oilfield_relevance";

export const ATTRIBUTE_FIELDS: Array<{ field: AttributeField; label: string; hint?: string }> = [
  { field: "theme", label: "Тема" },
  { field: "event_type", label: "Тип события" },
  { field: "region", label: "Регион" },
  { field: "event_countries", label: "Страны события", hint: "До трёх стран через «;»." },
  { field: "technology_class", label: "Класс технологии" },
  { field: "technology_maturity", label: "Стадия (зрелость)" },
  { field: "participants", label: "Компании-участники", hint: "Названия через «;»." },
  { field: "event_date", label: "Дата события", hint: "Формат ГГГГ-ММ-ДД, ГГГГ-ММ или ГГГГ." },
  { field: "oilfield_relevance", label: "Связь с нефтесервисом" },
];
const TEXT_ATTRIBUTES = new Set<AttributeField>(["event_countries", "participants", "event_date"]);

// Атрибуты отметки одной строкой: «Регион: Европа; Тема: …» (блок участника на карточке, подробности строки журнала).
export function attributesText(values: Record<string, string> | [string, string][]): string {
  const pairs = Array.isArray(values) ? values : Object.entries(values);
  return pairs.map(([field, value]) => `${ATTRIBUTE_FIELDS.find((one) => one.field === field)?.label ?? field}: ${value}`)
    .join("; ");
}
const UNDEFINED = "не определено";
// Пределы длины полей, те же у сервера (SignalFeedbackCreate): вставленная целиком статья раздула бы «Обратную связь».
export const LIMITS = { text: 5000, title: 1000, field: 1000 };

export type FeedbackDraft = {
  verdict: NonNullable<SignalFeedbackPayload["verdict"]> | "";
  reason: string;
  correctedTitle: string;
  correctedThesis: string;
  // Поле главной карточки «Дубля»: что вписано (номер или слова её заголовка); выбранная из подсказок: номер и
  // заголовок.
  duplicateText: string;
  duplicatePick: DuplicateChoice | null;
  comment: string;
  // «Атрибуты сигнала»: пустое значение «не менять».
  attributes: Partial<Record<AttributeField, string>>;
};

export type DuplicateChoice = { id: number; title: string };

export const EMPTY_FEEDBACK_DRAFT: FeedbackDraft = {
  verdict: "",
  reason: "",
  correctedTitle: "",
  correctedThesis: "",
  duplicateText: "",
  duplicatePick: null,
  comment: "",
  attributes: {},
};

// Атрибуты для отметки: только вписанные.
export function draftAttributes(draft: FeedbackDraft): Record<string, string> {
  return Object.fromEntries(Object.entries(draft.attributes ?? {})
    .map(([field, value]) => [field, String(value ?? "").trim()]).filter(([, value]) => value));
}

// Шкала заказчика (список эксперта заказчика от 13.09). Это оценка ЧЕЛОВЕКА и она намеренно
// отличается от «Решения платформы»: та: оценка модели. «Наблюдать» встречается в обеих,
// поэтому машинная подписана в карточке как «Решение платформы», а эта: как «Оценка сигнала».
// Короткое имя и пояснение в скобках; те же подписи у «Материалов» и бота (colleague_materials.VERDICTS, сверяет тест).
export const VERDICT_LABELS: Array<{ value: FeedbackDraft["verdict"]; label: string }> = [
  { value: "", label: "Не оценено" },
  { value: "strong_signal", label: "Сильный сигнал (вынести в дайджест или обсудить)" },
  { value: "approved", label: "Полезный сигнал (релевантно, сохранить в базе)" },
  { value: "watch_later", label: "Наблюдать (рано, нужен следующий этап)" },
  { value: "background_material", label: "Фоновый материал (ориентир или контекст)" },
  { value: "reject", label: "Низкая ценность / шум (по теме, но без новой ценности)" },
  { value: "wrong_domain", label: "Не релевантно (вне интересов Компании)" },
  // Встреча с заказчиком 21.09, решение 5: находка годная, но это бизнес-сигнал.
  { value: "wrong_block", label: "Не тот блок (бизнес-сигнал, а не технология)" },
  { value: "merge_duplicate", label: "Дубль (тот же сигнал или технологический кластер)" },
  // 03.10: находка годная, но балл выше, чем она стоит.
  { value: "overrated", label: "Оценка завышена (сигнал годный, балл слишком высокий)" },
];

// «Не тот блок» у бизнес-карточки, наоборот: технология, а не бизнес. Остальные пункты у всех карточек одни.
function verdictOptions(signal: Signal): typeof VERDICT_LABELS {
  return signal.signal_category === "business"
    ? VERDICT_LABELS.map((item) =>
      item.value === "wrong_block" ? { ...item, label: "Не тот блок (технологический сигнал, а не бизнес)" } : item)
    : VERDICT_LABELS;
}

// Оценка человека в списке блоков, коротко: подпись шкалы без пояснения («Сильный сигнал»).
export function verdictName(verdict: string | null): string {
  const found = VERDICT_LABELS.find((item) => item.value === verdict);
  return found ? found.label.split(" (")[0] : verdict || "";
}

// Номер главной карточки, вписанный рукой: «9002», «#9002», «№ 9002». Слова заголовка номером не считаются.
const NUMBER_ONLY = /^\s*[#№]?\s*(\d{1,18})\s*$/;

// Номер главной карточки «Дубля» из поля формы: число; null: поле пусто; "words": вписаны слова, а главная не выбрана.
export function duplicateMainId(draft: FeedbackDraft): number | null | "words" {
  const text = draft.duplicateText.trim();
  if (!text) return null;
  const typed = NUMBER_ONLY.exec(text);
  if (typed) return Number(typed[1]);
  return draft.duplicatePick ? draft.duplicatePick.id : "words";
}

// Подсказки главной: видимые карточки обеих витрин по словам заголовка (поиск списка сигналов: номер и слова), не
// раньше трёх знаков и не на каждую букву.
const HINT_MIN_CHARS = 3;
const HINT_DELAY_MS = 300;
const HINTS_PER_SHOWCASE = 6;
const SHOWCASE_NAMES = { technology: "технологический радар", business: "бизнес-лента" } as const;

type Hint = DuplicateChoice & { showcase: keyof typeof SHOWCASE_NAMES };

function DuplicateField({ signal, draft, onChange }: {
  signal: Signal;
  draft: FeedbackDraft;
  onChange: (patch: Partial<FeedbackDraft>) => void;
}) {
  const labelId = useId();
  const hintId = useId();
  const pickedId = useId();
  const hintsId = useId();
  const [hints, setHints] = useState<Hint[]>([]);
  const words = draft.duplicateText.trim();
  const searchable = !draft.duplicatePick && words.length >= HINT_MIN_CHARS && !NUMBER_ONLY.test(words);

  useEffect(() => {
    if (!searchable) {
      setHints([]);
      return undefined;
    }
    let stale = false;
    const timer = window.setTimeout(() => {
      // Все месяцы: главная дубля поступила раньше карточки и часто лежит в прошлом месяце, а витрина без месяца
      // показывает только текущий.
      const query = { q: words, month: "all", limit: HINTS_PER_SHOWCASE, evidenceLimit: 0 };
      Promise.all([listSignals(query), listSignals({ ...query, showcase: "business" })])
        .then(([technology, business]) => {
          if (stale) return;
          const seen = new Set<number>([signal.id]);
          const found: Hint[] = [];
          for (const [showcase, rows] of [["technology", technology], ["business", business]] as const) {
            for (const row of rows) {
              if (seen.has(row.id)) continue;
              seen.add(row.id);
              found.push({ id: row.id, title: row.title_ru || row.title, showcase });
            }
          }
          setHints(found);
        })
        // Подсказки не пришли: номер можно вписать и без них.
        .catch(() => !stale && setHints([]));
    }, HINT_DELAY_MS);
    return () => {
      stale = true;
      window.clearTimeout(timer);
    };
  }, [searchable, words, signal.id]);

  return (
    // Подписи и подсказки рядом с полем, а не внутри <label>: кнопки подсказок внутри подписи перехватывали бы фокус.
    <div className="field signalFeedbackDuplicate">
      <span id={labelId}>ID дубля</span>
      <input
        aria-labelledby={labelId}
        value={draft.duplicateText}
        aria-describedby={draft.duplicatePick ? `${hintId} ${pickedId}` : hintId}
        aria-controls={hints.length ? hintsId : undefined}
        onChange={(event) => onChange({ duplicateText: event.target.value, duplicatePick: null })}
      />
      <small className="metaText" id={hintId}>Номер главной карточки или слова её заголовка.</small>
      {draft.duplicatePick ? (
        <small className="metaText" id={pickedId}>
          {`Главная карточка: №${draft.duplicatePick.id} «${draft.duplicatePick.title}»`}
        </small>
      ) : null}
      {hints.length ? (
        <ul className="signalDuplicateHints" id={hintsId} aria-label="Подсказки главной карточки">
          {hints.map((hint) => (
            <li key={hint.id}>
              <button
                type="button"
                className="ghostButton compactButton"
                onClick={() => onChange({ duplicateText: String(hint.id), duplicatePick: { id: hint.id, title: hint.title } })}
              >
                {`№${hint.id} · ${hint.title} · ${SHOWCASE_NAMES[hint.showcase]}`}
              </button>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

// Значение атрибута карточки сейчас, как его показывает витрина.
function currentValue(signal: Signal, field: AttributeField, dictionaries?: SignalDictionaries | null): string {
  if (field === "event_countries") return (signal.event_countries ?? []).join("; ") || "нет";
  if (field === "participants") return (signal.participants_json ?? []).map((one) => one.name).join("; ") || "нет";
  if (field === "event_date") {
    const day = signal.event_date ?? "";
    if (!day) return "не названа";
    return signal.event_date_precision === "year" ? day.slice(0, 4)
      : signal.event_date_precision === "month" ? day.slice(0, 7) : day.slice(0, 10);
  }
  if (field === "oilfield_relevance") {
    const code = signal.oilfield_relevance;
    return dictionaries?.otbor_return?.oilfield_relevance.find((one) => one.code === code)?.label ?? code ?? UNDEFINED;
  }
  return (signal[field] as string | null | undefined) || UNDEFINED;
}

function choices(field: AttributeField, dictionaries?: SignalDictionaries | null): Array<{ value: string; label: string }> {
  if (field === "theme") return (dictionaries?.themes ?? []).map((value) => ({ value, label: value }));
  if (field === "oilfield_relevance") {
    return (dictionaries?.otbor_return?.oilfield_relevance ?? []).map((one) => ({ value: one.code, label: one.label }));
  }
  const listed = (dictionaries?.[field as "event_type" | "region" | "technology_class" | "technology_maturity"] ?? []);
  return [...listed, UNDEFINED].map((value) => ({ value, label: value }));
}

// Поле «Атрибуты сигнала» (ОС v2): свёрнуто; раскрытое по строке на атрибут, рядом текущее значение карточки.
function AttributesField({ signal, draft, dictionaries, onChange }: {
  signal: Signal;
  draft: FeedbackDraft;
  dictionaries?: SignalDictionaries | null;
  onChange: (patch: Partial<FeedbackDraft>) => void;
}) {
  const [open, setOpen] = useState(false);
  const rowsId = useId();
  const prefix = useId();
  const values = draft.attributes ?? {};
  const set = (field: AttributeField, value: string) => onChange({ attributes: { ...values, [field]: value } });
  return (
    <div className="signalFeedbackAttributes">
      <button type="button" className="ghostButton compactButton" aria-expanded={open} aria-controls={rowsId}
        onClick={() => setOpen(!open)}>
        Атрибуты сигнала
      </button>
      {open ? (
        <div id={rowsId} className="signalAttributeRows">
          <p className="metaText">Пустое значение: не менять. Значение администратора ложится на карточку сразу.</p>
          {ATTRIBUTE_FIELDS.map(({ field, label, hint }) => {
            const id = `${prefix}-${field}`;
            return (
              <div className="field signalAttributeRow" key={field}>
                <label htmlFor={id}>{label}</label>
                {TEXT_ATTRIBUTES.has(field) ? (
                  <input id={id} value={values[field] ?? ""} maxLength={LIMITS.field} aria-describedby={`${id}-hint ${id}-now`}
                    list={field === "event_date" ? undefined : `${id}-hints`}
                    onChange={(event) => set(field, event.target.value)} />
                ) : (
                  <select id={id} value={values[field] ?? ""} aria-describedby={`${id}-now`}
                    onChange={(event) => set(field, event.target.value)}>
                    <option value="">не менять</option>
                    {choices(field, dictionaries).map((one) => <option key={one.value} value={one.value}>{one.label}</option>)}
                  </select>
                )}
                {field === "event_countries" || field === "participants" ? (
                  <datalist id={`${id}-hints`}>
                    {(field === "event_countries" ? dictionaries?.country : dictionaries?.companies ?? [])?.map(
                      (name) => <option key={name} value={name} />)}
                  </datalist>
                ) : null}
                {hint ? <small className="metaText" id={`${id}-hint`}>{hint}</small> : null}
                <small className="metaText" id={`${id}-now`}>Сейчас: {currentValue(signal, field, dictionaries)}</small>
              </div>
            );
          })}
        </div>
      ) : null}
    </div>
  );
}

type Props = {
  signal: Signal;
  draft: FeedbackDraft;
  saving: boolean;
  dictionaries?: SignalDictionaries | null;
  onChange: (patch: Partial<FeedbackDraft>) => void;
  onCancel: () => void;
  onSubmit: () => void;
};

// Форма ОС (документ заказчика 19.09: «сделать поприятнее оформление»): на десктопе две колонки, пары полей одной
// высоты, подписи как в остальных формах, «Отмена» и «Сохранить» справа.
export function SignalFeedbackForm({ signal, draft, saving, dictionaries, onChange, onCancel, onSubmit }: Props) {
  // В Telegram «Сохранить» главная кнопка Telegram, «Отмена» его «Назад»: своих кнопок у формы нет.
  const native = useNativeButtons();
  return (
    <div className="signalFeedbackBox">
      <div className="signalFeedbackGrid">
        <label className="field">
          <span>Оценка сигнала</span>
          <select
            value={draft.verdict}
            onChange={(event) => onChange({ verdict: event.target.value as FeedbackDraft["verdict"] })}
          >
            {verdictOptions(signal).map((item) => (
              <option value={item.value} key={item.value || "empty"}>{item.label}</option>
            ))}
          </select>
        </label>
        <DuplicateField signal={signal} draft={draft} onChange={onChange} />
        <label className="field">
          <span>Обоснование оценки</span>
          <input
            value={draft.reason}
            maxLength={LIMITS.text}
            onChange={(event) => onChange({ reason: event.target.value })}
            placeholder="чем обоснована оценка"
          />
        </label>
        <label className="field">
          <span>Рекомендуемый заголовок</span>
          <input
            value={draft.correctedTitle}
            maxLength={LIMITS.title}
            onChange={(event) => onChange({ correctedTitle: event.target.value })}
            placeholder="если нужно переименовать карточку"
          />
        </label>
        <label className="field">
          <span>Рекомендуемая формулировка сути</span>
          <textarea
            value={draft.correctedThesis}
            maxLength={LIMITS.text}
            onChange={(event) => onChange({ correctedThesis: event.target.value })}
            placeholder="эталонная формулировка сути сигнала"
          />
        </label>
        <label className="field">
          <span>Рекомендации AI-агенту</span>
          <textarea
            value={draft.comment}
            maxLength={LIMITS.text}
            onChange={(event) => onChange({ comment: event.target.value })}
            placeholder="термины, поисковый угол, сильный источник..."
          />
        </label>
      </div>
      <AttributesField signal={signal} draft={draft} dictionaries={dictionaries} onChange={onChange} />
      <div className="signalFeedbackActions">
        <span className="metaText">Обратная связь: {signal.feedback_count || 0}</span>
        {native ? null : (
          <div className="signalFeedbackButtons">
            <button type="button" className="ghostButton" disabled={saving} onClick={onCancel}>
              Отмена
            </button>
            <button type="button" className="primaryButton" disabled={saving} onClick={onSubmit}>
              Сохранить
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
