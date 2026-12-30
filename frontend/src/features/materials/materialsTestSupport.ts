import { vi } from "vitest";
import type { Material, MaterialProgress, MaterialsList } from "../../api/cabinet";
import type { DocumentDetails, UploadedDocument } from "../../api/types";

// Записи раздела «Материалы» для проверок экрана. По умолчанию материал ждёт отметки в выпуск декабря.

export const VERDICTS = [
  { value: "strong_signal", label: "Сильный сигнал (вынести в дайджест или обсудить)" },
  { value: "reject", label: "Низкая ценность / шум (по теме, но без новой ценности)" },
];

export const WAITING: MaterialProgress = {
  station: "otbor", state: "waiting", label: "«Отбор» читает", cause: null, reason: null, taken_by: "otbor", merged: false, why: null, category: null, score: null, score_step: null, month: null, open_until: null,
};
export const READY: MaterialProgress = {
  ...WAITING, station: "issue", label: "Ждёт выпуска", why: "Внедрение у названного заказчика", category: "technology", score: 71.6, score_step: "полезный", month: "2026-12",
  open_until: "2027-01-10T20:59:59+00:00",
};

export function material(changes: Partial<Material> = {}): Material {
  return {
    id: 1, kind: "link", kind_label: "Ссылка", title: "подрядчик по ГРП на 2027 год", description: "Итог тендера объявлен на совещании.",
    url: "https://www.worldoil.com/news/frac", companies: ["Татнефть", "ТаграС"], verdict: "strong_signal", verdict_label: VERDICTS[0].label,
    verdict_comment: "Объём вырос на пятую часть", file_name: null, file_size: null, has_file: false, author: "Анна", author_username: null,
    signal_id: 15, status: "signal", status_label: "Стал сигналом №15", created_at: "2026-12-20T10:00:00+03:00", origin: "cabinet", mine: true,
    progress: READY, ...changes,
  };
}

export const FILE = material({ id: 2, kind: "file", title: "Обзор рынка", url: null, has_file: true, file_name: "обзор.pdf", file_size: 2_400_000, author: "Борис",
  origin: "bot", mine: false, signal_id: 16, created_at: "2026-12-10T10:00:00+03:00", companies: [], verdict: "reject", verdict_comment: null,
  progress: { ...WAITING, state: "stopped", label: "«Отбор» не взял", cause: "reject", why: "Общая статистика без нефтесервиса." } });

export const DOCUMENT: UploadedDocument = {
  id: 9, filename: "Отчёт_о_ГРП.pdf", kind: "pdf", size_bytes: 4096, status: "ready", error_message: null, anchor_unit: "страница", anchor_count: 107,
  empty_anchors: 0, text_chars: 29081, essence: "Отчёт об испытаниях ГРП", doc_type: "отчёт", publisher: "ДО", fact_count: 2, created_at: "2026-08-21T10:00:00+03:00",
};

export const DETAILS: DocumentDetails = {
  ok: true, document: DOCUMENT,
  card: { doc_type: "отчёт", publisher: "ДО", doc_date: "август 2026", date_source: "документ", language: "русский", essence: "Отчёт об испытаниях ГРП",
    summary_json: ["Испытаны три скважины"], claims_json: ["Расход реагентов снизился"] },
  facts: [
    { value: "1200", unit: "м", context: "глубина скважины", anchor: 14, verified: true },
    { value: "80", unit: "%", context: "снижение расхода", anchor: 15, verified: false },
  ],
};

export function answer(materials: Material[], total = materials.length): MaterialsList {
  return { ok: true, materials, total, verdicts: VERDICTS };
}

// Телефон: граница та же, что у раскладки экрана.
export function onPhone() {
  vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("max-width: 720px"), media: query, addEventListener: vi.fn(), removeEventListener: vi.fn() }));
}
