"""Называет ли публикация мероприятие: правило связи раздела «Конференции». Без базы и без моделей.

Имя: любое из написаний записи (Edition.names). Русские слова имени засчитаны в любом падеже (word_forms), «&» и «and»
одно и то же, точки внутри имени обязательны («Газ. Нефть. Технологии» из обычных слов). Сокращение до четырёх букв
ищется прописными и отдельным словом («ONS», «ВЭФ»), у прочих имён с прописной только первая буква. Имя с годом на конце
(«Нефтегаз-2027») обычное слово: без своего года оно мероприятие не называет.

Упоминание не в счёт:
- это выпуск другого года: год вплотную к имени с любой стороны («ADIPEC 2019», «#ADIPEC2025», «the 2025 SPE ATCE», «форум
  (ВЭФ-2022)», «Gastech Milan in 2025») или прошлый год датой в той же фразе («ADIPEC … 3 ноября 2025 года», «в октябре
  2025 года на РЭН»). Просто год во фразе выпуска не называет: «на CERAWeek сказали, что в 2026 году добыча выросла»;
- это номер доклада («OTC 36051») или подпись под фото («… на Gastech. Фото: …»);
- это строка в столбике заголовков других материалов внизу страницы сайта. Заголовок самой публикации в счёт всегда.

Окно дат: имя без года связывает от BEFORE дней до начала до AFTER дней после конца, со своим годом до OWN_YEAR дней в обе
стороны. Правило проверено чтением публикаций: у ADIPEC ложных 0 из 40, у Российской энергетической недели 2 из 70."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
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
# Год выпуска, а не число: «более 2000 делегатов» годом не считается.
_YEAR = r"(?P<year>20[1-3]\d)(?!\d)"
_MONTH = (r"\b(?:(?:январ|феврал|март|апрел|июн|июл|август|сентябр|октябр|ноябр|декабр)\w{0,3}|ма[йея]"
          r"|jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?"
          r"|nov(?:ember)?|dec(?:ember)?)\b")
_YEAR_AFTER = (re.compile(rf"[\s\-–—'’»\"”)(]{{0,4}}{_YEAR}"),
               re.compile(rf"\s*\([^()\n]{{0,20}}?{_YEAR}\)"),
               re.compile(rf"(?:\s+[^\s.,;:!?()]+)?\s+(?:в|in)\s+{_YEAR}", re.IGNORECASE))
_YEAR_BEFORE = re.compile(rf"(?<!\d){_YEAR}[\s\-–—«\"“„]{{1,3}}$")
_DATE_AFTER = re.compile(rf"[^.!?\n]{{0,60}}?{_MONTH}\.?,?\s+{_YEAR}", re.IGNORECASE)
_DATE_BEFORE = re.compile(rf"(?:{_MONTH}|\bв|\bin)\s+{_YEAR}(?:\s*(?:г\.|год[ау]))?\s+(?:на|в рамках|в ходе|at|during)\s+(?:the\s+)?[«\"“„]?$",
                          re.IGNORECASE)
# Столько знаков перед именем хватает на «в сентябре 2025 года в рамках «».
_BEFORE_NAME = 45
# «OTC 36051», «IPTC-24567-MS»: номер доклада, а не конференция.
_PAPER = re.compile(r"[\s\-–—]{0,2}\d{5}")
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
    # Страница сайта: внизу у неё бывает столбик ссылок. У поста и находки поиска его нет, а точек в конце строк не ставят.
    page: bool = True


def named(edition: Edition, publication: Publication) -> str | None:
    """Где публикация называет мероприятие: TITLE, BODY или None (не называет или вышла вне окна дат)."""
    titles = "\n".join(text for text in (publication.title, publication.title_ru) if text)
    for place, text in ((TITLE, titles), (BODY, publication.body or "")):
        in_links = _in_headlines if place == BODY and publication.page else None
        if any(_in_window(edition, publication.day, own_year) for own_year in _mentions(edition, text, place, in_links)):
            return place
    return None


def window(edition: Edition) -> tuple[date, date]:
    """Дни, за которые публикация вообще может быть связана с выпуском."""
    return (date.fromordinal(edition.starts_on.toordinal() - OWN_YEAR),
            date.fromordinal(edition.ends_on.toordinal() + OWN_YEAR))


def search_pattern(names: Iterable[str]) -> str:
    """Выражение для отбора кандидатов в Postgres (~*): шире правила, решает named."""
    # Имена приведены к «е», а тексты в базе хранят «ё».
    return "|".join(rf"(?<!\w){_loose(_split_year(name)[0])}" for name in names if searchable(name)).replace("е", "[её]")


def searchable(name: str) -> bool:
    """Можно ли искать по этому написанию: в нём хотя бы две буквы помимо года. «...» подошло бы к любой публикации."""
    return len(re.findall(r"[^\W\d_]", _split_year(name)[0])) > 1


def _in_window(edition: Edition, day: date, own_year: bool) -> bool:
    before, after = (OWN_YEAR, OWN_YEAR) if own_year else (BEFORE, AFTER)
    return (edition.starts_on - day).days <= before and (day - edition.ends_on).days <= after


def _mentions(edition: Edition, text: str, place: str, in_links: Callable[[str, int], bool] | None) -> Iterator[bool]:
    """Упоминания в счёт: True, если рядом год выпуска, False, если года нет."""
    text = _fold(text)
    year = edition.starts_on.year
    for name in edition.names:
        if not searchable(name):
            continue
        base, required = _split_year(name)
        for match in _strict(base).finditer(text):
            own, dated = _years(text, match.start(), match.end())
            if (own is not None and own != year) or (own is None and dated is not None and dated < year):
                continue
            if required and own is None:
                continue
            if _PAPER.match(text, match.end()) or (place == BODY and _CAPTION.match(text, match.end())):
                continue
            if in_links and in_links(text, match.start()):
                continue
            yield own is not None


def _years(text: str, start: int, end: int) -> tuple[int | None, int | None]:
    """Год вплотную к имени и год даты в той же фразе; нет такого: None."""
    head = text[max(0, start - _BEFORE_NAME):start]
    own = next(filter(None, (pattern.match(text, end) for pattern in _YEAR_AFTER)), None) or _YEAR_BEFORE.search(head)
    dated = _DATE_BEFORE.search(head) or _DATE_AFTER.match(text, end)
    return (int(own["year"]) if own else None), (int(dated["year"]) if dated else None)


def _in_headlines(text: str, position: int) -> bool:
    """Строка упоминания и обе соседние без знака в конце: это столбик ссылок на другие материалы, а не текст."""
    start = text.rfind("\n", 0, position) + 1
    end = text.find("\n", position)
    end = len(text) if end < 0 else end
    if not _is_headline(text[start:end]):
        return False
    near = [line for line in (_line_before(text, start), _line_after(text, end)) if line]
    return bool(near) and all(map(_is_headline, near))


def _line_before(text: str, start: int) -> str:
    """Ближайшая непустая строка выше; весь текст ради неё не делится, на длинной странице это часы."""
    while start > 0:
        above = text.rfind("\n", 0, start - 1) + 1
        line = text[above:start - 1].strip()
        if line:
            return line
        start = above
    return ""


def _line_after(text: str, end: int) -> str:
    while end < len(text):
        below = text.find("\n", end + 1)
        below = len(text) if below < 0 else below
        line = text[end + 1:below].strip()
        if line:
            return line
        end = below
    return ""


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
        # Через дефис пишут чужие имена: «TP-OTC».
        return re.compile(rf"(?<![\w\-])(?:{base}(?!\w)|(?i:{base})(?=[\s\-–—]{{0,2}}20\d\d))")
    # Год пишут и слитно: «ADIPEC2026».
    pattern = rf"(?i:{_loose(base)})(?:(?!\w)|(?=20[1-3]\d(?!\d)))"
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
