"""Что взять со страницы статьи: заголовок, дата публикации, текст.

Вынесено из request_parser 28.09, когда правки извлечения вывели его за 500 строк (так же,
как 18.09 выбор ссылок листинга ушёл в listing_cards). Здесь: только разбор уже скачанной
страницы; скачивание, листинг и вставка остаются в request_parser.
"""

from __future__ import annotations

from datetime import datetime
import logging
import re

from oiltech_digest.config import MIN_ARTICLE_TEXT_CHARS
from oiltech_digest.ingestion import dates, normalize
from oiltech_digest.ingestion.article_fetcher import _trafilatura_extract, extract_main_text
from oiltech_digest.ingestion.dates import guess_date_text as _guess_date_from_text
from oiltech_digest.ingestion.dates import parse_datetime as _parse_datetime
from oiltech_digest.ingestion.listing_cards import usable_title

logger = logging.getLogger(__name__)


def parse_article_page(content: bytes | str, fallback_title: str = "", url: str | None = None,
                       fallback_date: datetime | None = None) -> tuple[str, datetime | None, str]:
    """Заголовок, дата публикации и текст страницы статьи.

    `fallback_title` и `fallback_date`: заголовок и дата карточки ленты. `url`, адрес статьи:
    если в нём есть дата, дата публикации обязана с ней сходиться (#139, `_published_at`). Без
    адреса, прежний разбор: так зовут ручной импорт, диагностика источника и докачка радара."""
    try:
        doc = normalize.parse_html(content)
    except (ValueError, TypeError):
        return fallback_title, None, ""

    # НЕ string(//h1[1]): XPath string() склеивает текст всех потомков БЕЗ разделителя.
    # У Neftegaz.ru лид лежит внутри того же <h1>, и на выходе получалось
    # «…развивает российские технологии ГРПНа Южно-Приобском месторождении…»:
    # заказчик присылал это дважды (22.08 «текст сливается», 08.09 «потеряли Ва»).
    # Склейка ломала и дедуп: content_hash считается по заголовку, поэтому одна
    # публикация с лидом и без лида давала разные хэши.
    heading = _text_with_separators(doc, "//h1[1]")
    page_title = doc.xpath("string(//title)")
    title = first_non_empty(
        _meta_title(doc, heading, fallback_title, page_title),
        heading,
        # Заголовок карточки ленты: раньше <title> страницы. У CNOOC нет ни og:title, ни
        # <h1>, а <title>, название раздела: 18.09 все 7 собранных новостей получили
        # один заголовок «中国海洋石油集团有限公司 公司新闻». Короткая подпись карточки
        # («Подробнее») заголовком не считается.
        fallback_title if len(normalize.clean_html(fallback_title or "")) >= 12 else "",
        page_title,
        fallback_title,
    )
    title = normalize.clean_html(title)[:500]

    published_at = _published_at(doc, url, fallback_date)

    raw_text = _own_text(content, title, extract_main_text(content, title=title))
    if len(raw_text) < MIN_ARTICLE_TEXT_CHARS:
        raw_text = _visible_text(doc)
    return title, published_at, raw_text


# Разделитель, которым сайт пристёгивает к заголовку своё имя или раздел: с пробелами по краям, поэтому дефис внутри
# слова («Rosmari-Marjoram») и двоеточие без пробела перед ним («Shell plc: …») разделителем не считаются.
_SEPARATOR = r"(?:\|\||\||::|:|/|·|•|-|–|—)"
_SEPARATOR_AFTER_RE = re.compile(rf"\s+{_SEPARATOR}\s+\S")
_SEPARATOR_BEFORE_RE = re.compile(rf"\S\s+{_SEPARATOR}\s+$")
_SEPARATOR_CHARS = " |:/·•-–—"


def _framed(whole: str, part: str) -> bool:
    """`whole` это `part` с приставкой или хвостом через разделитель: «<part> | Shell Global», «SOCAR | <part>»."""
    if not part or len(whole) <= len(part):
        return False
    if whole.startswith(part) and _SEPARATOR_AFTER_RE.match(whole, len(part)):
        return True
    return whole.endswith(part) and bool(_SEPARATOR_BEFORE_RE.search(whole[: len(whole) - len(part)]))


def _frame_of(whole: str, part: str) -> str:
    """Чем `part` обрамлён в `whole` (тот уже проверен `_framed`), без разделителя и пробелов."""
    rest = whole[len(part):] if whole.startswith(part) else whole[: len(whole) - len(part)]
    return rest.strip(_SEPARATOR_CHARS)


def _meta_title(doc, heading: str, card_title: str, page_title: str) -> str:
    """og:title (или twitter:title) без имени сайта и раздела; пусто, если их нет.

    Сайты пристёгивают к og:title своё имя или раздел, и оно шло в заголовок статьи: «<заголовок> | Shell Global»,
    «<заголовок> : 2026 News Releases | Japan Organization…» (JOGMEC), «Пресс-центр : Пресс-релизы и мероприятия |
    <заголовок>» (Новатэк, h1 там название раздела). Тогда заголовок: h1 или заголовок карточки ленты, который og:title
    обрамляет; оба обрамлены: длинный, название раздела короче заголовка. Бывает, что og:title это одно имя сайта:
    «SOCAR» при <title> «<h1> | SOCAR», «ПАО «СИБУР Холдинг» - официальный сайт» при <title>, равном h1: тогда h1.
    Короткий h1 или заголовок карточки (usable_title) не берём, og:title остаётся как был."""
    meta = normalize.clean_html(first_non_empty(
        doc.xpath("string(//meta[@property='og:title']/@content)"),
        doc.xpath("string(//meta[@name='twitter:title']/@content)"),
    ))
    if not meta:
        return ""
    own_heading, own_card = usable_title(heading), usable_title(card_title)
    framed = [own for own in (own_heading, own_card) if own and _framed(meta, own)]
    if framed:
        return max(framed, key=len)
    page = normalize.clean_html(page_title or "")
    if own_heading and _framed(page, own_heading) and _frame_of(page, own_heading) == meta:
        return own_heading
    if own_heading and page == own_heading and own_heading not in meta and meta not in own_heading:
        return own_heading
    return meta


def _published_at(doc, url: str | None, fallback_date: datetime | None) -> datetime | None:
    """Дата публикации со страницы, без неё: дата карточки ленты.

    С датой в адресе статьи берётся только сходящаяся с ней (#139). У Pipeline & Gas Journal
    первый `<time>` несёт `datetime="2025-10-01"` на всех статьях, видимый текст: настоящая дата
    «10/06/2026» (месяц первым), адрес: `/news/2026/october/…`; атрибут выигрывал, и с 30.05
    статьи ложились в октябрь 2025 года, мимо лент своих месяцев. Прежний выбор остаётся, если
    сошёлся с адресом; иначе: первая сошедшаяся из своих мест даты на странице (числовая: в том
    прочтении, что сходится), затем дата карточки ленты. Не сошлась ни одна, пусто: лента
    возьмёт дату поступления, а не дату из противоречащей разметки.
    """
    published_at = _parse_datetime(
        first_non_empty(
            doc.xpath("string(//meta[@property='article:published_time']/@content)"),
            doc.xpath("string(//meta[@name='pubdate']/@content)"),
            doc.xpath("string(//time[1]/@datetime)"),
            _guess_date_from_text(doc.xpath("string(//time[1])")),
        )
    ) or dates.date_from_markup(doc)
    in_url = dates.url_date(url)
    if in_url is None:
        return published_at or fallback_date
    if in_url.agrees(published_at):
        return published_at
    for value in dates.article_date_values(doc):
        for reading in dates.possible_dates(value):
            if in_url.agrees(reading):
                return reading
    return fallback_date if in_url.agrees(fallback_date) else None


def _own_text(content: bytes | str, title: str, text: str) -> str:
    """Текст, который принадлежит заголовку: основное извлечение или, если оно взяло
    чужой блок, второй разбор (trafilatura).

    Страж принадлежности (№24) стоял только в дозагрузке, а первичный разбор принимал
    любой блок длиннее порога. У Eni это окно чат-бота на каждой странице: 3177 одинаковых
    знаков, первая «статья» легла в базу, остальные отбивал рубеж «то же тело» (25.09).
    Второй разбор принимаем, только если он сам про заголовок, иначе остаётся прежний
    текст: хуже, чем было, не делаем. Короткий текст сюда не относится: для него есть
    запасной путь ниже по стеку.
    """
    if len(text) < MIN_ARTICLE_TEXT_CHARS or normalize.title_matches_body(title, text):
        return text
    alternative = _trafilatura_extract(content)
    if len(alternative) >= MIN_ARTICLE_TEXT_CHARS and normalize.title_matches_body(title, alternative):
        logger.debug("parse_article_page: основное извлечение не про заголовок %r — взят второй разбор", title)
        return alternative
    return text


# Запасной текст страницы длиннее этого: уже не статья, а вся страница целиком.
_FALLBACK_TEXT_LIMIT = 20000


def _visible_text(doc) -> str:
    """Текст страницы без скриптов и стилей: запасной путь, когда статья не выделилась.

    `text_content()` забирает и содержимое `<script>`: у ТеДо в «текст статьи» ложилось
    132 тыс. знаков JSON, у Kuwait Oil: 444 тыс. На проде 18.09: 42 статьи длиннее
    50 тыс. знаков, 36 из них со скриптами, самая большая 768 тыс. Модель читает
    первые 6000 знаков: то есть судила бы JavaScript вместо новости.
    """
    for node in doc.xpath("//script|//style|//noscript|//template|//svg"):
        node.drop_tree()
    return normalize.clean_html(" ".join(doc.itertext()))[:_FALLBACK_TEXT_LIMIT]


def _text_with_separators(doc, xpath: str) -> str:
    """Текст узла с ПРОБЕЛОМ между вложенными элементами.

    Замена XPath `string(...)`, который склеивает соседние текстовые узлы вплотную.
    Пустые узлы отбрасываем, остальное соединяем одним пробелом; схлопывание
    повторов делает `normalize.clean_html` выше по стеку.
    """
    try:
        parts = [str(part).strip() for part in doc.xpath(f"{xpath}//text()")]
    except Exception:  # noqa: BLE001: битый XPath не должен ронять разбор статьи
        return ""
    return " ".join(part for part in parts if part)


def first_non_empty(*values: str) -> str:
    for value in values:
        if value and str(value).strip():
            return str(value).strip()
    return ""
