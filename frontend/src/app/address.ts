// Место внутри раздела из адреса страницы: месяц витрины или выпуска, проблема источников, номер материала. Адрес приносит
// кнопка уведомления или ссылка, раздел читает его при открытии. Чужое значение пропускается, и раздел открывается как обычно.

// Место берёт только тот раздел, который назван в адресе: месяц есть и у витрины, и у выпуска, а показать могут другой
// раздел, не меняя адреса (телефон повернули, раскладка сменилась).
function place(name: string, ...sections: string[]): string {
  const search = new URLSearchParams(window.location.search);
  return sections.includes(search.get("screen") ?? "") ? search.get(name) ?? "" : "";
}

export function monthFromAddress(section: "digest" | "signal-radar" | "business-feed"): string {
  const value = place("month", section);
  return /^\d{4}-(0[1-9]|1[0-2])$/.test(value) ? value : "";
}

export function problemFromAddress(known: string[]): string {
  const value = place("problem", "sources");
  return known.includes(value) ? value : "";
}

export function materialFromAddress(): number | null {
  const value = place("material", "colleague-materials", "my-materials");
  return /^\d{1,12}$/.test(value) ? Number(value) : null;
}

// Человек сам ушёл с места, куда привёл адрес: при возврате раздел открывается как обычно. Данные запуска Telegram после
// решётки остаются.
export function leaveAddress() {
  if (!new URLSearchParams(window.location.search).has("screen")) return;
  window.history.replaceState(null, "", `${window.location.pathname}${window.location.hash}`);
}
