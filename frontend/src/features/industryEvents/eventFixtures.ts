import type { EventList, EventSignal, IndustryEvent } from "../../api/industryEvents";

// Выдуманные мероприятия для тестов экрана: день раздела 30.12.2026.
export function event(id: number, fields: Partial<IndustryEvent> = {}): IndustryEvent {
  return {
    id, name: `Форум ${id} 2027`, short: `Форум ${id}`, series: `Форум ${id}`, starts_on: "2027-04-12", ends_on: "2027-04-15", month: null,
    city: "Москва", country: "Россия", point: [37.62, 55.75], venue: "Павильон 2", organizer: "Оргкомитет", theme: "Бурение",
    site: "https://expo.example/", register: "https://expo.example/ticket", note: null, checked_on: "2026-12-29",
    past: false, planned: false, linking: false, signals: 0, others: 0, ...fields,
  };
}

export const EVENTS: IndustryEvent[] = [
  event(1, { name: "ADIPEC 2026", short: "ADIPEC", series: "ADIPEC", starts_on: "2026-11-02", ends_on: "2026-11-05", city: "Абу-Даби",
    country: "ОАЭ", point: [54.4, 24.45], theme: "Вся отрасль", register: null, past: true, signals: 3, others: 47 }),
  event(2, { name: "Энергетическая неделя 2026", short: "Энергонеделя", series: "Энергонеделя", starts_on: "2026-10-14",
    ends_on: "2026-10-16", theme: "Вся отрасль", past: true, signals: 12, others: 5 }),
  event(3, { name: "Буровая неделя 2027", short: "Буровая неделя", series: "Буровая неделя" }),
  event(4, { name: "Южный форум 2027", short: "Южный форум", series: "Южный форум", starts_on: "2027-03-30", ends_on: "2027-04-02",
    city: "Геленджик", point: [38.07, 44.58], theme: "Геологоразведка", register: null, organizer: null, venue: null }),
  event(5, { name: "ADIPEC 2027", short: "ADIPEC", series: "ADIPEC", starts_on: "2027-11-01", ends_on: "2027-11-04", city: "Абу-Даби",
    country: "ОАЭ", point: [54.4, 24.45], theme: "Вся отрасль" }),
  event(6, { name: "Энергетическая неделя 2027", short: "Энергонеделя", series: "Энергонеделя", starts_on: null, ends_on: null,
    theme: "Вся отрасль" }),
  event(7, { name: "Осенний форум 2027", short: "Осенний форум", series: "Осенний форум", starts_on: null, ends_on: null, month: "2027-09",
    city: "Тюмень", point: [65.53, 57.15], theme: "Добыча" }),
];

export function list(fields: Partial<EventList> = {}): EventList {
  return { today: "2026-12-30", can_edit: false, events: EVENTS, themes: ["Вся отрасль", "Геологоразведка", "Бурение", "Добыча"],
    countries: [], ...fields };
}

export const SIGNALS: EventSignal[] = [
  { id: 20540, title: "Буровая установка показана в Абу-Даби", summary: "Компания показала установку.", step: "strong", score: 82,
    showcase: "business", source: "Отраслевой вестник", date: "2026-11-02" },
  { id: 20541, title: "Соглашение о сервисе подписано", summary: "", step: "strong", score: 75, showcase: "technology", source: null,
    date: "2026-11-03" },
  { id: 20542, title: "Рынок обсудил цены", summary: "Цены обсудили на круглом столе.", step: "weak", score: 20, showcase: "business",
    source: "Рыночный обзор", date: "2026-11-04" },
];
