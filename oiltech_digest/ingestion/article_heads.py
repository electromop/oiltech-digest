"""Где начинается материал издателя: обвязка страницы в начале текста статьи.

Конец текста чистит article_tails, здесь начало. Сторож вёрстки 01.12 нашёл у шести источников одно начало текста у
разных статей: меню сайта (Новатэк, Vertechs, Sinopec), верхнюю полосу, шапку и колонку портала (Automation.com),
меню вместо всей статьи (AOGR), строки контактов для прессы (Wood Mackenzie). Текст идёт во вход «Отбора», «Карточки» и
сути, и меню в начале занимало первые сотни знаков, которые модель читает внимательнее всего.

Правила, в порядке вызова из article_fetcher.extract_main_text:

- own_article_block: блок своей статьи по заголовку, когда статей на странице несколько;
- drop_chrome_blocks: меню, навигация, шапка, подвал, верхняя полоса и колонка по классу, id или роли выбрасываются до
  выбора блока статьи, как уже выбрасывались теги <nav>, <header>, <footer>, <aside>;
- wraps_page: тег обвязки, в котором оказался <main>, не выбрасывается (ошибка вёрстки, а не шапка);
- inner_text: из обёртки и вложенного блока-кандидата берётся вложенный, если весь связный текст в нём;
- prose_block: блок абзацев вместо выбранного текста, если в выбранном нет связного текста;
- cut_leading_contacts: строки контактов (почта, телефон) в начале текста.

Что из блока идёт в текст, решают is_text_item (абзац, пункт, цитата, подзаголовок, вводка блоком) и is_text_piece
(не короче порога или короткое китайское предложение): ими пользуется article_fetcher._node_text и правила выше.

Только разбор, без сети и базы.
"""

from __future__ import annotations

from collections.abc import Iterable
import re

from oiltech_digest import config
from oiltech_digest.ingestion import article_tails, normalize

# ---------------------------------------------------------------------------
#  Блок своей статьи по заголовку
# ---------------------------------------------------------------------------
# Слова заголовка должны почти целиком найтись в тексте <h1> страницы. Не «равен»:
# у Neftegaz.ru внутри того же <h1> лежит лид, у других к заголовку прилипает рубрика.
ANCHOR_MIN_SHARE = 0.85
_ANCHOR_CLEAR_LEADER = 0.6
_ANCHOR_CLEAR_MARGIN = 0.3
ANCHOR_MIN_WORDS = 3
_ANCHOR_MIN_BLOCK_CHARS = 200


def heading_words(text: str) -> list[str]:
    return re.findall(r"[a-zа-я0-9]{2,}", (text or "").lower().replace("ё", "е"))


def title_share_in(title_words: set[str], text: str) -> float:
    if not title_words:
        return 0.0
    return len(title_words & set(heading_words(text))) / len(title_words)


def _anchor_heading(doc, title: str):
    """Заголовок этой статьи на странице и сколько на ней заголовков того же уровня: (узел, число) или (None, 0)."""
    title_words = set(heading_words(title))
    if len(title_words) < ANCHOR_MIN_WORDS:
        return None, 0
    for tag in ("h1", "h2", "h3"):
        headings = doc.xpath(f"//{tag}")
        if not headings:
            continue
        shares = [title_share_in(title_words, " ".join(heading.itertext())) for heading in headings]
        best = max(shares)
        best_index = shares.index(best)
        runner_up = max((share for index, share in enumerate(shares) if index != best_index), default=0.0)
        # Заголовок в ленте и на странице расходится на опечатку («На Чукотку прибило
        # третье судно» против «прибыло» на странице, 0,83 при пороге 0,85): 40 статей
        # Neftegaz из-за этого остались с чужим телом. Явный лидер с отрывом: тоже якорь.
        if best >= ANCHOR_MIN_SHARE or (best >= _ANCHOR_CLEAR_LEADER and best - runner_up >= _ANCHOR_CLEAR_MARGIN):
            return headings[best_index], len(headings)
    return None, 0


def own_article_block(doc, title: str):
    """Блок страницы, где заголовок ЭТОЙ статьи (единственный заголовок своего уровня), и сам заголовок: (блок, узел).

    Новостные сайты с подгрузкой ленты отдают на одной странице несколько статей: у Neftegaz.ru на странице новости ОДК
    стояли ещё пять, каждая со своим <h1>, и побеждал самый длинный блок. Блок None: якоря нет или статья на странице
    одна, тогда извлечение идёт по всей странице, как раньше. Заголовок есть и без блока: им обвязка не
    выбрасывается."""
    anchor, count = _anchor_heading(doc, title)
    if anchor is None:
        return None, None
    if count < 2:
        return None, anchor  # статья на странице одна: ограничивать нечего
    block = anchor
    parent = block.getparent()
    while parent is not None and len(parent.xpath(f".//{anchor.tag}")) == 1:
        block, parent = parent, parent.getparent()
    if len(normalize.clean_html(block.text_content())) < _ANCHOR_MIN_BLOCK_CHARS:
        return None, anchor  # блок: один заголовок без текста (плоская вёрстка ленты)
    return block, anchor


# ---------------------------------------------------------------------------
#  Обвязка страницы по классу, id или роли
# ---------------------------------------------------------------------------
# Целыми словами, как в article_tails: подстрока «nav» есть в canvas, «menu» в menuitem. Колонка (sidebar) тоже
# обвязка: у Automation.com она стоит перед статьёй с рекламным текстом портала.
_CHROME_WORDS = frozenset({
    "nav", "navbar", "navigation", "topnav", "menu", "menus", "menubar", "megamenu", "submenu", "burger",
    "hamburger", "topbar", "breadcrumb", "breadcrumbs", "crumbs", "footer", "sidebar",
})
# Шапкой сайты помечают и шапку самой статьи (заголовок, дата, лид): её выбрасываем, только если в ней нет связного
# текста.
_HEADER_WORDS = frozenset({"header", "masthead"})
_CHROME_ROLES = frozenset({"navigation", "menu", "menubar", "contentinfo"})
_HEADER_ROLES = frozenset({"banner"})
_CHROME, _HEADER = "chrome", "header"
_KEEP_TAGS = frozenset({"html", "body", "main", "article"})


def _chrome_kind(node) -> str | None:
    role = (node.get("role") or "").strip().lower()
    if role in _CHROME_ROLES:
        return _CHROME
    kind = _HEADER if role in _HEADER_ROLES else None
    for token in article_tails._class_tokens(node):
        if article_tails._MODIFIER_WORDS.intersection(token):
            continue  # has-sidebar, with-header: это настройка вёрстки, а не сам блок
        if _CHROME_WORDS.intersection(token):
            return _CHROME
        if _HEADER_WORDS.intersection(token):
            kind = _HEADER
    return kind


def _holds(node, heading) -> bool:
    return heading is not None and (node is heading or any(ancestor is node for ancestor in heading.iterancestors()))


def _protected(node, heading) -> bool:
    """Узел нельзя выбросить как обвязку. Строчный элемент, ссылка или заголовок любого уровня: правило про блоки, а у
    BP ссылка посреди предложения с классом `ui-text-nav-link` уносила из текста «www.sec.gov», у СПбГУ заголовок
    «Похожие материалы» с классом `header-h3` уходил, и чистка хвостов теряла рубеж перед соседними новостями. Всё
    внутри абзаца: это текст. Блок с заголовком статьи, h1, <main> или <article>: обёртка страницы или шапка самой
    статьи, а меню внутри неё выбросится своим узлом."""
    if (node.tag in _KEEP_TAGS or node.tag in _INLINE_TAGS or node.tag in _NOT_TEXT_TAGS or node.tag in _HEADING_TAGS
            or _holds(node, heading)):
        return True
    if any(ancestor.tag in _PARAGRAPH_TAGS for ancestor in node.iterancestors()):
        return True
    return bool(node.xpath(".//h1|.//main|.//article"))


def drop_chrome_blocks(doc, heading=None) -> None:
    """Выбросить блоки обвязки страницы до выбора блока статьи. Правит документ на месте.

    Теги <nav>, <header>, <footer> выбрасывались всегда, а меню в <div class="header"> оставалось: у Vertechs на
    странице нет ни одного блока статьи по классу, и в текст шла вся страница с меню продуктов первым.
    `heading`: заголовок статьи (own_article_block), его блок не трогаем."""
    totals = _text_totals(doc, set(), _CHROME_GUARD_ITEMS)
    page_text = totals.get(doc, 0)
    marked: list = []
    marked_ids: set[int] = set()
    for node in doc.iter():
        if not isinstance(node.tag, str) or any(id(ancestor) in marked_ids for ancestor in node.iterancestors()):
            continue
        kind = _chrome_kind(node)
        if kind is None or _protected(node, heading):
            continue
        text = totals.get(node, 0)
        # Обёртка статьи с меткой в классе (body-sidebar-wrap): в ней больше половины текста статьи страницы. Шапка с
        # текстом статьи: шапка самой статьи с лидом или подзаголовком.
        if text * 2 > page_text or (kind == _HEADER and text):
            continue
        marked.append(node)
        marked_ids.add(id(node))
    for node in marked:
        if node.getparent() is not None:
            node.drop_tree()  # в отличие от remove() оставляет текст, идущий за блоком


def wraps_page(node) -> bool:
    """Тег обвязки (<header>, <footer>, <nav>, <aside>), в котором оказался <main>: ошибка вёрстки, а не обвязка.

    У Sinopec посреди страницы второй <body>, разбор кладёт <main> со статьёй внутрь <header>, и шапка уносила статью
    целиком: в базу шёл запасной путь, весь видимый текст страницы с меню первым."""
    return bool(node.xpath(".//main"))


# ---------------------------------------------------------------------------
#  Текст статьи в блоке: что из блока взял бы сбор и где связный текст
# ---------------------------------------------------------------------------
# Метки класса, с которыми сбор не берёт абзац в текст (article_fetcher._node_text): подстрокой, как там.
BAD_CLASS_RE = re.compile(
    r"(nav|menu|footer|header|cookie|banner|share|social|subscribe|"
    r"newsletter|advert|promo|related|sidebar|breadcrumb|comment)",
    re.I,
)
_PROSE_PARAGRAPH_CHARS = 60
_PROSE_ENDINGS = (".", "!", "?", "…", "»", "”", "\"", ")", "。", "！", "？")
_PARAGRAPH_TAGS = frozenset({"p", "blockquote"})
# Куски текста статьи, как их собирает article_fetcher._node_text: абзац, пункт списка, цитата, подзаголовок.
_ITEM_TAGS = frozenset({"p", "li", "blockquote", "h2", "h3"})
_ITEM_MIN_CHARS = 30
# Китайское предложение короче порога: «有关总助总师级负责人等参加。» в 14 знаков, по-английски та же мысль заняла бы
# полсотни. У Sinopec такие строки терялись посреди текста и в конце статьи. Короткий кусок тоже текст, если кончается
# китайской точкой, восклицательным или вопросительным знаком (за ним может стоять закрывающая кавычка или скобка) и в
# нём не меньше _CJK_SENTENCE_MIN иероглифов. Подзаголовок без точки и пункт меню остаются за порогом; с порогом в пять
# иероглифов в текст шли подписи к фото («图为会见现场。»).
_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_CJK_SENTENCE_END_RE = re.compile("[。！？][”’」』）)\"']*$")
_CJK_SENTENCE_MIN = 8
# Строчные элементы: их текст часть строки блока, своим куском не считается.
_INLINE_TAGS = frozenset({
    "abbr", "b", "br", "cite", "code", "em", "font", "i", "img", "label", "mark", "q", "s", "small", "span", "strong",
    "sub", "sup", "time", "u",
})
# Не текст статьи: ссылка (пункт меню, карточка соседней новости) и заголовки, которые сбор в текст не берёт.
_NOT_TEXT_TAGS = frozenset({"a", "h1", "h4", "h5", "h6"})
_HEADING_TAGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})
# Не текст страницы вовсе: счётчики, данные страницы для скрипта (`__NEXT_DATA__`), стили.
_SKIP_TAGS = frozenset({"script", "style", "noscript", "template", "svg"})


def is_text_piece(text: str) -> bool:
    """Кусок, который сбор берёт в текст статьи по длине: не короче _ITEM_MIN_CHARS или короткое китайское
    предложение."""
    return len(text) >= _ITEM_MIN_CHARS or (
        _CJK_SENTENCE_END_RE.search(text) is not None and len(_CJK_RE.findall(text)) >= _CJK_SENTENCE_MIN)


# Вводка статьи блоком без абзацев: у Aker Solutions `div.hero-article__ingress`, у JOGMEC `div.section.lead`. Сбор
# брал из блока только абзацы, пункты, цитаты и подзаголовки, и вводка терялась у каждой статьи. Метка словом целиком:
# `ingress`, но не `progress`, `lead`, но не `leadership`; в том же слове класса нет стоп-слова: `lead-image` это
# подпись к фото, `lead-form` форма заявки, `lead-story` и `card__lead` карточка чужого материала. Похожие метки на
# страницах наших источников это обвязка: `description` у баннеров куки и пейвола, `summary` и `teaser` у карточек
# соседних статей.
_LEAD_WORDS = frozenset({"ingress", "lead", "lede", "standfirst"})
_LEAD_STOP_WORDS = frozenset({"art", "caption", "card", "form", "image", "img", "media", "photo", "picture", "story",
                              "video"})
_LEAD_TAGS = frozenset({"div", "section"})
# Блок с абзацами, списком, вложенными блоками или картинкой вводкой не считается: блок сбор разберёт по кускам, а
# текст рядом с картинкой это подпись к ней.
_INNER_BLOCKS_XPATH = (".//p|.//li|.//blockquote|.//h1|.//h2|.//h3|.//h4|.//h5|.//h6|.//div|.//section|.//table"
                       "|.//form|.//img|.//figure|.//figcaption|.//picture|.//video")


def is_text_item(element) -> bool:
    """Элемент, текст которого сбор берёт одним куском: абзац, пункт, цитата, подзаголовок h2-h3 без меток обвязки
    (BAD_CLASS_RE) или вводка блоком (is_lead_block)."""
    if element.tag in _ITEM_TAGS:
        return not BAD_CLASS_RE.search(" ".join(filter(None, (element.get("class"), element.get("id")))))
    return is_lead_block(element)


def is_lead_block(element) -> bool:
    """Вводка блоком: div или section с меткой вводки, без меток обвязки, без блоков и картинок внутри, не внутри куска
    текста или ссылки (их текст сбор берёт и так), текст читается как предложение."""
    if not isinstance(element.tag, str) or element.tag not in _LEAD_TAGS:
        return False
    marks = f"{element.get('class') or ''} {element.get('id') or ''}"
    if not any(word in marks.lower() for word in _LEAD_WORDS):
        return False  # метки вводки нет и подстрокой: дёшево отсеивает почти все блоки страницы
    if not any(_LEAD_WORDS.intersection(token) and not _LEAD_STOP_WORDS.intersection(token)
               for token in article_tails._class_tokens(element) if not article_tails._MODIFIER_WORDS.intersection(token)):
        return False
    if (BAD_CLASS_RE.search(marks) or element.xpath(_INNER_BLOCKS_XPATH)
            or any(ancestor.tag in _ITEM_TAGS or ancestor.tag == "a" for ancestor in element.iterancestors())):
        return False
    return _reads_as_sentence(normalize.clean_html(element.text_content()))


def _reads_as_sentence(text: str) -> bool:
    return text.endswith(_PROSE_ENDINGS) or article_tails._SENTENCE_BREAK_RE.search(text) is not None


def _prose_value(text: str, own: int) -> int:
    if own < _PROSE_PARAGRAPH_CHARS:
        return 0
    return own if _reads_as_sentence(text) else 0


def _unlinked_text(element) -> str:
    """Текст элемента без текста ссылок внутри него."""
    text = normalize.clean_html(element.text_content())
    for link in element.iter("a"):
        text = text.replace(normalize.clean_html(link.text_content()), " ", 1)
    return normalize.clean_html(text)


def _block_line(element) -> str:
    """Строка блока: прямой текст и строчные элементы между вложенными блоками (у Росатома тело статьи идёт строками
    через <br> без единого абзаца, лид бывает целиком в <strong>)."""
    parts = [element.text or ""]
    for child in element:
        if isinstance(child.tag, str) and child.tag in _INLINE_TAGS:
            parts.append(_unlinked_text(child))
        parts.append(child.tail or "")
    return normalize.clean_html(" ".join(parts))


def _own_prose(element) -> int:
    """Знаков связного текста у самого элемента: у абзаца его текст вне ссылок, у блока строка блока, если в них есть
    предложение; иначе 0. Связный текст отличает статью от меню и подписей (prose_block)."""
    tag = element.tag if isinstance(element.tag, str) else ""
    if not tag or tag in _INLINE_TAGS or tag in _NOT_TEXT_TAGS or tag in _SKIP_TAGS or tag in ("h2", "h3"):
        return 0
    if tag in _PARAGRAPH_TAGS:
        text = _unlinked_text(element)
        return _prose_value(text, len(text))
    line = _block_line(element)
    return _prose_value(line, len(line))


def _repeats_title(text: str, title_words: set[str]) -> bool:
    return bool(title_words) and len(text) <= 2 * len(" ".join(title_words)) + 20 and (
        title_share_in(title_words, text) >= ANCHOR_MIN_SHARE)


def _own_text(element, title_words: set[str], items: frozenset[str] = _ITEM_TAGS) -> int:
    """Знаков текста статьи у самого элемента: кусок, который взял бы сбор (абзац, пункт, цитата, подзаголовок h2-h3,
    вводка блоком; вне ссылок, по мере is_text_piece, без меток обвязки, не повтор заголовка статьи), или строка блока с
    предложением. Лид и подзаголовок без точки тоже текст: у вёрстки «лид, затем блок тела» их терять нельзя. `items`:
    какие куски считать; защиты обвязки не считают пунктов списка: меню это список, и в пунктах мегаменю бывают сотни
    знаков подписей вне ссылок (Vertechs)."""
    tag = element.tag if isinstance(element.tag, str) else ""
    if tag in _ITEM_TAGS and tag not in items:
        return 0
    if is_text_item(element):
        text = _unlinked_text(element)
        if not is_text_piece(text) or _repeats_title(text, title_words):
            return 0
        return len(text)
    if tag in _ITEM_TAGS:
        return 0  # кусок с меткой обвязки
    return _own_prose(element)


def _text_map(root, measure) -> dict:
    """Текст каждого элемента под `root` (сам `root` тоже) по мере `measure`, в порядке документа. Внутри ссылки,
    абзаца, пункта, подзаголовка и скрипта своего текста нет (посчитан у них или не текст). Ключи: сами элементы,
    чтобы lxml держал те же объекты узлов, пока словарь жив. Обход без рекурсии: у битой вёрстки вложенность бывает
    глубокой."""
    own: dict = {}
    stack = [(root, False)]
    while stack:
        element, hidden = stack.pop()
        own[element] = 0 if hidden or element.tag in _SKIP_TAGS else measure(element)
        hidden_below = hidden or element.tag in _SKIP_TAGS or element.tag == "a" or element.tag in _ITEM_TAGS
        stack.extend((child, hidden_below) for child in reversed(element) if isinstance(child.tag, str))
    return own


# Куски, которые считают защиты обвязки: без пунктов списка.
_CHROME_GUARD_ITEMS = frozenset({"p", "blockquote", "h2", "h3"})


def _text_totals(root, title_words: set[str], items: frozenset[str] = _ITEM_TAGS) -> dict:
    """Текст статьи каждого элемента под `root` вместе с вложенными."""
    own = _text_map(root, lambda element: _own_text(element, title_words, items))
    totals = dict(own)
    for element in reversed(list(own)):  # вложенные раньше родителей
        parent = element.getparent()
        if element is not root and parent in totals:
            totals[parent] += totals[element]
    return totals


# Текст обёртки перед вложенным блоком, которым можно пренебречь: строка подписи или автора. Больше: там лид или
# подзаголовок, и обёртка остаётся.
_INNER_SLACK_CHARS = 40
# После вложенного блока: аннотации карточек соседних статей, «о компании». Это хвост, его чистит article_tails; доля
# больше этой: продолжение статьи, и обёртка остаётся.
_INNER_TAIL_SHARE = 0.15
_INNER_MIN_TEXT = 200


def _text_layout(root, title_words: set[str]) -> tuple[list, dict, list[int]]:
    """Текст статьи под `root` по порядку документа: элементы, {узел: (начало, конец поддерева)} и суммы с начала."""
    own = _text_map(root, lambda element: _own_text(element, title_words))
    elements = list(own)
    sizes = dict.fromkeys(elements, 1)
    for element in reversed(elements):
        parent = element.getparent()
        if element is not root and parent in sizes:
            sizes[parent] += sizes[element]
    spans = {element: (index, index + sizes[element]) for index, element in enumerate(elements)}
    sums = [0]
    for element in elements:
        sums.append(sums[-1] + own[element])
    return elements, spans, sums


def _continues_after(node, elements: list, spans: dict, sums: list[int]) -> bool:
    """После блока есть блок того же тега и класса с текстом: статья продолжается (тело разорвано врезкой рекламы)."""
    signature = (node.tag, (node.get("class") or "").strip())
    if not signature[1]:
        return False
    for element in elements[spans[node][1]:]:
        start, end = spans[element]
        if (element.tag, (element.get("class") or "").strip()) == signature and sums[end] > sums[start]:
            return True
    return False


def inner_text(best, best_text: str, scored: Iterable[tuple], title: str = "") -> str:
    """Текст вложенного блока-кандидата вместо обёртки, если текст статьи обёртки в нём.

    `scored`: (узел, текст) оценённых кандидатов в порядке документа. У Новатэка и Росатома побеждала обёртка, а в ней
    меню, хлебные крошки, заголовок дважды и карточки чужих новостей; статья лежала внутри своим блоком. Берётся самый
    глубокий такой блок. Перед ним текста статьи не больше строки подписи (иначе там лид или подзаголовок), после него
    не больше _INNER_TAIL_SHARE и нет блока того же класса (иначе продолжение статьи)."""
    elements, spans, sums = _text_layout(best, set(heading_words(title)))
    total = sums[-1]
    if total < _INNER_MIN_TEXT:
        return best_text
    chosen, chosen_text = best, best_text
    for node, text in scored:
        if node is chosen or node not in spans or not any(ancestor is chosen for ancestor in node.iterancestors()):
            continue
        start, end = spans[node]
        after = total - sums[end]
        if (sums[start] <= _INNER_SLACK_CHARS and after <= max(_INNER_SLACK_CHARS, _INNER_TAIL_SHARE * total)
                and not _continues_after(node, elements, spans, sums)):
            chosen, chosen_text = node, text
    return chosen_text


_PROSE_BLOCK_MIN_CHARS = 400


def _foreign_block(node) -> bool:
    return article_tails._has_mark(node, article_tails._FOREIGN_WORDS, article_tails._FOREIGN_PAIRS) or \
        article_tails._has_mark(node, article_tails._SITE_WORDS, article_tails._SITE_PAIRS)


def prose_block(root):
    """Узел с самым длинным связным текстом в прямых абзацах и строках, если его не меньше _PROSE_BLOCK_MIN_CHARS;
    иначе None. Блоки соседних материалов, комментариев, подвала и колонки (метки article_tails) не в счёт.

    Для текста из одних ссылок (меню вместо статьи): у AOGR после смены вёрстки лучшим кандидатом стал блок меню с
    классом content, а сама статья лежит в блоке абзацев без подходящего класса."""
    own = _text_map(root, _own_prose)
    best, best_chars = None, 0
    for node, value in own.items():
        if node.tag in _PARAGRAPH_TAGS or any(_foreign_block(item) for item in (node, *node.iterancestors())):
            continue
        chars = value + sum(own.get(child, 0) for child in node if child.tag in _PARAGRAPH_TAGS)
        if chars > best_chars:
            best, best_chars = node, chars
    return best if best_chars >= _PROSE_BLOCK_MIN_CHARS else None


def link_share(node) -> float:
    """Доля текста узла в ссылках: у меню почти весь."""
    text = len(normalize.clean_html(node.text_content()))
    linked = sum(len(normalize.clean_html(link.text_content())) for link in node.iter("a"))
    return linked / text if text else 0.0


def reads_like_list(text: str) -> bool:
    """В тексте нет связного текста: меню, список ссылок или пусто."""
    return article_tails._reads_like_list(text or "")


# ---------------------------------------------------------------------------
#  Строки контактов в начале текста
# ---------------------------------------------------------------------------
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE_RE = re.compile(r"\+\d[\d\s().-]{6,}\d|\b(?:tel|phone|тел)\.?\s*:?\s*\+?[\d\s().-]{6,}\d", re.I)
_CONTACT_LINE_MAX_CHARS = 200
_SENTENCE_ENDINGS = (".", "!", "?", "…", "。", "！", "？")
# Слов в строке контактов кроме почты и телефона: имя, фамилия, должность.
_CONTACT_LINE_MAX_WORDS = 8
_WORD_RE = re.compile(r"[^\W\d_]+")


def _contact_line(part: str) -> bool:
    """Строка контактов: почта или телефон, не предложение (нет точки в конце и границы предложений) и мало слов."""
    if len(part) > _CONTACT_LINE_MAX_CHARS or part.rstrip().endswith(_SENTENCE_ENDINGS):
        return False
    if article_tails._SENTENCE_BREAK_RE.search(part) or not (_EMAIL_RE.search(part) or _PHONE_RE.search(part)):
        return False
    rest = _PHONE_RE.sub(" ", _EMAIL_RE.sub(" ", part))
    return len(_WORD_RE.findall(rest)) <= _CONTACT_LINE_MAX_WORDS


def cut_leading_contacts(text: str) -> str:
    """Текст без строк контактов для прессы в начале: имя, почта, телефон, ни одного предложения.

    У Wood Mackenzie каждый релиз начинался с четырёх таких строк, и сторож видел одно начало у всех. Режутся строки
    подряд с начала текста, пока не встретится обычная; от текста должно остаться не меньше порога статьи. Лид из одного
    предложения с почтой или телефоном («…open until 15 December at events@forum.org.») строкой контактов не
    считается."""
    parts = (text or "").split("\n\n")
    count = 0
    for part in parts[:-1]:
        if not _contact_line(part):
            break
        count += 1
    if not count:
        return text
    rest = "\n\n".join(parts[count:]).lstrip()
    return rest if len(rest) >= config.MIN_ARTICLE_TEXT_CHARS else text
