// Часовой пояс устройства: по нему бот молчит ночью (тихие часы). Кабинет сохраняет его в учётке сам, человек его
// не выбирает.

const ZONE = /^[A-Za-z][A-Za-z0-9_+-]*(\/[A-Za-z0-9_+-]+){0,2}$/;

// Имя пояса из базы поясов (например, Europe/Moscow); не распознан: null.
export function deviceTimezone(): string | null {
  try {
    const zone = new Intl.DateTimeFormat().resolvedOptions().timeZone;
    return zone && zone.length <= 64 && ZONE.test(zone) ? zone : null;
  } catch {
    return null;
  }
}

// Смещение пояса от UTC для «Профиля»: «UTC+7», «UTC+5:30»; не вышло: пусто.
export function zoneOffset(zone: string, now = new Date()): string {
  try {
    const name = new Intl.DateTimeFormat("en-US", { timeZone: zone, timeZoneName: "shortOffset" })
      .formatToParts(now).find((part) => part.type === "timeZoneName")?.value ?? "";
    if (!name.startsWith("GMT")) return "";
    return name === "GMT" ? "UTC+0" : name.replace("GMT", "UTC");
  } catch {
    return "";
  }
}
