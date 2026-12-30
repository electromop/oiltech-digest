"""Файлы раздела «Конференции»: календарь (.ics для Outlook, Google и Apple) и таблица (.xlsx) своих мероприятий и
календарь одного мероприятия. Имя файла в адресе: my.ics, my.xlsx или «<номер мероприятия>.ics»."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from io import BytesIO
import re
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from oiltech_digest.db import industry_event_store
from oiltech_digest.xlsx_text import append_text_row

MY_CALENDAR, MY_TABLE = "my.ics", "my.xlsx"
UNSET = "не определено"
_ONE = re.compile(r"(\d{1,18})\.ics")
_MONTHS = ("январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь")
_OF_MONTHS = ("января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября",
              "декабря")
_COLUMNS = (("Мероприятие", 44), ("Даты", 26), ("Город", 20), ("Страна", 18), ("Площадка", 34), ("Организатор", 30),
            ("Тема", 24), ("Сайт", 34), ("Регистрация", 40))
# Строка файла календаря не длиннее 75 байт, продолжение начинается с пробела (RFC 5545).
_LINE_BYTES = 75


class NoFile(Exception):
    """Такого файла нет: чужой адрес, удалённое мероприятие."""


class NothingToSave(Exception):
    """Файл собирать не из чего; текст для человека."""


@dataclass(frozen=True)
class File:
    content: bytes
    name: str
    media_type: str


def file_name(ref: str) -> str:
    """Имя файла для человека; адреса такого вида нет или мероприятия нет: NoFile."""
    if ref == MY_CALENDAR:
        return "Мои_конференции.ics"
    if ref == MY_TABLE:
        return "Мои_конференции.xlsx"
    return re.sub(r"\W+", "_", _one(ref)["short_name"]).strip("_") + ".ics"


def build(ref: str, user_id: int) -> File:
    """Файл для этой учётки. Нет такого: NoFile, собирать не из чего: NothingToSave."""
    name = file_name(ref)
    if ref == MY_TABLE:
        mine = _mine(user_id)
        if not mine:
            raise NothingToSave("В «Моих» пока нет мероприятий")
        return File(table(mine), name, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    dated = [event for event in (_mine(user_id) if ref == MY_CALENDAR else [_one(ref)]) if event["starts_on"]]
    if not dated:
        raise NothingToSave("В «Моих» нет мероприятий с датами" if ref == MY_CALENDAR
                            else "Точных дат у мероприятия пока нет, в календарь его не поставить")
    return File(calendar(dated), name, "text/calendar; charset=utf-8")


def _mine(user_id: int) -> list[dict[str, Any]]:
    return [event for event in industry_event_store.events(user_id) if event["planned"]]


def _one(ref: str) -> dict[str, Any]:
    found = _ONE.fullmatch(ref)
    event = industry_event_store.event(int(found[1])) if found else None
    if event is None:
        raise NoFile(ref)
    return event


def dates_text(event: dict[str, Any]) -> str:
    """«12-15 апреля 2027», «30 марта - 2 апреля 2027», «сентябрь 2027, числа не названы», «дата не объявлена»."""
    first, last = event["starts_on"], event["ends_on"]
    if first is None:
        if not event["month"]:
            return "дата не объявлена"
        year, month = event["month"].split("-")
        return f"{_MONTHS[int(month) - 1]} {year}, числа не названы"
    if first == last:
        return f"{first.day} {_of_month(first)} {first.year}"
    if first.year != last.year:
        return f"{first.day} {_of_month(first)} {first.year} - {last.day} {_of_month(last)} {last.year}"
    if first.month != last.month:
        return f"{first.day} {_of_month(first)} - {last.day} {_of_month(last)} {last.year}"
    return f"{first.day}-{last.day} {_of_month(last)} {last.year}"


def _of_month(day: date) -> str:
    return _OF_MONTHS[day.month - 1]


def table(events: Iterable[dict[str, Any]]) -> bytes:
    book = Workbook()
    sheet = book.active
    sheet.title = "Мои конференции"
    sheet.append([title for title, _ in _COLUMNS])
    for cell in sheet[1]:
        cell.font, cell.fill = Font(bold=True), PatternFill("solid", fgColor="E8EEF5")
    for event in events:
        append_text_row(sheet, [event["name"], dates_text(event), event["city"] or UNSET, event["country"] or UNSET,
                                event["venue"] or UNSET, event["organizer"] or UNSET, event["theme"], event["site_url"],
                                event["register_url"] or "на сайте организатора"])
    for row in sheet.iter_rows():
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    for index, (_, width) in enumerate(_COLUMNS, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.freeze_panes = "A2"
    out = BytesIO()
    book.save(out)
    return out.getvalue()


def calendar(events: Iterable[dict[str, Any]]) -> bytes:
    """Мероприятия с датами событиями на весь день. Последний день в календаре не включается, поэтому на день позже."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//OilTech Digest//Conferences//RU", "METHOD:PUBLISH"]
    for event in events:
        place = ", ".join(part for part in (event["city"], event["country"], event["venue"]) if part)
        about = [f"Организатор {event['organizer']}" if event["organizer"] else "",
                 f"Регистрация {event['register_url']}" if event["register_url"] else "", f"Сайт {event['site_url']}"]
        lines += ["BEGIN:VEVENT", f"UID:industry-event-{event['id']}@oiltech-digest", f"DTSTAMP:{stamp}",
                  f"DTSTART;VALUE=DATE:{event['starts_on']:%Y%m%d}",
                  f"DTEND;VALUE=DATE:{event['ends_on'] + timedelta(days=1):%Y%m%d}",
                  f"SUMMARY:{_escaped(event['name'])}", f"LOCATION:{_escaped(place)}",
                  f"DESCRIPTION:{_escaped(chr(10).join(line for line in about if line))}",
                  f"URL:{event['register_url'] or event['site_url']}", "END:VEVENT"]
    return "".join(f"{_folded(line)}\r\n" for line in (*lines, "END:VCALENDAR")).encode("utf-8")


def _escaped(text: str) -> str:
    return re.sub(r"\r\n?|\n", r"\\n", re.sub(r"([\\,;])", r"\\\1", text))


def _folded(line: str) -> str:
    parts, part, size = [], "", 0
    for char in line:
        width = len(char.encode("utf-8"))
        if size + width > _LINE_BYTES:
            parts.append(part)
            part, size = " ", 1
        part += char
        size += width
    return "\r\n".join((*parts, part))
