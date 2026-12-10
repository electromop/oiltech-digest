"""Какие `<time>` страницы статьи её собственные, а какие стоят в карточках соседних новостей.

Дата публикации берётся из первого своего `<time>` (dates.date_from_markup, article_page._published_at): чужой
`<time>` давал статье дату соседней новости.
"""

from __future__ import annotations

import itertools
from urllib.parse import urljoin

from oiltech_digest.ingestion import normalize


# Подпись ссылки сверх самой даты, с которой ссылка вокруг <time> уже карточка другой страницы, а не ссылка из одной
# даты (на архив дня).
_CARD_CAPTION_CHARS = 20
# Карточка соседней новости бывает и без ссылки вокруг даты: `<article>` или `<li>`, где рядом с `<time>` стоит
# ссылка-заголовок на другую страницу, а рядом ещё карточки с датой (список). Своя статья такой карточкой не бывает: в
# ней `<h1>` или текст длиннее _CARD_TEXT_CHARS, а одиночный короткий блок со ссылкой «читайте также» или с рубрикой в
# заголовке не список. Список ищется не выше _CARD_LIST_DEPTH предков и не выше блока со своим `<h1>`.
_CARD_TEXT_CHARS = 400
_CARD_LIST_DEPTH = 3
_CARD_HEADINGS = "self::h2 or self::h3 or self::h4 or self::h5 or self::h6"
_HEADLINE_LINKS = f".//a[@href][.//*[{_CARD_HEADINGS}]] | .//*[{_CARD_HEADINGS}]//a[@href]"
_DATED_CARDS = ".//*[self::article or self::li][.//time]"


def own_times(doc, url: str | None = None) -> list:
    """Элементы `<time>` страницы статьи, которые относятся к ней самой, в порядке документа.

    С адресом статьи пропускается `<time>` в ссылке на другую страницу вместе с её подписью: это карточка соседней
    новости. У Росатома в блоке свежих новостей рядом со статьёй первым стоит `<time>` самой свежей, и при каждом
    разборе пять разных статей получали одну дату 27.11.2026. Ссылка на эту же статью (у WordPress дата ведёт на саму
    запись) и ссылка из одной даты не карточка. Так же пропускается `<time>` в короткой карточке `<article>` или `<li>`
    из списка таких же, где рядом стоит ссылка-заголовок на другую страницу: у Petroleum Economist своей даты на
    странице нет, а сбоку блок свежих новостей, и статья получала дату самой свежей соседней, каждый день новую. Без
    адреса, как раньше: все `<time>`."""
    try:
        stamps = doc.xpath("//time")
    except Exception:  # noqa: BLE001: битая разметка не должна ронять разбор
        return []
    if url is None:
        return stamps
    own = normalize.url_key(url)
    cards = _NeighbourCards(url, own)
    return [stamp for stamp in stamps if not (_in_link_to_other_page(stamp, url, own) or cards.holds(stamp))]


def _in_link_to_other_page(stamp, url: str, own: str) -> bool:
    for link in stamp.iterancestors("a"):
        caption = len(normalize.clean_html(link.text_content())) - len(normalize.clean_html(stamp.text_content()))
        if caption >= _CARD_CAPTION_CHARS and _leads_elsewhere(link, url, own):
            return True
    return False


class _NeighbourCards:
    """Карточки соседних новостей одной страницы статьи. Вердикт считается один раз на карточку и на блок: `<time>`
    на странице бывают тысячами, и пересчёт текста карточки на каждый делал разбор квадратичным."""

    def __init__(self, url: str, own: str):
        self.url, self.own = url, own
        self._cards: dict = {}
        self._dated: dict = {}

    def holds(self, stamp) -> bool:
        card = next(stamp.iterancestors("article", "li"), None)
        if card is None:
            return False
        if card not in self._cards:
            self._cards[card] = self._headline_card(card) and self._in_list(card)
        return self._cards[card]

    def _headline_card(self, card) -> bool:
        if _text_longer_than(card, _CARD_TEXT_CHARS) or card.xpath(".//h1"):
            return False
        return any(len(normalize.clean_html(link.text_content())) >= _CARD_CAPTION_CHARS
                   and _leads_elsewhere(link, self.url, self.own) for link in card.xpath(_HEADLINE_LINKS))

    def _in_list(self, card) -> bool:
        for block in itertools.islice(card.iterancestors(), _CARD_LIST_DEPTH):
            if block not in self._dated:
                self._dated[block] = None if block.xpath(".//h1") else block.xpath(_DATED_CARDS)
            dated = self._dated[block]
            if dated is None:  # дошли до блока со своим заголовком: выше уже сама статья
                return False
            if any(other is not card and other not in card.iterancestors() and card not in other.iterancestors()
                   for other in dated):
                return True
        return False


def _text_longer_than(node, limit: int) -> bool:
    """Текст узла длиннее `limit` знаков (пробелы схлопнуты); счёт останавливается сразу за пределом."""
    total = 0
    for part in node.itertext():
        total += len(" ".join(part.split()))
        if total > limit:
            return True
    return False


def _leads_elsewhere(link, url: str, own: str) -> bool:
    """Ссылка ведёт на другую страницу, не на эту статью (по ключу адреса)."""
    href = (link.get("href") or "").strip()
    if not href or href.startswith(("#", "javascript:")):
        return False
    try:
        return normalize.url_key(urljoin(url, href)) != own
    except ValueError:
        return False
