"""Раздел «Конференции»: поля записи мероприятия и их проверка.

Список ведёт администратор: отраслевое мероприятие или нет, решает он. Запись одна на год, записи одной серии связаны
именем серии. Чего нет на официальном сайте, то пусто, экран пишет «не определено»; точных дат нет, известен месяц или
ничего. Прошедшим мероприятие становится само на следующий день после окончания, по Москве."""

from __future__ import annotations

from datetime import date, datetime
import functools
import re
from typing import Any
from urllib.parse import urlsplit

from oiltech_digest.db.profile_store import InvalidProfile, clean_text
from oiltech_digest.feed_window import MSK
from oiltech_digest.processing.digest_materials import THEMES as ISSUE_THEMES
from oiltech_digest.signal_card_countries import Countries
from oiltech_digest.signal_card_pack import load_dictionaries

# Прошедшие показываем с этого дня.
SHOWN_SINCE = date(2026, 9, 1)
LAST_YEAR = 2040
LONGEST_DAYS = 31
WHOLE_INDUSTRY = "Вся отрасль"
THEMES = (WHOLE_INDUSTRY, *(theme.phrase[0].upper() + theme.phrase[1:] for theme in ISSUE_THEMES))
VARIANTS_MAX = 20
_MONTH = re.compile(r"20\d\d-(?:0[1-9]|1[0-2])")
_YEAR_AT_END = re.compile(r"[\s\-\u2013\u2014]*(20\d\d)$")


class InvalidEvent(ValueError):
    """Поле записи не принято; текст для человека."""


def moscow_day(moment: datetime) -> date:
    return moment.astimezone(MSK).date()


def today() -> date:
    return moscow_day(datetime.now(MSK))


@functools.lru_cache(maxsize=1)
def countries() -> tuple[str, ...]:
    """Страны справочника карточки сигнала: те же имена, что у фильтра лент."""
    return tuple(Countries(load_dictionaries()).names)


def is_past(event: dict[str, Any], day: date) -> bool:
    """Прошло: последний день позади; у мероприятия с одним месяцем позади весь месяц; без дат не проходит."""
    if event["ends_on"]:
        return event["ends_on"] < day
    return bool(event["month"]) and event["month"] < day.strftime("%Y-%m")


def name_key(name: str) -> str:
    """Одно ли это имя: без учёта регистра и пробелов."""
    return " ".join(name.split()).casefold()


def clean(values: dict[str, Any], *, day: date) -> dict[str, Any]:
    """Поля формы администратора в виде, в котором их хранит база; плохое поле: InvalidEvent с текстом для человека."""
    name = _text(values.get("name"), "Название", 200, shortest=3)
    plain = _YEAR_AT_END.sub("", name).strip() or name
    dates = _dates(values)
    return {
        "name": name,
        "short_name": _text(values.get("short"), "Короткое название", 40) or _text(plain, "Короткое название", 40),
        "series": _text(values.get("series"), "Серия", 80) or plain[:80],
        **dates,
        "city": _text(values.get("city"), "Город", 80) or None,
        "country": _choice(values.get("country"), "Страна", countries()),
        "venue": _text(values.get("venue"), "Площадка", 200) or None,
        "organizer": _text(values.get("organizer"), "Организатор", 200) or None,
        "theme": _choice(values.get("theme"), "Тема", THEMES) or WHOLE_INDUSTRY,
        "site_url": _site(values.get("site")),
        "register_url": _url(values.get("register"), "Страница регистрации"),
        "note": _text(values.get("note"), "Примечание", 500) or None,
        "checked_on": _checked_on(values.get("checked_on"), day),
        "variants": _variants(values.get("variants"), _year(name, dates)),
    }


def _text(value: Any, what: str, maximum: int, *, shortest: int = 0) -> str:
    try:
        text = clean_text(value, maximum=maximum, what=what)
    except InvalidProfile as exc:
        raise InvalidEvent(str(exc)) from None
    if len(text) < shortest:
        raise InvalidEvent(f"{what}: не короче {shortest} знаков")
    return text


def _choice(value: Any, what: str, allowed: tuple[str, ...]) -> str | None:
    text = _text(value, what, 200)
    if text and text not in allowed:
        raise InvalidEvent(f"{what}: выберите из списка")
    return text or None


def _day(value: Any, what: str) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        raise InvalidEvent(f"{what}: день в виде ГГГГ-ММ-ДД") from None


def _dates(values: dict[str, Any]) -> dict[str, Any]:
    starts_on, ends_on = _day(values.get("starts_on"), "Первый день"), _day(values.get("ends_on"), "Последний день")
    month = str(values.get("month") or "").strip()
    if bool(starts_on) != bool(ends_on):
        raise InvalidEvent("Укажите и первый и последний день, у однодневного они одинаковые")
    if starts_on and month:
        raise InvalidEvent("Укажите или даты, или месяц")
    if month and not _MONTH.fullmatch(month):
        raise InvalidEvent("Месяц: в виде ГГГГ-ММ")
    if starts_on and ends_on:
        if ends_on < starts_on:
            raise InvalidEvent("Последний день раньше первого")
        if (ends_on - starts_on).days >= LONGEST_DAYS:
            raise InvalidEvent(f"Мероприятие идёт не дольше {LONGEST_DAYS} дня, проверьте даты")
    last = ends_on.strftime("%Y-%m") if ends_on else month
    if last and not SHOWN_SINCE.strftime("%Y-%m") <= last <= f"{LAST_YEAR}-12":
        raise InvalidEvent(f"Раздел ведёт мероприятия с 1 сентября {SHOWN_SINCE.year} года до {LAST_YEAR} года")
    return {"starts_on": starts_on, "ends_on": ends_on, "month": month or None}


def _checked_on(value: Any, day: date) -> date | None:
    checked = _day(value, "Когда проверили сайт")
    if checked and checked > day:
        raise InvalidEvent("Когда проверили сайт: день не позже сегодняшнего")
    return checked


def _site(value: Any) -> str:
    site = _url(value, "Официальный сайт")
    if site is None:
        raise InvalidEvent("Вставьте ссылку на официальный сайт мероприятия")
    return site


def _url(value: Any, what: str) -> str | None:
    text = _text(value, what, 500)
    if not text:
        return None
    try:
        parts = urlsplit(text)
        host = parts.hostname or ""
    except ValueError:
        parts, host = None, ""
    if parts is None or parts.scheme not in ("http", "https") or "." not in host or " " in text:
        raise InvalidEvent(f"{what}: ссылка целиком, она начинается с https://")
    if parts.username or parts.password:
        raise InvalidEvent(f"{what}: ссылка без имени и пароля")
    return text


def _year(name: str, dates: dict[str, Any]) -> int | None:
    if dates["starts_on"]:
        return dates["starts_on"].year
    if dates["month"]:
        return int(dates["month"][:4])
    found = _YEAR_AT_END.search(name)
    return int(found[1]) if found else None


def _variants(value: Any, year: int | None) -> list[str]:
    what = "Как пишут в публикациях"
    names: list[str] = []
    for item in value or []:
        text = _text(item, what, 80)
        if not text or name_key(text) in map(name_key, names):
            continue
        if len(text) < 2:
            raise InvalidEvent(f"{what}: написание не короче 2 знаков")
        found = _YEAR_AT_END.search(text)
        if found and year and int(found[1]) != year:
            raise InvalidEvent(f"{what}: у «{text}» год не совпадает с годом мероприятия")
        names.append(text)
    if not names:
        raise InvalidEvent(f"{what}: назовите хотя бы одно написание")
    if len(names) > VARIANTS_MAX:
        raise InvalidEvent(f"{what}: не больше {VARIANTS_MAX} написаний")
    return names
