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
    одна, тогда извлечение идёт по всей странице, как раньше. Заголовок есть и без блока: им обвязка не выбрасывается."""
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
    """Узел нельзя выбросить как обвязку. Строчный элемент, ссылка или заголовок: правило про блоки, а у BP ссылка
    посреди предложения с классом `ui-text-nav-link` уносила из текста «www.sec.gov». Всё внутри абзаца: это текст.
    Блок с заголовком статьи, h1, <main> или <article>: обёртка страницы или шапка самой статьи, а меню внутри неё
    выбросится своим узлом."""
    if node.tag in _KEEP_TAGS or node.tag in _INLINE_TAGS or node.tag in _NOT_PROSE_TAGS or _holds(node, heading):
        return True
    if any(ancestor.tag in _PARAGRAPH_TAGS for ancestor in node.iterancestors()):
        return True
    return bool(node.xpath(".//h1|.//main|.//article"))


def drop_chrome_blocks(doc, heading=None) -> None:
    """Выбросить блоки обвязки страницы до выбора блока статьи. Правит документ на месте.

    Теги <nav>, <header>, <footer> выбрасывались всегда, а меню в <div class="header"> оставалось: у Vertechs на странице
    нет ни одного блока статьи по классу, и в текст шла вся страница с меню продуктов первым. `heading`: заголовок
    статьи (own_article_block), его блок не трогаем."""
    totals = _prose_totals(doc)
    page_prose = totals.get(doc, 0)
    marked: list = []
    marked_ids: set[int] = set()
    for node in doc.iter():
        if not isinstance(node.tag, str) or any(id(ancestor) in marked_ids for ancestor in node.iterancestors()):
            continue
        kind = _chrome_kind(node)
        if kind is None or _protected(node, heading):
            continue
        prose = totals.get(node, 0)
        # Обёртка статьи с меткой в классе (body-sidebar-wrap): в ней больше половины связного текста страницы. Шапка
        # со связным текстом: шапка самой статьи с лидом.
        if prose * 2 > page_prose or (kind == _HEADER and prose):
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
#  Связный текст: абзацы и строки с предложениями
# ---------------------------------------------------------------------------
_PROSE_PARAGRAPH_CHARS = 60
_PROSE_ENDINGS = (".", "!", "?", "…", "»", "”", "\"", ")", "。", "！", "？")
_PARAGRAPH_TAGS = frozenset({"p", "blockquote"})
# Строчные элементы: их текст часть строки блока, своим куском не считается.
_INLINE_TAGS = frozenset({
    "abbr", "b", "br", "cite", "code", "em", "font", "i", "img", "label", "mark", "q", "s", "small", "span", "strong",
    "sub", "sup", "time", "u",
})
# Не связный текст: ссылка (пункт меню, карточка соседней новости) и заголовок, хотя бы он кончался скобкой
# («…АЭС «Тяньвань» (Китай)»). Подзаголовок h2-h6, который сам законченное предложение, связный текст: у JPT под
# заголовком h2 с выжимкой статьи («…added another $18 billion in purchases in October alone.»).
_NOT_PROSE_TAGS = frozenset({"a", "h1", "h2", "h3", "h4", "h5", "h6"})
_SUBHEADING_TAGS = frozenset({"h2", "h3", "h4", "h5", "h6"})
_SENTENCE_ENDINGS = (".", "!", "?", "…", "。", "！", "？")


def _prose_value(text: str, own: int) -> int:
    if own < _PROSE_PARAGRAPH_CHARS:
        return 0
    return own if text.endswith(_PROSE_ENDINGS) or article_tails._SENTENCE_BREAK_RE.search(text) else 0


def _unlinked_text(element) -> str:
    """Текст строчного элемента без текста ссылок внутри него."""
    text = normalize.clean_html(element.text_content())
    for link in element.iter("a"):
        text = text.replace(normalize.clean_html(link.text_content()), " ", 1)
    return text


def _own_prose(element) -> int:
    """Знаков связного текста у самого элемента, если в нём есть предложение; иначе 0. У абзаца это весь его текст вне
    ссылок, у блока его строка: прямой текст и строчные элементы между вложенными блоками (у Росатома тело статьи идёт
    строками через <br> без единого абзаца, лид бывает целиком в <strong>)."""
    tag = element.tag if isinstance(element.tag, str) else ""
    if tag in _SUBHEADING_TAGS:
        text = _unlinked_text(element)
        return len(text) if len(text) >= _PROSE_PARAGRAPH_CHARS and text.endswith(_SENTENCE_ENDINGS) else 0
    if not tag or tag in _INLINE_TAGS or tag in _NOT_PROSE_TAGS:
        return 0
    if tag in _PARAGRAPH_TAGS:
        text = normalize.clean_html(element.text_content())
        linked = sum(len(normalize.clean_html(link.text_content())) for link in element.iter("a"))
        return _prose_value(text, len(text) - linked)
    parts = [element.text or ""]
    for child in element:
        if isinstance(child.tag, str) and child.tag in _INLINE_TAGS:
            parts.append(_unlinked_text(child))
        parts.append(child.tail or "")
    line = normalize.clean_html(" ".join(parts))
    return _prose_value(line, len(line))


def _own_prose_map(root) -> dict:
    """Связный текст каждого элемента под `root` (сам `root` тоже), в порядке документа. Текст внутри ссылки не
    связный текст (карточка соседней новости), а вложенное в абзац уже посчитано абзацем. Ключи: сами элементы, чтобы
    lxml держал те же объекты узлов, пока словарь жив. Обход без рекурсии: у битой вёрстки вложенность бывает глубокой."""
    own: dict = {}
    stack = [(root, False)]
    while stack:
        element, hidden = stack.pop()
        own[element] = 0 if hidden else _own_prose(element)
        hidden_below = hidden or element.tag == "a" or element.tag in _PARAGRAPH_TAGS
        stack.extend((child, hidden_below) for child in reversed(element) if isinstance(child.tag, str))
    return own


def _prose_totals(root) -> dict:
    """Связный текст каждого элемента под `root` вместе с вложенными."""
    own = _own_prose_map(root)
    totals = dict(own)
    for element in reversed(list(own)):  # вложенные раньше родителей
        parent = element.getparent()
        if element is not root and parent in totals:
            totals[parent] += totals[element]
    return totals


# Связный текст обёртки перед вложенным блоком, которым можно пренебречь: подпись к картинке, строка даты. Больше:
# там лид, и обёртка остаётся.
_INNER_SLACK_CHARS = 80
# После вложенного блока: аннотации карточек соседних статей, «о компании». Это хвост, его чистит article_tails; доля
# больше этой: продолжение статьи, и обёртка остаётся.
_INNER_TAIL_SHARE = 0.15
_INNER_MIN_PROSE = 200


def _prose_layout(root) -> tuple[dict, list[int]]:
    """Где связный текст под `root` по порядку документа: {узел: (начало, конец поддерева)} и суммы с начала."""
    own = _own_prose_map(root)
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
    return spans, sums


def inner_text(best, best_text: str, scored: Iterable[tuple]) -> str:
    """Текст вложенного блока-кандидата вместо обёртки, если связный текст обёртки в нём.

    `scored`: (узел, текст) оценённых кандидатов в порядке документа. У Новатэка и Росатома побеждала обёртка, а в ней
    меню, хлебные крошки, заголовок дважды и карточки чужих новостей; статья лежала внутри своим блоком. Берётся самый
    глубокий такой блок. Перед ним связного текста не больше подписи (иначе там лид), после него не больше
    _INNER_TAIL_SHARE (иначе продолжение статьи)."""
    spans, sums = _prose_layout(best)
    total = sums[-1]
    if total < _INNER_MIN_PROSE:
        return best_text
    chosen, chosen_text = best, best_text
    for node, text in scored:
        if node is chosen or node not in spans or not any(ancestor is chosen for ancestor in node.iterancestors()):
            continue
        start, end = spans[node]
        if sums[start] <= _INNER_SLACK_CHARS and total - sums[end] <= max(_INNER_SLACK_CHARS, _INNER_TAIL_SHARE * total):
            chosen, chosen_text = node, text
    return chosen_text


_PROSE_BLOCK_MIN_CHARS = 400


def prose_block(root):
    """Узел с самым длинным связным текстом в прямых абзацах и строках, если его не меньше _PROSE_BLOCK_MIN_CHARS;
    иначе None.

    Для текста без единого предложения (меню вместо статьи): у AOGR после смены вёрстки лучшим кандидатом стал блок
    меню с классом content, а сама статья лежит в блоке абзацев без подходящего класса."""
    own = _own_prose_map(root)
    best, best_chars = None, 0
    for node, value in own.items():
        if node.tag in _PARAGRAPH_TAGS:
            continue
        chars = value + sum(own.get(child, 0) for child in node if child.tag in _PARAGRAPH_TAGS)
        if chars > best_chars:
            best, best_chars = node, chars
    return best if best_chars >= _PROSE_BLOCK_MIN_CHARS else None


def reads_like_list(text: str) -> bool:
    """В тексте нет связного текста: меню, список ссылок или пусто."""
    return article_tails._reads_like_list(text or "")


# ---------------------------------------------------------------------------
#  Строки контактов в начале текста
# ---------------------------------------------------------------------------
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE_RE = re.compile(r"\+\d[\d\s().-]{6,}\d|\b(?:tel|phone|тел)\.?\s*:?\s*\+?\d", re.I)
_CONTACT_LINE_MAX_CHARS = 200


def cut_leading_contacts(text: str) -> str:
    """Текст без строк контактов для прессы в начале: имя, почта, телефон, ни одного предложения.

    У Wood Mackenzie каждый релиз начинался с четырёх таких строк, и сторож видел одно начало у всех. Режутся строки
    подряд с начала текста, пока не встретится обычная; от текста должно остаться не меньше порога статьи."""
    parts = (text or "").split("\n\n")
    count = 0
    for part in parts[:-1]:
        if (len(part) > _CONTACT_LINE_MAX_CHARS or article_tails._SENTENCE_BREAK_RE.search(part)
                or not (_EMAIL_RE.search(part) or _PHONE_RE.search(part))):
            break
        count += 1
    if not count:
        return text
    rest = "\n\n".join(parts[count:]).lstrip()
    return rest if len(rest) >= config.MIN_ARTICLE_TEXT_CHARS else text
