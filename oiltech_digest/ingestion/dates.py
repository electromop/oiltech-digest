"""Дата публикации из карточки листинга, адреса статьи или разметки страницы.

Зачем отдельный модуль: прежний разбор знал одну форму: `2026-09-17`. Обход 30
молчащих источников 18.09 показал, как даты пишут на самом деле: «17.09.2026»
(ТПУ, Сургутнефтегаз), «17 сентября 2026» (Белоруснефть), «24/08/2026» (Kuwait Oil),
«Sep 18, 2026» (S&P), «10 Sept 2026» (Shell), «17 September 2026» (Wood Mackenzie),
дата в адресе `news-14092026` (ТеДо) и `-2026.09.17-` (Белоруснефть). Без даты
источник теряет всё сразу: фильтр по возрасту не работает, и старьё (у ЦДУ ТЭК:
журнал за декабрь 2024) ложится в ленту как новое, а свежее не отличить от
закреплённого.

Разбор только по ЯВНЫМ формам. `dateparser.parse(fuzzy=True)` сюда не годится:
проверено ещё для JPT: он выдумывает дату там, где её нет («Section 5 of 12» →
2026-05-12). Поэтому каждое правило ниже: конкретная форма с годом.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
import logging
import re
from urllib.parse import urljoin, urlsplit

from dateutil import parser as dateparser

from oiltech_digest.ingestion import normalize

logger = logging.getLogger(__name__)

_RU_MONTHS = {
    "янв": 1, "фев": 2, "мар": 3, "апр": 4, "мая": 5, "май": 5, "июн": 6, "июл": 7,
    "авг": 8, "сен": 9, "окт": 10, "ноя": 11, "дек": 12,
}
_EN_MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8,
    "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}

# Числовая дата `дд.мм.гггг` / `дд/мм/гггг`. Её можно прочитать двояко: «10/06/2026»: 10 июня днём
# первым (так её читает date_from_text) и 6 октября месяцем первым (так пишет Pipeline & Gas Journal).
_DMY_RE = re.compile(r"\b(\d{1,2})[./](\d{1,2})[./](20\d{2})\b")
# Дата со слешем на одних сайтах днём первым («24/08/2026» у Kuwait Oil), на других месяцем первым («11/24/2026» у
# Petroleum Economist): там «11/05/2026» это 5 ноября, а разбор днём первым давал 11 мая, «10/13/2026» терял вовсе.
# Порядок страницы видно по её однозначным датам: число больше 12 стоит на месте дня (slash_month_first).
_SLASH_DATE_RE = re.compile(r"\b(\d{1,2})/(\d{1,2})/(20\d{2})\b")
# Порядок важен: сначала формы с названием месяца, потом цифровые. Иначе в строке
# «17 сентября 2026, 12.30» цифровое правило раньше увидело бы «12.30»: не дату,
# а время, но уже сбило бы разбор.
_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(\d{1,2})\s+([а-яё]{3,9})\.?\s+(20\d{2})\b", re.I), "d_mon_y_ru"),
    (re.compile(r"\b(\d{1,2})\s+([a-z]{3,9})\.?,?\s+(20\d{2})\b", re.I), "d_mon_y_en"),
    (re.compile(r"\b([a-z]{3,9})\.?\s+(\d{1,2}),?\s+(20\d{2})\b", re.I), "mon_d_y_en"),
    (re.compile(r"\b(20\d{2})-(\d{1,2})-(\d{1,2})\b"), "ymd"),
    (re.compile(r"\b(20\d{2})[./](\d{1,2})[./](\d{1,2})\b"), "ymd"),
    (_DMY_RE, "dmy"),
]
# Дата в адресе статьи. Отдельно, потому что в тексте такие формы дают ложные
# срабатывания (номера документов, артикулы), а в пути статьи: нет.
_URL_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"/(20\d{2})/(\d{1,2})/(\d{1,2})(?:/|$)"), "ymd"),
    (re.compile(r"(?<!\d)(20\d{2})\.(\d{2})\.(\d{2})(?!\d)"), "ymd"),
    (re.compile(r"(?<![\d])(\d{2})(\d{2})(20\d{2})(?![\d])"), "dmy"),
    # Слитно год-месяц-день: CNOOC `t20260914_122684.html`.
    (re.compile(r"(?<!\d)(20\d{2})(\d{2})(\d{2})(?!\d)"), "ymd"),
]
# Год и месяц без дня, целыми сегментами пути: `/2026/10/`, `/2026/october/` (Pipeline & Gas
# Journal, `/news/2026/october/<slug>`). Сегментом, а не началом слова: `/2026/marketing/` не март.
_URL_MONTH_RE = re.compile(r"/(20\d{2})/(\d{1,2}|[a-z]{3,9})(?=/|$)", re.I)
_URL_MONTH_NAMES = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6, "july": 7,
    "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "sept": 9,
    "oct": 10, "nov": 11, "dec": 12,
}
# Сутки запаса в обе стороны при сверке метки времени с адресом: адрес пишут по местному дню, а
# метатег часто в UTC, выпуск в 01:00 МСК 18.09 это 22:00 UTC 17.09.
_URL_DATE_SLACK = timedelta(days=1)


def _month(token: str, table: dict[str, int]) -> int | None:
    token = token.lower()
    for prefix, number in table.items():
        if token.startswith(prefix):
            return number
    return None


def _build(kind: str, match: re.Match[str], month_first: bool = False) -> datetime | None:
    try:
        if kind == "d_mon_y_ru":
            day, month, year = int(match[1]), _month(match[2], _RU_MONTHS), int(match[3])
        elif kind == "d_mon_y_en":
            day, month, year = int(match[1]), _month(match[2], _EN_MONTHS), int(match[3])
        elif kind == "mon_d_y_en":
            month, day, year = _month(match[1], _EN_MONTHS), int(match[2]), int(match[3])
        elif kind == "ymd":
            year, month, day = int(match[1]), int(match[2]), int(match[3])
        elif month_first and "/" in match[0]:  # страница пишет даты со слешем месяцем первым (slash_month_first)
            month, day, year = int(match[1]), int(match[2]), int(match[3])
        else:  # dmy: день первым: так пишут через точку и большинство сайтов со слешем, а «24/08» однозначно
            day, month, year = int(match[1]), int(match[2]), int(match[3])
        if not month:
            return None
        return datetime(year, month, day, tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return None


def _first(text: str, patterns: list[tuple[re.Pattern[str], str]], month_first: bool = False) -> datetime | None:
    for pattern, kind in patterns:
        for match in pattern.finditer(text):
            parsed = _build(kind, match, month_first)
            # Дата из будущего: это анонс события, а не публикация.
            if parsed is not None and parsed.year >= 2000 and not normalize.is_future_date(parsed):
                return parsed
    return None


def date_from_text(text: str | None, *, month_first: bool = False) -> datetime | None:
    """Первая явная дата в тексте карточки или элемента разметки. `month_first`: дату со слешем читать месяцем первым;
    порядок говорит вся страница (page_month_first), а не одна карточка."""
    if not text:
        return None
    return _first(" ".join(str(text).split()), _PATTERNS, month_first)


def slash_month_first(text: str | None) -> bool:
    """Даты со слешем в тексте пишутся месяцем первым: есть однозначная с днём на втором месте («11/24/2026») и нет ни
    одной с днём на первом. Однозначных нет или они спорят: False, день первым, как прежде."""
    day_first = month_first = False
    for match in _SLASH_DATE_RE.finditer(text or ""):
        first, second = int(match[1]), int(match[2])
        day_first = day_first or (12 < first <= 31 and 1 <= second <= 12)
        month_first = month_first or (12 < second <= 31 and 1 <= first <= 12)
    return month_first and not day_first


def page_month_first(doc) -> bool:
    """slash_month_first по видимому тексту страницы, без скриптов и стилей."""
    try:
        parts = doc.xpath("//text()[not(ancestor::script or ancestor::style or ancestor::noscript"
                          " or ancestor::template)]")
    except Exception:  # noqa: BLE001: битая разметка не должна ронять разбор
        return False
    return slash_month_first(" ".join(str(part) for part in parts))


def date_from_url(url: str | None) -> datetime | None:
    """Дата, зашитая в путь статьи: /2026/09/17/, -2026.09.17-, news-14092026."""
    if not url:
        return None
    return _first(url, _URL_PATTERNS)


@dataclass(frozen=True)
class UrlDate:
    """Дата в адресе статьи с той точностью, что в нём есть: день или только год и месяц."""

    year: int
    month: int
    day: int | None = None

    def agrees(self, value: datetime | None, *, timestamp: bool | None = None) -> bool:
        """Сходится ли дата с адресом: тот же день или тот же месяц.

        Сутки запаса: только у метки времени. У даты без времени сдвига пояса нет, а запас
        пропустил бы и второе прочтение числовой даты: «01/02/2026» по адресу `/2026/january/`:
        это 2 января, а не 1 февраля. Без `timestamp` датой без времени считается полночь UTC: так
        отдаёт её разбор формы без времени (у настоящей метки ровно в полночь UTC запаса не будет)."""
        if value is None:
            return False
        if timestamp is None:
            timestamp = value.utcoffset() != timedelta() or value.time() != time()
        if self.day is None:
            first = date(self.year, self.month, 1)
            last = date(self.year, self.month, calendar.monthrange(self.year, self.month)[1])
        else:
            first = last = date(self.year, self.month, self.day)
        slack = _URL_DATE_SLACK if timestamp else timedelta()
        return first - slack <= value.date() <= last + slack


def url_date(url: str | None) -> UrlDate | None:
    """Дата в адресе статьи (#139): полная, как у date_from_url, или год и месяц.

    Дата из будущего, не дата, как и у date_from_url: скорее номер, чем день публикации."""
    full = date_from_url(url)
    if full is not None:
        return UrlDate(full.year, full.month, full.day)
    for match in _URL_MONTH_RE.finditer(urlsplit(url or "").path):
        year, token = int(match[1]), match[2].lower()
        month = int(token) if token.isdigit() else _URL_MONTH_NAMES.get(token)
        if month and 1 <= month <= 12 and not normalize.is_future_date(
                datetime(year, month, 1, tzinfo=timezone.utc)):
            return UrlDate(year, month)
    return None


def possible_dates(value: str | None) -> list[datetime]:
    """Все прочтения даты в строке: прежние (`parse_datetime`, затем явные формы) и второй
    порядок числовой даты. Какое из них верное, решает дата в адресе статьи."""
    if not value:
        return []
    found = [parse_datetime(value), date_from_text(value)]
    for match in _DMY_RE.finditer(" ".join(str(value).split())):
        for day, month in ((match[1], match[2]), (match[2], match[1])):
            try:
                found.append(datetime(int(match[3]), int(month), int(day), tzinfo=timezone.utc))
            except ValueError:
                continue
    unique: list[datetime] = []
    for item in found:
        if item is not None and item not in unique and not normalize.is_future_date(item):
            unique.append(item)
    return unique


# Числовая дата карточки ленты с годом из двух цифр: «26-09-09» у Anton Oilfield Services это 9 сентября 2026 года, а
# разбор читал её 26.09.2009, и свежая новость оказывалась самой старой; «01.12.26» читалась 12 января. Какое число
# год, страница не говорит, зато лента идёт от новых к старым: верно то прочтение, при котором даты по порядку не растут.
# Ограничение: карточка не на своём месте (закреплённая, правленая задним числом) или дата из будущего (анонс) могут
# оставить ленту без прочтения, тогда даты как прочёл разбор, и в журнал идёт предупреждение.
_SHORT_YEAR_RE = re.compile(r"^\s*(\d{1,2})([-./])(\d{1,2})\2(\d{2})\s*$")
# Где в трёх числах даты год, месяц и день.
_YEAR_FIRST, _DAY_FIRST, _MONTH_FIRST = (0, 1, 2), (2, 1, 0), (2, 0, 1)


def listing_order_dates(texts: list[str]) -> list[datetime | None] | None:
    """Даты карточек ленты с годом из двух цифр в том прочтении, при котором по порядку `texts` они не растут и ни одна
    не в будущем; у строки другого вида None. Такое прочтение одно: список; ни одного или больше одного: None, даты
    остаются как их прочёл разбор."""
    matches = [_SHORT_YEAR_RE.match(text or "") for text in texts]
    if not any(matches):
        return None
    fitting = []
    for order in (_YEAR_FIRST, _DAY_FIRST, _MONTH_FIRST):
        values = [_short_year_date(match, order) if match else None for match in matches]
        dated = [value for value, match in zip(values, matches) if match]
        if all(dated) and all(earlier >= later for earlier, later in zip(dated, dated[1:])):
            fitting.append(values)
    if len(fitting) == 1:
        return fitting[0]
    if len(fitting) == 0 and sum(1 for match in matches if match) > 1:
        logger.warning("даты ленты с годом из двух цифр не идут от новых к старым ни в одном прочтении: %s",
                       [text for text, match in zip(texts, matches) if match][:5])
    return None


def _short_year_date(match: re.Match[str], order: tuple[int, int, int]) -> datetime | None:
    numbers = (int(match[1]), int(match[3]), int(match[4]))
    year, month, day = (numbers[index] for index in order)
    try:
        value = datetime(2000 + year, month, day, tzinfo=timezone.utc)
    except ValueError:
        return None
    return None if normalize.is_future_date(value) else value


# Подпись ссылки сверх самой даты, с которой ссылка вокруг <time> уже карточка другой страницы, а не ссылка из одной
# даты (на архив дня).
_CARD_CAPTION_CHARS = 20
# Карточка соседней новости бывает и без ссылки вокруг даты: `<article>` или `<li>`, где рядом с `<time>` стоит
# ссылка-заголовок на другую страницу. Своя статья такой карточкой не бывает: в ней `<h1>` или текст длиннее этого.
_CARD_TEXT_CHARS = 400
_HEADINGS = "self::h2 or self::h3 or self::h4 or self::h5 or self::h6"
_HEADLINE_LINKS = f".//a[@href][.//*[{_HEADINGS}]] | .//*[{_HEADINGS}]//a[@href]"


def own_times(doc, url: str | None = None) -> list:
    """Элементы `<time>` страницы статьи, которые относятся к ней самой, в порядке документа.

    С адресом статьи пропускается `<time>` в ссылке на другую страницу вместе с её подписью: это карточка соседней
    новости. У Росатома в блоке свежих новостей рядом со статьёй первым стоит `<time>` самой свежей, и при каждом
    разборе пять разных статей получали одну дату 27.11.2026. Ссылка на эту же статью (у WordPress дата ведёт на саму
    запись) и ссылка из одной даты не карточка. Так же пропускается `<time>` рядом со ссылкой-заголовком на другую
    страницу в короткой карточке `<article>` или `<li>` без `<h1>`: у Petroleum Economist своей даты на странице нет,
    а сбоку блок свежих новостей, и статья получала дату самой свежей соседней, каждый день новую. Без адреса, как
    раньше: все `<time>`."""
    try:
        stamps = doc.xpath("//time")
    except Exception:  # noqa: BLE001: битая разметка не должна ронять разбор
        return []
    if url is None:
        return stamps
    own = normalize.url_key(url)
    return [stamp for stamp in stamps if not _in_card_of_other_page(stamp, url, own)]


def _in_card_of_other_page(stamp, url: str, own: str) -> bool:
    for link in stamp.iterancestors("a"):
        caption = len(normalize.clean_html(link.text_content())) - len(normalize.clean_html(stamp.text_content()))
        if caption >= _CARD_CAPTION_CHARS and _leads_elsewhere(link, url, own):
            return True
    card = next(stamp.iterancestors("article", "li"), None)
    if card is None or card.xpath(".//h1") or len(normalize.clean_html(card.text_content())) > _CARD_TEXT_CHARS:
        return False
    return any(len(normalize.clean_html(link.text_content())) >= _CARD_CAPTION_CHARS
               and _leads_elsewhere(link, url, own) for link in card.xpath(_HEADLINE_LINKS))


def _leads_elsewhere(link, url: str, own: str) -> bool:
    """Ссылка ведёт на другую страницу, не на эту статью (по ключу адреса)."""
    href = (link.get("href") or "").strip()
    if not href or href.startswith(("#", "javascript:")):
        return False
    try:
        return normalize.url_key(urljoin(url, href)) != own
    except ValueError:
        return False


def date_from_markup(doc, url: str | None = None) -> datetime | None:
    """Дата публикации из разметки страницы статьи: мета-теги, itemprop, JSON-LD.

    Прежде смотрелись только `article:published_time`, `pubdate` и первый `<time>`:
    на ЦДУ ТЭК, Сколтехе и ТеДо этого не было, и `published_at` оставался пуст.
    `url`: адрес статьи; с ним `<time>` в карточке соседней новости не в счёт (own_times). Дату со слешем читает тем
    порядком, каким её пишет эта страница (page_month_first).
    """
    values: list[str] = []
    for xpath in (
        "//meta[@property='article:published_time']/@content",
        "//meta[@name='pubdate']/@content",
        "//meta[@itemprop='datePublished']/@content",
        "//*[@itemprop='datePublished']/@datetime",
        "//meta[@name='date']/@content",
        "//meta[@name='DC.date' or @name='dc.date']/@content",
    ):
        try:
            values.extend(str(v) for v in doc.xpath(xpath))
        except Exception:  # noqa: BLE001: битая разметка не должна ронять разбор
            continue
    stamps = own_times(doc, url)
    values.extend(str(stamp.get("datetime")) for stamp in stamps if stamp.get("datetime"))
    values.extend(_json_ld_published(doc))
    if stamps:
        values.append(str(stamps[0].xpath("string()")))
    month_first = page_month_first(doc) if any("/" in value for value in values) else False
    for value in values:
        parsed = date_from_text(value, month_first=month_first)
        if parsed is not None:
            return parsed
    return None


# Свои места даты статьи для сверки с адресом (#139): те же, что у date_from_markup и первого
# разбора в article_page, но в своём порядке и по первому значению каждого. Видимый текст первого
# `<time>` идёт сразу за его атрибутом; следующие `<time itemprop="datePublished">` у Pipeline & Gas
# Journal: даты соседних новостей того же месяца, сверку с адресом они проходят. Прежние списки не
# сведены сюда нарочно: страница без даты в адресе разбирается ровно как раньше.
_ARTICLE_DATE_XPATHS = (
    "string(//meta[@property='article:published_time']/@content)",
    "string(//meta[@name='pubdate']/@content)",
    None,  # первый свой <time>: атрибут datetime и видимый текст (own_times)
    "string(//meta[@itemprop='datePublished']/@content)",
    "string(//*[@itemprop='datePublished']/@datetime)",
    "string(//meta[@name='date']/@content)",
    "string(//meta[@name='DC.date' or @name='dc.date']/@content)",
)


def article_date_values(doc, url: str | None = None) -> list[str]:
    """Строки дат статьи со страницы: по одной из каждого своего места, JSON-LD последним. `url`: как у own_times."""
    values: list[str] = []
    for xpath in _ARTICLE_DATE_XPATHS:
        if xpath is None:
            stamps = own_times(doc, url)
            values.extend([str(stamps[0].get("datetime") or ""), str(stamps[0].xpath("string()"))] if stamps
                          else ["", ""])
            continue
        try:
            values.append(str(doc.xpath(xpath)))
        except Exception:  # noqa: BLE001: битая разметка не должна ронять разбор
            continue
    return values + _json_ld_published(doc)[:1]


def _json_ld_published(doc) -> list[str]:
    values: list[str] = []
    for script in doc.xpath("//script[@type='application/ld+json']/text()"):
        match = re.search(r'"datePublished"\s*:\s*"([^"]+)"', str(script))
        if match:
            values.append(match.group(1))
    return values


# --- Прежний разбор дат парсера листингов (перенесён из request_parser 18.09) ---
# Имена в request_parser сохранены алиасами: на них ссылаются тесты и соседние модули.

_DATE_TEXT_RE = re.compile(r"\b(20\d{2}[-/.]\d{1,2}[-/.]\d{1,2})\b")
# Форма даты внутри более длинной строки: ISO, «19 August 2026», «August 25, 2026».
# Используется только как запасной путь в _parse_datetime: см. комментарий там.
_DATE_IN_TEXT_RE = re.compile(
    r"\b\d{4}-\d{2}-\d{2}\b"
    r"|\b\d{1,2}\s+[A-Za-z]{3,9}\.?\s+\d{4}\b"
    r"|\b[A-Za-z]{3,9}\.?\s+\d{1,2},?\s+\d{4}\b"
)


def guess_date_text(raw: str) -> str:
    if not raw:
        return ""
    match = _DATE_TEXT_RE.search(raw)
    return match.group(1) if match else ""


# Дата через точку («05.11.2026») и в русских, и в европейских источниках пишется днём первым, а разбор по умолчанию
# ставит первым месяц: 5 ноября становилось 11 мая, и такую прошедшую дату рубеж будущего не отсекал. День первым только
# у строки, которая начинается с такой даты: ISO «2026-11-05» с тем же флагом читается как 11 мая. Дату со слешем
# (американскую) правило не трогает.
_DOTTED_DATE_RE = re.compile(r"\s*\d{1,2}\.\d{1,2}\.\d{2,4}(?!\d)")


def _try_parse_datetime(raw: str) -> datetime | None:
    try:
        return dateparser.parse(raw, dayfirst=bool(_DOTTED_DATE_RE.match(raw)))
    except (ValueError, TypeError, OverflowError):
        return None


def parse_datetime(raw: str) -> datetime | None:
    if not raw:
        return None
    parsed = _try_parse_datetime(raw)
    if parsed is None:
        # В карточке листинга дата почти никогда не лежит одна: рядом автор и название
        # издания («August 25, 2026 • JPT Staff • Journal of Petroleum Technology»).
        # Строгий разбор на такой строке падает, и источник годами идёт с пустым
        # published_at: ровно это было у JPT.
        #
        # dateparser.parse(fuzzy=True) сюда НЕ годится, проверено на реальных строках:
        # он выдумывает дату там, где её нет: «Section 5 of 12» превращалось в
        # 2026-05-12, а «Halliburton 2026 Q3 results webcast» в 2026-03-25. Поэтому
        # сначала вырезаем ФОРМУ даты, и разбираем только её.
        match = _DATE_IN_TEXT_RE.search(raw)
        if match:
            parsed = _try_parse_datetime(match.group(0))
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    if normalize.is_future_date(parsed):
        return None  # дата-анонс из будущего (календарь событий): не дата публикации
    return parsed


def as_utc(value: datetime | str | None) -> datetime | None:
    """Дата из базы или из JSON задачи воркера NL (строка ISO, в том числе с «Z»), с поясом; без пояса считается UTC.
    Не parse_datetime: здесь не разбор текста страницы, а наша же дата, и будущее не отбрасывается. Нет даты или она
    нечитаема: None."""
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
