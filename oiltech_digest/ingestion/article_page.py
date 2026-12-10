"""Что взять со страницы статьи: заголовок, дата публикации, текст.

Вынесено из request_parser 28.09, когда правки извлечения вывели его за 500 строк (так же,
как 18.09 выбор ссылок листинга ушёл в listing_cards). Здесь: только разбор уже скачанной
страницы; скачивание, листинг и вставка остаются в request_parser.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
import logging
import re

from oiltech_digest.config import MIN_ARTICLE_TEXT_CHARS
from oiltech_digest.ingestion import dates, normalize
from oiltech_digest.ingestion.article_fetcher import _trafilatura_extract, extract_main_text
from oiltech_digest.ingestion.dates import guess_date_text as _guess_date_from_text
from oiltech_digest.ingestion.dates import parse_datetime as _parse_datetime
from oiltech_digest.ingestion.listing_cards import spaced_text, usable_title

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

    title = _title(doc, fallback_title)
    title = normalize.clean_html(title)[:500]

    published_at = _published_at(doc, url, fallback_date)

    raw_text = _own_text(content, title, extract_main_text(content, title=title))
    if len(raw_text) < MIN_ARTICLE_TEXT_CHARS:
        raw_text = _visible_text(doc)
    return title, published_at, raw_text


def _title(doc, card_title: str) -> str:
    """Заголовок страницы статьи, первое непустое: вместо og:title, который просто название раздела, заголовок под
    разделом (_instead_of_section); og:title (или twitter:title) без имени сайта и раздела; h1; заголовок карточки
    ленты; <title>."""
    heading = _first_heading(doc)
    page_title = doc.xpath("string(//title)")
    meta = normalize.clean_html(first_non_empty(
        doc.xpath("string(//meta[@property='og:title']/@content)"),
        doc.xpath("string(//meta[@name='twitter:title']/@content)"),
    ))
    return first_non_empty(
        _instead_of_section(doc, meta, heading, card_title),
        _without_site_name(meta, heading, card_title, page_title, _titles_under_section_h1(doc)) if meta else "",
        heading,
        # Заголовок карточки ленты: раньше <title> страницы. У CNOOC нет ни og:title, ни
        # <h1>, а <title>, название раздела: 18.09 все 7 собранных новостей получили
        # один заголовок «中国海洋石油集团有限公司 公司新闻». Короткая подпись карточки
        # («Подробнее») заголовком не считается.
        card_title if len(normalize.clean_html(card_title or "")) >= 12 else "",
        page_title,
        card_title,
    )


# Сколько заголовков h2-h3 с начала страницы смотреть: раздел и заголовок статьи стоят в её шапке.
_SECTION_HEADINGS_LIMIT = 12


def _instead_of_section(doc, meta: str, heading: str, card_title: str) -> str:
    """Заголовок вместо og:title, который просто название раздела: у OPEC «Press Releases» у всех релизов, оно же
    первый заголовок h2 на странице, а h1 нет. Тогда первый годный (usable_title) заголовок h2-h3 после раздела, без
    него заголовок карточки ленты. og:title годной длины, h1 на странице или раздел не первым заголовком: правило
    молчит, пусто."""
    if not meta or usable_title(meta) or normalize.clean_html(heading or ""):
        return ""
    subheadings = [normalize.clean_html(spaced_text(node)) for node in doc.xpath("//h2|//h3")[:_SECTION_HEADINGS_LIMIT]]
    if not subheadings or subheadings[0] != meta:
        return ""
    for candidate in (*map(usable_title, subheadings[1:]), usable_title(card_title)):
        if candidate:
            return candidate
    return ""


def _titles_under_section_h1(doc) -> list[tuple[str, str]]:
    """(раздел, заголовок под ним): h1, который повторяет подпись ссылки той же страницы (пункт меню, раздел), и первый
    h2-h3 после него. Битая разметка: пусто."""
    pairs = []
    try:
        for node in doc.xpath("//h1"):
            section = normalize.clean_html(spaced_text(node))
            below = node.xpath("following::*[self::h2 or self::h3][1]")
            if section and below and _is_section_label(doc, section):
                pairs.append((section, normalize.clean_html(spaced_text(below[0]))))
    except Exception:  # noqa: BLE001: битая разметка не должна ронять разбор статьи
        return []
    return pairs


# Разделитель, которым сайт пристёгивает к заголовку своё имя или раздел: с пробелами по краям, поэтому дефис внутри
# слова («Rosmari-Marjoram») и двоеточие без пробела перед ним («Operator plc: …») разделителем не считаются.
_SEPARATOR = r"\s+(?:\||:|-|–|—)\s+"
_SEPARATOR_RE = re.compile(_SEPARATOR)
_FRAME_AFTER_RE = re.compile(rf"{_SEPARATOR}(?=\S)")
_FRAME_BEFORE_RE = re.compile(rf"(?<=\S){_SEPARATOR}$")


def _frame(whole: str, part: str) -> list[str] | None:
    """Куски, которыми `part` обрамлён в `whole` через разделитель, от заголовка к краю: «<part> | Shell Global» даёт
    ["Shell Global"], «Пресс-центр : Раздел | <part>» даёт ["Раздел", "Пресс-центр"]. Не обрамлён: None."""
    if not part or len(whole) <= len(part):
        return None
    if whole.startswith(part) and (match := _FRAME_AFTER_RE.match(whole, len(part))):
        return [piece for piece in _SEPARATOR_RE.split(whole[match.end():]) if piece]
    if whole.endswith(part) and (match := _FRAME_BEFORE_RE.search(whole[: len(whole) - len(part)])):
        return [piece for piece in reversed(_SEPARATOR_RE.split(whole[: match.start()])) if piece]
    return None


def _strips_to(whole: str, part: str) -> bool:
    """`whole` это `part` с именем сайта или раздела. Куски рамки короче заголовка: настоящий подзаголовок («<part> -
    ROS 2 robots connected to your CMMS») длиннее, и его не режем. Длинным может быть только крайний кусок, имя сайта:
    «<part> : 2026 News Releases | Japan Organization for Metals and Energy Security»."""
    frame = _frame(whole, part)
    if not frame:
        return False
    inner = frame[:-1] if len(frame) > 1 else frame
    return all(len(piece) < len(part) for piece in inner)


def _without_site_name(meta: str, heading: str, card_title: str, page_title: str,
                       under_sections: Iterable[tuple[str, str]]) -> str:
    """og:title без имени сайта и раздела, которые сайт к нему пристёгивает и которые шли в заголовок статьи.

    «<заголовок> | Shell Global», «Пресс-центр : Пресс-релизы и мероприятия | <заголовок>» (Новатэк, h1 там название
    раздела): заголовок это h1 или заголовок карточки ленты, который og:title обрамляет (_strips_to); подходят оба:
    длинный. og:title бывает одним именем сайта, короче h1: «SOCAR» при <title> «<h1> | SOCAR», «ПАО «СИБУР Холдинг» -
    официальный сайт» при <title>, равном h1: тогда h1. Короткие h1 и заголовок карточки (usable_title) не берём,
    иначе og:title как был.

    Заголовок под разделом: у Новатэка h1 это раздел, а заголовок стоит в h2 сразу за ним, и без подписи карточки
    (починка, ручной импорт) или с испорченной подписью раздел оставался в заголовке. `under_sections`: пары (h1-раздел,
    первый h2-h3 за ним), _titles_under_section_h1. Заголовок под разделом берётся, если og:title его обрамляет, а раздел стоит в
    рамке между заголовком и крайним куском, именем сайта («Пресс-центр : <раздел> | <заголовок>»). Раздел крайним
    куском не годится: у «<заголовок> | <длинное имя компании>», где h1 с заголовком повторяет последнюю ссылку
    навигации, имя компании из следующего h2 стало бы заголовком."""
    usable_heading, usable_card = usable_title(heading), usable_title(card_title)
    stripped = [part for part in (usable_heading, usable_card) if part and _strips_to(meta, part)]
    for section, title in under_sections:
        frame = _frame(meta, title) if usable_title(title) else None
        if frame and section in frame[:-1] and _strips_to(meta, title):
            stripped.append(title)
    if stripped:
        return max(stripped, key=len)
    if not usable_heading or len(meta) >= len(usable_heading):
        return meta
    page = normalize.clean_html(page_title or "")
    if _frame(page, usable_heading) == [meta]:
        return usable_heading
    if page == usable_heading and usable_heading not in meta and meta not in usable_heading:
        return usable_heading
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
    stamps = dates.own_times(doc, url)
    order = dates.page_month_first(doc)  # порядок даты со слешем на этой странице
    published_at = _parse_datetime(
        first_non_empty(
            doc.xpath("string(//meta[@property='article:published_time']/@content)"),
            doc.xpath("string(//meta[@name='pubdate']/@content)"),
            stamps[0].get("datetime") or "" if stamps else "",
            _guess_date_from_text(stamps[0].xpath("string()")) if stamps else "",
        ),
        month_first=order,
    ) or dates.date_from_markup(doc, url, month_first=order)
    in_url = dates.url_date(url)
    if in_url is None:
        return published_at or fallback_date
    if in_url.agrees(published_at):
        return published_at
    for value in dates.article_date_values(doc, url):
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


def _first_heading(doc) -> str:
    """Заголовок h1 страницы: первый годный (usable_title), а без годного первый непустой, если это не подпись раздела;
    h1, который целиком ссылка (логотип с именем сайта) или стоит в скрытом блоке (_is_hidden), не берётся.

    Не `//h1[1]`: это первый h1 у КАЖДОГО родителя, и у CNOOC к «Press Releases» над релизом приклеивались два h1
    подвала: все релизы получали заголовок «Press Releases Quick Links Address». Короткий h1, который повторяет подпись
    ссылки той же страницы, это пункт меню, раздел, а не заголовок статьи (_is_section_label): тогда заголовком идёт
    подпись карточки ленты."""
    try:
        texts = [normalize.clean_html(_text_with_separators(node)) for node in doc.xpath("//h1")
                 if not _is_logo(node) and not _is_hidden(node)]
    except Exception:  # noqa: BLE001: битая разметка не должна ронять разбор статьи
        return ""
    texts = [text for text in texts if text]
    if not texts:
        return ""
    usable = next((text for text in texts if usable_title(text)), "")
    if usable:
        return usable
    return "" if _is_section_label(doc, texts[0]) else texts[0]


def _is_logo(heading) -> bool:
    """h1 целиком ссылка: имя сайта в шапке (`<h1 class="site-title"><a href="/">…</a></h1>`), а не заголовок статьи."""
    text = normalize.clean_html(heading.text_content())
    linked = sum(len(normalize.clean_html(link.text_content())) for link in heading.iter("a"))
    return bool(text) and linked >= len(text)


# Скрытый блок по стилю: окно, которое показывает скрипт. У Anton Oilfield Services на каждой странице в скрытом окне
# «сайты группы» стоит h1 «Ecological Enterprise Website Group», заголовок статьи в h4, и h1 из окна побеждал подпись
# карточки ленты у каждой новости. Атрибут `hidden` скрытым не считаем, как и скрытый блок с <main> или <article>
# внутри: так прячут всю страницу до загрузки скрипта (у Equinor и LNG Industry в блоке с `hidden` настоящий h1 статьи).
_HIDDEN_STYLE_RE = re.compile(r"(?:^|;)\s*display\s*:\s*none\b", re.I)


def _is_hidden(node) -> bool:
    return any(_HIDDEN_STYLE_RE.search(item.get("style") or "") and not item.xpath(".//main|.//article")
               for item in (node, *node.iterancestors()))


def _is_section_label(doc, text: str) -> bool:
    key = text.casefold()
    return any(normalize.clean_html(link.text_content()).casefold() == key for link in doc.xpath("//a[@href]"))


def _text_with_separators(node) -> str:
    """Текст узла с ПРОБЕЛОМ между вложенными элементами.

    Замена XPath `string(...)`, который склеивает соседние текстовые узлы вплотную. У Neftegaz.ru лид лежит внутри того
    же <h1>, и на выходе получалось «…развивает российские технологии ГРПНа Южно-Приобском месторождении…»: заказчик
    присылал это дважды (22.08 «текст сливается», 08.09 «потеряли Ва»). Склейка ломала и дедуп: content_hash считается
    по заголовку, поэтому одна публикация с лидом и без лида давала разные хэши. Пустые узлы отбрасываем, остальное
    соединяем одним пробелом; схлопывание повторов делает `normalize.clean_html` выше по стеку.
    """
    try:
        parts = [str(part).strip() for part in node.xpath(".//text()")]
    except Exception:  # noqa: BLE001: битая разметка не должна ронять разбор статьи
        return ""
    return " ".join(part for part in parts if part)


def first_non_empty(*values: str) -> str:
    for value in values:
        if value and str(value).strip():
            return str(value).strip()
    return ""
