import type { Signal, SignalEvidence } from "../../api/types";
import { PROFILES } from "../scoring/ScoringPage";
import { ratingClass, scoreClass } from "../shared/scoreScale";

// Подписи карточки сигнала: одни у строки, раскрытой карточки, экрана витрины и кабинета.

// Сутки радара и выпуска по Москве: даты карточки показываются по Москве.
export const RADAR_TIME_ZONE = "Europe/Moscow";

// Группа карточек без темы из 13 тематик: ранние карточки, «не классифицировано», пустая тема (как на сервере).
export const NO_THEME = "Без темы";

export const MATURITY_LABELS: Record<string, string> = {
  watch: "Наблюдать",
  shortlist: "Кандидат",
  proven: "Подтверждено",
  reject: "Отклонено",
};

// Статус правки участника под его отметкой: решает её администратор; срок без решения задаёт настройка контура.
export const EDIT_STATUS_TEXT: Record<string, string> = {
  pending: "Правка ждёт решения администратора",
  approved: "Правка принята администратором",
  dismissed: "Правка отклонена администратором",
  stale: "Правка устарела: администратор не решил в срок",
};

export function formatDay(value: string | null | undefined): string {
  const date = value ? new Date(value) : null;
  if (!date || Number.isNaN(date.getTime())) return "";
  return date.toLocaleDateString("ru-RU", { day: "2-digit", month: "2-digit", year: "numeric", timeZone: RADAR_TIME_ZONE });
}

// Дата поступления карточки: первая находка, по Москве.
export function formatArrival(signal: Signal): string {
  return formatDay(signal.first_seen_at || signal.created_at);
}

// Строка над заголовком публикации: «издатель · дата публикации»; даты нет: нет и пустого «·».
export function evidenceSource(item: SignalEvidence): string {
  return [item.publisher || "источник", formatDay(item.published_at)].filter(Boolean).join(" · ");
}

// Слово при числе: «1 ссылка», «2 ссылки», «5 ссылок».
export function pluralWord(count: number, one: string, few: string, many: string): string {
  const tens = count % 100;
  const units = count % 10;
  if (units === 1 && tens !== 11) return one;
  if (units >= 2 && units <= 4 && (tens < 12 || tens > 14)) return few;
  return many;
}

export const PUBLICATION_WORDS = ["публикация", "публикации", "публикаций"] as const;
export const SIGNAL_WORDS = ["сигнал", "сигнала", "сигналов"] as const;

// «Спорный сигнал: …»: коротко, без служебного зачина «шаги ответа не сошлись и после повтора».
export function disputedWhy(text: string): string {
  return text.replace(/^шаги ответа не сошлись(?: и после повтора)?:\s*/i, "") || text;
}

// Ступень балла словом словаря (сильный, полезный, наблюдать, слабый). Сервер отдаёт её и у прежнего балла; старый
// ответ без неё переводится по тем же порогам 80, 65, 40.
export function scoreStep(signal: Signal): string {
  if (signal.score_step) return signal.score_step;
  const score = Number(signal.score || 0);
  return score >= 80 ? "сильный" : score >= 65 ? "полезный" : score >= 40 ? "наблюдать" : "слабый";
}

// Цвет балла, по ступени: число и слово одного цвета.
export function scoreTone(signal: Signal): string {
  return signal.score_label ? ratingClass(signal.score_label) : scoreClass(Number(signal.score || 0));
}

// Профиль балла: имя, как на экране «Скоринг».
function profileLabel(signal: Signal): string | undefined {
  return PROFILES.find((item) => item.id === signal.score_profile)?.label;
}

// Разбивка балла по критериям профиля: имя и вес из снимка набора на момент оценки.
export function scoreBreakdown(
  signal: Signal,
): Array<{ id: number; name: string; weight: number; score: number; excluded: string | null }> {
  if (!profileLabel(signal)) return [];
  const byId = new Map((signal.criteria_snapshot || []).map((item) => [Number(item.id), item]));
  return (signal.score_items_json || []).map((item) => {
    const criterion = byId.get(Number(item.criterion_id));
    return {
      id: Number(item.criterion_id),
      name: criterion?.name || `Критерий ${item.criterion_id}`,
      weight: Number(criterion?.weight || 0),
      score: Math.round(Number(item.final_score || 0)),
      // «Свежесть» без даты события в тексте в итог не входит: балла у неё нет, и «0» здесь солгал бы.
      excluded: item.excluded ?? null,
    };
  });
}

export function scoreTitle(signal: Signal): string {
  const profile = profileLabel(signal);
  if (profile) return `Балл по профилю «${profile}»`;
  return signal.origin === "feed" ? "Балл статьи ленты" : "Балл судьи радара";
}

const MONTHS = [
  "январь", "февраль", "март", "апрель", "май", "июнь",
  "июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь",
];
const MONTHS_GENITIVE = [
  "января", "февраля", "марта", "апреля", "мая", "июня",
  "июля", "августа", "сентября", "октября", "ноября", "декабря",
];

function monthParts(month: string): [number, string] | null {
  const match = /^(\d{4})-(\d{2})$/.exec(month);
  const index = match ? Number(match[2]) - 1 : -1;
  return match && index >= 0 && index < 12 ? [index, match[1]] : null;
}

// «2026-11» → «Ноябрь 2026».
export function monthName(month: string): string {
  const parts = monthParts(month);
  if (!parts) return month;
  const name = MONTHS[parts[0]];
  return `${name.charAt(0).toUpperCase()}${name.slice(1)} ${parts[1]}`;
}

// «2026-11» → «ноября 2026».
export function monthGenitive(month: string): string {
  const parts = monthParts(month);
  return parts ? `${MONTHS_GENITIVE[parts[0]]} ${parts[1]}` : month;
}

// «2026-12-10» → «10 декабря».
export function dayOfMonth(day: string): string {
  const match = /^\d{4}-(\d{2})-(\d{2})$/.exec(day);
  return match ? `${Number(match[2])} ${MONTHS_GENITIVE[Number(match[1]) - 1]}` : day;
}

// Отметка «в дайджест» в закрытом для отметок месяце: строкой текста, а не выключенной кнопкой.
export function digestClosedText(signal: Signal): string {
  const month = signal.digest_month ?? "";
  return signal.selected_for_digest ? `В выпуске ${monthGenitive(month)}` : `${monthName(month)} в архиве: только просмотр`;
}
