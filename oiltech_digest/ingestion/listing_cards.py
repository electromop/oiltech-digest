"""Какие ссылки листинга считать статьями и в каком порядке брать их под лимит.

Вынесено из request_parser 18.09, когда правка выбора кандидатов вывела его за 500
строк. Здесь, всё, что решает «какие ссылки внутри одного источника»: порядок
(свежее первым), свой сайт или чужой, заголовок для ссылки без текста.
"""

from __future__ import annotations

from datetime import datetime
import json
import re
from urllib.parse import urljoin, urlsplit

from oiltech_digest.ingestion import normalize
from oiltech_digest.ingestion.dates import parse_datetime


def safe_text_content(node) -> str:
    try:
        return node.text_content()
    except UnicodeDecodeError:
        return ""


def spaced_text(node) -> str:
    """Текст узла с пробелом между элементами. `text_content()` склеивает соседей
    вплотную: «…fraud warning02.04.2025», и дата теряет границу слова."""
    try:
        return " ".join(part.strip() for part in node.itertext() if part and part.strip())
    except (AttributeError, ValueError, UnicodeDecodeError, TypeError):
        return ""


# `sources.listing_strategy`: лента, выбранная селектором, уже идёт от новых к старым:
# её порядок не перестраивать по датам. Задаётся источнику в реестре оверрайдов.
PAGE_ORDER = "page_order"


def ordered(candidates: list[tuple[int, object]], *, trust_page_order: bool,
            keep_page_order: bool = False) -> list:
    """Порядок, в котором кандидаты идут под лимит: свежее: первым.

    Раньше сортировка была `(-балл, есть ли дата, дата ПО ВОЗРАСТАНИЮ, адрес)`: из
    датированных под лимит шли самые СТАРЫЕ, из недатированных: первые по АЛФАВИТУ
    адреса. Порядок страницы, где лента свежим сверху, выбрасывался. Закреплённые
    пункты занимали места навсегда, и источник «замерзал» на первом улове.

    Теперь: датированные: от новых к старым; недатированные: в порядке страницы
    (при заданном селекторе это и есть лента) или, без селектора, сперва по баллу
    статейности, а внутри балла: в порядке страницы.

    `keep_page_order`: порядок страницы целиком, датированные не поднимаются над
    недатированными. Только для ленты источника, выбранной селектором (`PAGE_ORDER`):
    у Petronas свежайший релиз идёт первым, в блоке «Featured News» БЕЗ даты, а за ним:
    двенадцать датированных карточек, и по общему правилу он уходил за лимит 12 (25.09).
    Общее правило не меняется: смена порядка 18.09 дала массовый пересбор старья.
    """
    if keep_page_order:
        return [item for _, item in sorted(candidates, key=lambda pair: pair[0])]
    dated = [pair for pair in candidates if pair[1].published_at is not None]
    undated = [pair for pair in candidates if pair[1].published_at is None]
    dated.sort(key=lambda pair: (-pair[1].published_at.timestamp(), pair[0]))
    if trust_page_order:
        undated.sort(key=lambda pair: pair[0])
    else:
        undated.sort(key=lambda pair: (-pair[1].score, pair[0]))
    return [item for _, item in dated + undated]


GENERIC_LINK_TEXT_RE = re.compile(
    r"^(подробнее|читать далее|читать|далее|узнать больше|перейти|смотреть|"
    r"read more|learn more|more|view press release|view more|details|see more|continue reading)\W*$",
    re.I,
)


def same_site(host: str, base_host: str) -> bool:
    """Ссылка того же сайта: тот же хост или его поддомен.

    Строгое равенство хостов отсекало новости на поддомене: у ТПУ лента живёт на
    `news.tpu.ru`, а источник был заведён на `tpu.ru`: не прошла ни одна ссылка.
    Родительский домен и соседние поддомены не принимаем: там навигация сайта.
    """
    host = (host or "").lower().removeprefix("www.")
    base = (base_host or "").lower().removeprefix("www.")
    return bool(host) and (host == base or host.endswith("." + base))


def link_key(url: str) -> tuple[str, str]:
    parts = urlsplit(url)
    return (parts.netloc or "").lower().removeprefix("www."), (parts.path or "").rstrip("/")


def card_of(node, home_url: str, url: str):
    """Ближайший предок-карточка этой статьи: ссылки в нём ведут только на неё.

    Выше не поднимаемся: там уже список, и заголовок или дата окажутся чужими.
    """
    own = link_key(url)
    card, current = None, node
    try:
        for _ in range(4):
            parent = current.getparent()
            if parent is None:
                break
            others = {
                link_key(urljoin(home_url, href))
                for href in parent.xpath(".//a/@href")
                if href and not href.startswith(("#", "javascript:", "mailto:"))
            }
            others.discard(own)
            if others:
                break
            card, current = parent, parent
    except (AttributeError, ValueError, UnicodeDecodeError):
        # Битая разметка отдельной ссылки не должна ронять разбор всей страницы.
        return card
    return card


def usable_title(value: str | None) -> str:
    """Подпись годится в заголовок: не короче 18 знаков и не «Подробнее» с собратьями. Не годится: пустая строка."""
    value = normalize.clean_html(value or "")
    return value if len(value) >= 18 and not GENERIC_LINK_TEXT_RE.match(value) else ""


def wrapped_card_title(node, link_text: str) -> str:
    """Заголовок ссылки, которая обнимает всю карточку: её текст `link_text` это раздел, заголовок, анонс и дата вместе.

    Такой текст становится и заголовком статьи, если у страницы статьи нет своего: у Jereh нет og:title, а
    единственный h1 это пустой логотип, и заголовком легло «Jereh Group <заголовок> <анонс>… Nov 12, 2026».
    Заголовок тогда: целый элемент внутри ссылки, когда в ней есть и другой текст. Первым элемент, чей текст повторяет
    подпись картинки (у Jereh div с заголовком и alt картинки), затем заголовки h1-h4 по уровню. Кусок подписи или
    текста не берём: подпись короче заголовка обрезала бы его. Не подошло ничего: текст ссылки как есть."""
    try:
        alts = {usable_title(str(alt)) for alt in node.xpath(".//img/@alt")} - {""}
        confirmed = [element for element in node.iterdescendants()
                     if alts and isinstance(element.tag, str) and usable_title(safe_text_content(element)) in alts]
        headings = [heading for level in ("h1", "h2", "h3", "h4") for heading in node.iterdescendants(level)]
        for element in confirmed + headings:
            value = usable_title(safe_text_content(element))
            if value and len(value) < len(link_text):
                return value
    except (AttributeError, ValueError, UnicodeDecodeError):
        return link_text
    return link_text


def fallback_title(node, card) -> str:
    """Заголовок для ссылки без текста: атрибуты ссылки, заголовок карточки, alt картинки."""
    try:
        for attr in ("title", "aria-label"):
            if found := usable_title(node.get(attr)):
                return found
        if card is not None:
            for heading in card.xpath(".//h1|.//h2|.//h3|.//h4|.//*[contains(@class, 'title')]"):
                if found := usable_title(safe_text_content(heading)):
                    return found
        for alt in node.xpath(".//img/@alt"):
            if found := usable_title(alt):
                return found
        if card is not None:
            text = usable_title(spaced_text(card))
            if text and len(text) <= 300:
                return text
            # Карточка с анонсом длиннее 300 знаков, заголовок не в h1-h4 (Mubadala:
            # «1 Sep | Mubadala Energy Publishes 2025 Sustainability Report… | анонс |
            # Learn more»). Заголовок: первый содержательный фрагмент карточки.
            for part in card.itertext():
                if (found := usable_title(part)) and len(found) <= 300:
                    return found
    except (AttributeError, ValueError, UnicodeDecodeError):
        return ""
    return ""


# Данные страницы для скрипта: JSON в атрибутах (у Welltec data-content) и в <script type="application/json"> или
# "application/ld+json". Поля адреса и даты записи, без учёта регистра.
_PAGE_DATA_LINK_KEYS = ("link", "url", "href")
_PAGE_DATA_DATE_KEYS = ("date", "datepublished", "publishdate", "publisheddate", "publishedat")
_PAGE_DATA_MAX_CHARS = 2_000_000


def dates_from_page_data(doc, home_url: str) -> dict[tuple[str, str], datetime]:
    """Даты записей из данных страницы для скрипта, по ключу адреса (link_key).

    У Welltec карточки ленты рисует скрипт, дат в них нет, а список новостей с полями Link и Date лежит в атрибуте
    data-content той же страницы. Без даты карточки рубеж старых статей узнаёт дату только со страницы статьи, и сбор
    открывал бы каждую старую новость ленты в каждом цикле."""
    found: dict[tuple[str, str], datetime] = {}
    try:
        blobs = [str(value) for value in doc.xpath(
            "//@*[starts-with(normalize-space(.), '{') or starts-with(normalize-space(.), '[')]")]
        blobs += [str(text) for text in doc.xpath(
            "//script[@type='application/json' or @type='application/ld+json']/text()")]
    except (AttributeError, ValueError, UnicodeDecodeError):
        return found
    for blob in blobs:
        if len(blob) > _PAGE_DATA_MAX_CHARS:
            continue
        try:
            data = json.loads(blob)
        except ValueError:
            continue
        for link, raw_date in _links_with_dates(data):
            published = parse_datetime(raw_date)
            if published is not None:
                found.setdefault(link_key(urljoin(home_url, link)), published)
    return found


def _links_with_dates(data):
    """Пары (адрес, дата) из записей JSON, где есть оба поля."""
    stack = [data]
    while stack:
        item = stack.pop()
        if isinstance(item, list):
            stack.extend(item)
        elif isinstance(item, dict):
            fields = {str(key).lower(): value for key, value in item.items()}
            link = next((fields[key] for key in _PAGE_DATA_LINK_KEYS
                         if isinstance(fields.get(key), str) and fields[key].startswith(("/", "http"))), None)
            raw_date = next((fields[key] for key in _PAGE_DATA_DATE_KEYS
                             if isinstance(fields.get(key), str) and fields[key].strip()), None)
            if link and raw_date:
                yield link, raw_date
            stack.extend(value for value in item.values() if isinstance(value, (list, dict)))
