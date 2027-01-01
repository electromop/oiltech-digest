"""Какие ссылки листинга считать статьями и в каком порядке брать их под лимит.

Вынесено из request_parser 18.09, когда правка выбора кандидатов вывела его за 500
строк. Здесь, всё, что решает «какие ссылки внутри одного источника»: порядок
(свежее первым), свой сайт или чужой, заголовок для ссылки без текста.
"""

from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta, timezone
import json
import re
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit

from oiltech_digest.ingestion import dates, normalize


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


TRACKING_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "fbclid", "gclid", "yclid", "ymclid", "_openstat", "igshid", "mc_cid", "mc_eid",
}


# Остаток HTML-сущности в имени параметра: сайт экранировал амперсанд дважды, и после разбора страницы в адресе
# осталось `&amp;quarter_3=22` или `&apos;from_24=329`. Новатэк так дал одной статье несколько адресов.
_ENTITY_RESIDUE_RE = re.compile(r"^(?:(?:amp|apos|quot|lt|gt|#\d+|#x[0-9a-f]+);)+", re.I)


def clean_query(query: str) -> str:
    """Оставить значимые query-параметры, выкинув рекламно-трекинговые; имя без остатка HTML-сущности."""
    if not query:
        return ""
    pairs = [(_ENTITY_RESIDUE_RE.sub("", key), value) for key, value in parse_qsl(query, keep_blank_values=True)]
    return urlencode([(key, value) for key, value in pairs if key and key.lower() not in TRACKING_PARAMS])


class PageMemo:
    """Что разбор ленты узнаёт об узлах одной страницы один раз на узел, а не для каждой ссылки: ключи ссылок предка
    (card_of) и дату из текста родителя ссылки (parent_date). Без этого время разбора росло с квадратом числа ссылок
    без даты: тысяча ссылок разбиралась секунды, двадцать тысяч десятки минут. Новый на каждую страницу: ключи зависят
    от её адреса."""

    def __init__(self) -> None:
        self._link_keys: dict = {}
        self._parent_dates: dict = {}

    def link_keys(self, node, home_url: str) -> frozenset[str]:
        """Ключи адресов ссылок внутри узла. Битый адрес: ключом сам его текст, он ни с чем не совпадёт и, как раньше,
        значит «здесь есть ссылка не на эту статью»."""
        if node not in self._link_keys:
            self._link_keys[node] = frozenset(
                normalize.url_key(url) if (url := normalize.absolute_url(home_url, href)) else f"\0{href}"
                for href in node.xpath(".//a/@href")
                if href and not href.startswith(("#", "javascript:", "mailto:")))
        return self._link_keys[node]

    def parent_date(self, node) -> str | None:
        """Текст даты из текста родителя ссылки (dates.guess_date_text). У ссылок прямо в общем контейнере ленты
        родитель один, и его текст читается один раз на страницу."""
        parent = node.getparent()
        if parent is None:
            return None
        if parent not in self._parent_dates:
            try:
                self._parent_dates[parent] = dates.guess_date_text(normalize.clean_html(parent.text_content()))
            except Exception:  # noqa: BLE001 - битая разметка родителя не роняет разбор ленты
                self._parent_dates[parent] = None
        return self._parent_dates[parent]


def card_of(node, home_url: str, url: str, memo: PageMemo | None = None, *, levels: int = 4):
    """Ближайший предок-карточка этой статьи: ссылки в нём ведут только на неё.

    Выше не поднимаемся: там уже список, и заголовок или дата окажутся чужими. Ссылки сравниваются по ключу адреса
    статьи (normalize.url_key) вместе со значимыми параметрами: у Новатэка номер релиза в параметре
    (`index.php?id_4=…`), и без него все ссылки ленты считались одной; карточкой становилась вся лента, и каждый
    релиз получал дату самого свежего. `levels`: на сколько предков подниматься самое большее.
    """
    # Ключ своей ссылки из её же разметки, как у соседних: адрес кандидата уже очищен (clean_query), и с косой чертой
    # или двоеточием в параметре он с разметкой не совпал бы.
    own_href = (node.get("href") or "").strip() if getattr(node, "tag", None) == "a" else ""
    own = normalize.url_key((normalize.absolute_url(home_url, own_href) if own_href else None) or url)
    memo = memo or PageMemo()
    card, current = None, node
    try:
        for _ in range(levels):
            parent = current.getparent()
            if parent is None:
                break
            keys = memo.link_keys(parent, home_url)
            if len(keys) > (own in keys):  # есть ссылка не на эту статью
                break
            card, current = parent, parent
    except (AttributeError, ValueError, UnicodeDecodeError):
        # Битая разметка отдельной ссылки не должна ронять разбор всей страницы.
        return card
    return card




_CJK_RE = re.compile(r"[\u3400-\u9fff]")


def title_width(text: str) -> int:
    """Длина заголовка в буквах: иероглиф идёт за две. «宝石管业首获国家绿证» это десять знаков и целая новость, а по
    счёту знаков она короче порога, и заголовком становился текст всей карточки вместе с датой."""
    return len(text) + len(_CJK_RE.findall(text))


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


# Данные страницы для скрипта у ленты с селектором ссылок: JSON в атрибутах data-* (у Welltec data-content: записи с
# полями Link и Date). Только строгая дата ГГГГ-ММ-ДД с 2000 года и не из будущего: «September» и «2026» библиотека
# дат достроила бы сегодняшним числом, а пустая дата .NET это 0001-01-01.
_PAGE_DATA_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$")
_PAGE_DATA_MAX_CHARS = 2_000_000


def page_data_key(url: str) -> tuple[str, str, str]:
    """Ключ адреса для дат из данных страницы: хост без www, путь без конечного слэша и query (у части сайтов номер
    статьи в нём), без схемы и якоря."""
    parts = urlsplit(url)
    return (parts.netloc or "").lower().removeprefix("www."), (parts.path or "").rstrip("/"), parts.query


def dates_from_page_data(doc, home_url: str) -> dict[tuple[str, str, str], datetime]:
    """Даты записей из данных страницы для скрипта, по ключу адреса (page_data_key); у адреса первая запись по
    порядку страницы.

    У Welltec карточки ленты рисует скрипт, дат в них нет, а список новостей с полями Link и Date лежит в атрибуте
    data-content той же страницы. Без даты карточки рубеж старых статей узнаёт дату только со страницы статьи, и сбор
    открывал бы каждую старую новость ленты в каждом цикле. Кривой JSON и битый адрес в данных пропускаются."""
    found: dict[tuple[str, str, str], datetime] = {}
    try:
        blobs = [str(value) for value in doc.xpath(
            "//@*[starts-with(name(), 'data-') and "
            "(starts-with(normalize-space(.), '{') or starts-with(normalize-space(.), '['))]")]
    except (AttributeError, ValueError, UnicodeDecodeError):
        return found
    for blob in blobs:
        if len(blob) > _PAGE_DATA_MAX_CHARS:
            continue
        try:
            pairs = list(_links_with_dates(json.loads(blob)))
        except (ValueError, RecursionError):
            continue
        for link, raw_date in pairs:
            published = _strict_date(raw_date)
            if published is None:
                continue
            try:
                key = page_data_key(urljoin(home_url, link))
            except ValueError:
                continue
            found.setdefault(key, published)
    return found


def _links_with_dates(data):
    """Пары (адрес, дата) записей JSON с полями link и date (без учёта регистра), по порядку записей."""
    queue = deque([data])
    while queue:
        item = queue.popleft()
        if isinstance(item, list):
            queue.extend(item)
        elif isinstance(item, dict):
            fields = {str(key).lower(): value for key, value in item.items()}
            link, raw_date = fields.get("link"), fields.get("date")
            if isinstance(link, str) and link.startswith(("/", "http")) and isinstance(raw_date, str):
                yield link, raw_date
            queue.extend(value for value in item.values() if isinstance(value, (list, dict)))


def _strict_date(raw: str) -> datetime | None:
    value = raw.strip()
    if not _PAGE_DATA_DATE_RE.match(value):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    if parsed.year < 2000 or parsed > datetime.now(timezone.utc) + timedelta(days=1):
        return None
    return parsed
