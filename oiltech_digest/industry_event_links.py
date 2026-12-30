"""Называет ли публикация мероприятие: правило связи раздела «Конференции». Без базы и без моделей.

Имя: любое из написаний записи (Edition.names). Русские слова имени засчитаны в любом падеже (word_forms), «&» и «and»
одно и то же, точки внутри имени обязательны («Газ. Нефть. Технологии» из обычных слов). Сокращение до четырёх букв
ищется прописными и отдельным словом («ONS», «ВЭФ»), у прочих имён с прописной только первая буква. Имя с годом на конце
(«Нефтегаз-2027») обычное слово: без своего года оно мероприятие не называет.

Упоминание не в счёт:
- рядом другой год: вплотную к имени («ADIPEC 2019») или прошлый год в той же фразе («ADIPEC … 3 ноября 2025 года»);
- это подпись под фото («… на Gastech. Фото: …»);
- это строка в столбике заголовков других материалов внизу страницы. Заголовок самой публикации в счёт всегда.

Окно дат: имя без года связывает от BEFORE дней до начала до AFTER дней после конца, со своим годом до OWN_YEAR дней в обе
стороны. Правило проверено чтением публикаций: у ADIPEC ложных 0 из 40, у Российской энергетической недели 2 из 70."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date
import functools
import re

from oiltech_digest import word_forms

BEFORE, AFTER, OWN_YEAR = 21, 90, 180
TITLE, BODY = "title", "body"
# Сокращение до стольких букв ищется прописными: «ONS» и «OTC» строчными это части других слов и другие слова.
ABBREVIATION = 4
_QUOTES = "«»\"“”„‚‘’'"
_GAP = rf"[\s{_QUOTES}\-–—]{{1,4}}"
_AND = r"(?:&amp;|&|and|и)"
_YEAR_AT_END = re.compile(r"^(.*?)[\s\-–—]*(20\d\d)$")
_GLUED_YEAR = re.compile(r"[\s\-–—'’»\"”)(]{0,4}(20[0-3]\d)(?!\d)")
_NEAR_YEAR = re.compile(r"[^.!?\n]{0,60}?\b(20[0-3]\d)(?!\d)")
_CAPTION = re.compile(r"[^\n]{0,90}?(?:Photo|Фото|Credit|Image|Источник фото)\s*:", re.IGNORECASE)
_SENTENCE_END = re.compile(r"[.!?…:;»\")\]]\s*$")
_HEADLINE_LENGTH = 220


@dataclass(frozen=True)
class Edition:
    """Выпуск мероприятия с точными датами: как его пишут и когда он проходит."""

    names: tuple[str, ...]
    starts_on: date
    ends_on: date


@dataclass(frozen=True)
class Publication:
    title: str
    day: date
    title_ru: str | None = None
    body: str | None = None


def named(edition: Edition, publication: Publication) -> str | None:
    """Где публикация называет мероприятие: TITLE, BODY или None (не называет или вышла вне окна дат)."""
    titles = "\n".join(text for text in (publication.title, publication.title_ru) if text)
    for place, text in ((TITLE, titles), (BODY, publication.body or "")):
        if any(_in_window(edition, publication.day, own_year) for own_year in _mentions(edition, text, place)):
            return place
    return None


def window(edition: Edition) -> tuple[date, date]:
    """Дни, за которые публикация вообще может быть связана с выпуском."""
    return (date.fromordinal(edition.starts_on.toordinal() - OWN_YEAR),
            date.fromordinal(edition.ends_on.toordinal() + OWN_YEAR))


def search_pattern(names: Iterable[str]) -> str:
    """Выражение для отбора кандидатов в Postgres (~*): шире правила, решает named."""
    # Имена приведены к «е», а тексты в базе хранят «ё».
    return "|".join(rf"(?<!\w){_loose(base)}" for base, _year in map(_split_year, names) if base).replace("е", "[её]")


def _in_window(edition: Edition, day: date, own_year: bool) -> bool:
    before, after = (OWN_YEAR, OWN_YEAR) if own_year else (BEFORE, AFTER)
    return (edition.starts_on - day).days <= before and (day - edition.ends_on).days <= after


def _mentions(edition: Edition, text: str, place: str) -> Iterator[bool]:
    """Упоминания в счёт: True, если рядом год выпуска, False, если года нет."""
    text = _fold(text)
    year = edition.starts_on.year
    for name in edition.names:
        base, required = _split_year(name)
        if not base:
            continue
        for match in _strict(base).finditer(text):
            glued, near = _GLUED_YEAR.match(text, match.end()), _NEAR_YEAR.match(text, match.end())
            if (glued and int(glued[1]) != year) or (not glued and near and int(near[1]) < year):
                continue
            if required and not glued:
                continue
            if place == BODY and (_CAPTION.match(text, match.end()) or _in_headlines(text, match.start())):
                continue
            yield bool(glued)


def _in_headlines(text: str, position: int) -> bool:
    """Строка упоминания и обе соседние без знака в конце: это столбик ссылок на другие материалы, а не текст."""
    start = text.rfind("\n", 0, position) + 1
    end = text.find("\n", position)
    end = len(text) if end < 0 else end
    before = [line for line in text[:start].split("\n") if line.strip()][-1:]
    after = [line for line in text[end:].split("\n") if line.strip()][:1]
    return bool(before or after) and all(_is_headline(line) for line in (text[start:end], *before, *after))


def _is_headline(line: str) -> bool:
    line = line.strip()
    return bool(line) and len(line) <= _HEADLINE_LENGTH and not _SENTENCE_END.search(line)


def _fold(text: str) -> str:
    return text.replace("ё", "е").replace("Ё", "Е")


def _split_year(name: str) -> tuple[str, int | None]:
    """«Нефтегаз-2027»: имя без года и год, который обязателен рядом."""
    text = " ".join(_fold(name).split())
    found = _YEAR_AT_END.match(text)
    return (found[1].strip(), int(found[2])) if found else (text, None)


@functools.lru_cache(maxsize=512)
def _strict(base: str) -> re.Pattern[str]:
    if len(base) <= ABBREVIATION and base.isalpha() and base.isupper():
        # Строчными сокращение пишут в хэштегах, там засчитываем его только с годом: «#вэф-2026».
        return re.compile(rf"(?<!\w)(?:{base}(?!\w)|(?i:{base})(?=[\s\-–—]{{0,2}}20\d\d))")
    pattern = f"(?i:{_loose(base)})(?!\\w)"
    # Имя с прописной буквы: «Геомодель» конференция, а «геомодель месторождения» нет.
    capital = f"(?={re.escape(base[0])})" if base[0].isupper() else ""
    return re.compile(rf"(?<!\w){capital}{pattern}")


def _loose(base: str) -> str:
    """Имя без учёта регистра: слова в падежах, между ними знаки, как в имени."""
    parts = re.findall(r"\w+|[^\w]+", base)
    while parts and not re.match(r"\w", parts[-1]):
        parts.pop()
    while parts and not re.match(r"\w", parts[0]):
        parts.pop(0)
    return "".join(_word(part) if re.match(r"\w", part) else _between(part) for part in parts)


def _word(word: str) -> str:
    return _AND if word.lower() in ("and", "и") else word_forms.form_pattern(word.lower())


def _between(gap: str) -> str:
    if "&" in gap:
        return rf"\s*{_AND}\s*"
    marks = re.sub(rf"[\s{_QUOTES}\-–—]", "", gap)
    return rf"\s*{re.escape(marks)}\s*" if marks else _GAP
