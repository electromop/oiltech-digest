"""Стенд кабинета: поддельная библиотека мини-приложений Telegram для прохода кабинета в обычном браузере.

Только для локального стенда, не для выката. Пишет frontend/dist/vendor/telegram-web-app.js (папка сборки, вне git;
следующая сборка фронта положит туда настоящую копию из frontend/public): объект Telegram.WebApp и мост приложения
Telegram с данными запуска, подписанными ключом стенда, кнопки Telegram ведут журнал (window.__standTelegram).
Ключ стенда лежит вне репозитория (по умолчанию ~/.config/oiltech-digest/stand-telegram.pem), его открытую часть
скрипт печатает: её и номер бота стенда задают приложению стенда (TELEGRAM_INIT_DATA_PUBLIC_KEY, TELEGRAM_BOT_ID).

Вариант выбирается адресом страницы: ?stand_start=unrated|materials|mine|issues|events|s<номер>|link_<код>, ?stand_theme=dark,
?stand_user=2 (второй человек Telegram), ?stand_tg=0 (без Telegram, как сайт). Данные запуска подписаны в момент запуска
скрипта и действуют час (TELEGRAM_INIT_DATA_MAX_AGE): после часа скрипт запустить снова.

    python scripts/cabinet/stand_telegram.py --card 157 --link-code ABCDEFGH
"""

from __future__ import annotations

import argparse
import base64
import json
import time
from pathlib import Path
from urllib.parse import urlencode

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

REPO = Path(__file__).resolve().parents[2]
PEOPLE = {"1": (5550001, "Стенд", "stand_user"), "2": (5550002, "Второй", "stand_second")}


def _key(path: Path) -> Ed25519PrivateKey:
    if path.exists():
        return serialization.load_pem_private_key(path.read_bytes(), password=None)
    key = Ed25519PrivateKey.generate()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                       serialization.NoEncryption()))
    path.chmod(0o600)
    return key


def _init_data(key: Ed25519PrivateKey, bot_id: int, person: str, start: str) -> tuple[str, dict]:
    tg_id, name, username = PEOPLE[person]
    user = {"id": tg_id, "first_name": name, "username": username, "language_code": "ru"}
    fields = {"auth_date": str(int(time.time())), "query_id": "AAHstand",
              "user": json.dumps(user, ensure_ascii=False, separators=(",", ":"))}
    if start:
        fields["start_param"] = start
    check = f"{bot_id}:WebAppData\n" + "\n".join(f"{name}={value}" for name, value in sorted(fields.items()))
    fields["signature"] = base64.urlsafe_b64encode(key.sign(check.encode())).rstrip(b"=").decode()
    fields["hash"] = "0" * 64
    return urlencode(fields), user


def main() -> None:
    parser = argparse.ArgumentParser(description="Поддельная библиотека Telegram для стенда кабинета")
    parser.add_argument("--dist", type=Path, default=REPO / "frontend" / "dist", help="папка сборки фронта")
    parser.add_argument("--key", type=Path, default=Path.home() / ".config" / "oiltech-digest" / "stand-telegram.pem")
    parser.add_argument("--bot-id", type=int, default=7000001)
    parser.add_argument("--card", type=int, action="append", default=[], help="вариант запуска на карточку s<номер>")
    parser.add_argument("--link-code", action="append", default=[], help="вариант запуска со связкой link_<код>")
    args = parser.parse_args()
    key = _key(args.key)
    starts = ["", "unrated", "materials", "mine", "issues", "events", *(f"s{card}" for card in args.card),
              *(f"link_{code.replace('-', '').upper()}" for code in args.link_code)]
    variants = {}
    for person in PEOPLE:
        for start in starts:
            raw, user = _init_data(key, args.bot_id, person, start)
            # Время подписи строкой, как его отдаёт настоящая библиотека Telegram.
            auth_date = dict(pair.split("=", 1) for pair in raw.split("&"))["auth_date"]
            variants[f"{person}:{start}"] = {"raw": raw, "user": user, "start": start, "auth_date": auth_date}
    out = args.dist / "vendor"
    out.mkdir(parents=True, exist_ok=True)
    (out / "telegram-web-app.js").write_text(LIBRARY.replace("__VARIANTS__", json.dumps(variants, ensure_ascii=False)),
                                            encoding="utf-8")
    print(f"TELEGRAM_BOT_ID={args.bot_id}")
    print(f"TELEGRAM_INIT_DATA_PUBLIC_KEY={key.public_key().public_bytes_raw().hex()}")
    print(f"вариантов: {len(variants)}, файл: {out / 'telegram-web-app.js'}")


LIBRARY = """// СТЕНД: поддельная библиотека Telegram, не для выката.
(function () {
  var q = new URLSearchParams(location.search);
  if (q.get("stand_tg") === "0") return;
  var variants = __VARIANTS__;
  var v = variants[(q.get("stand_user") || "1") + ":" + (q.get("stand_start") || "")] || variants["1:"];
  var log = [];
  function button(name) {
    var s = { name: name, text: "", visible: false, active: true, progress: false, handlers: [] };
    s.click = function () { s.handlers.slice().forEach(function (h) { h(); }); };
    var api = {
      get isVisible() { return s.visible; },
      setParams: function (p) { if (p.text !== undefined) s.text = p.text; if (p.is_visible !== undefined) s.visible = p.is_visible;
        if (p.is_active !== undefined) s.active = p.is_active; return api; },
      onClick: function (h) { s.handlers.push(h); return api; },
      offClick: function (h) { s.handlers = s.handlers.filter(function (x) { return x !== h; }); return api; },
      show: function () { s.visible = true; return api; }, hide: function () { s.visible = false; return api; },
      showProgress: function () { s.progress = true; return api; }, hideProgress: function () { s.progress = false; return api; }
    };
    return { s: s, api: api };
  }
  var main = button("main"), second = button("secondary"), back = button("back"), settings = button("settings");
  var events = {};
  function cmp(a, b) { a = a.split(".").map(Number); b = b.split(".").map(Number);
    for (var i = 0; i < Math.max(a.length, b.length); i++) { if ((a[i] || 0) !== (b[i] || 0)) return (a[i] || 0) > (b[i] || 0); } return true; }
  var app = {
    initData: v.raw, initDataUnsafe: { user: v.user, auth_date: v.auth_date, start_param: v.start || undefined },
    version: "10.4", platform: "ios", colorScheme: q.get("stand_theme") === "dark" ? "dark" : "light",
    isVersionAtLeast: function (x) { return cmp(app.version, x); },
    ready: function () { log.push(["ready"]); }, expand: function () { log.push(["expand"]); },
    disableVerticalSwipes: function () { log.push(["disableVerticalSwipes"]); },
    setHeaderColor: function (c) { log.push(["header", c]); }, setBackgroundColor: function (c) { log.push(["background", c]); },
    setBottomBarColor: function (c) { log.push(["bottomBar", c]); },
    onEvent: function (e, h) { (events[e] = events[e] || []).push(h); },
    offEvent: function (e, h) { events[e] = (events[e] || []).filter(function (x) { return x !== h; }); },
    BackButton: back.api, SettingsButton: settings.api, MainButton: main.api, SecondaryButton: second.api,
    HapticFeedback: { impactOccurred: function (x) { log.push(["haptic", "impact", x]); },
      notificationOccurred: function (x) { log.push(["haptic", "notification", x]); },
      selectionChanged: function () { log.push(["haptic", "selection"]); } },
    showConfirm: function (m, cb) { log.push(["confirm", m]); cb(window.__standTelegram.confirmAnswer); },
    switchInlineQuery: function (query, types) { log.push(["inline", query, types]); },
    downloadFile: function (p, cb) { log.push(["download", p.url, p.file_name]); if (cb) cb(true); },
    openTelegramLink: function (u) { log.push(["openTelegramLink", u]); },
    openLink: function (u) { log.push(["openLink", u]); },
    close: function () { log.push(["close"]); }
  };
  window.Telegram = { WebApp: app };
  window.TelegramWebviewProxy = { postEvent: function (type, data) { log.push(["postEvent", type]); } };
  window.__standTelegram = { app: app, log: log, main: main.s, secondary: second.s, back: back.s, settings: settings.s,
    confirmAnswer: true,
    emit: function (e) { (events[e] || []).forEach(function (h) { h(); }); },
    state: function () { return { main: [main.s.text, main.s.visible, main.s.active], secondary: [second.s.text, second.s.visible],
      back: back.s.visible, settings: settings.s.visible }; } };
})();
"""


if __name__ == "__main__":
    main()
