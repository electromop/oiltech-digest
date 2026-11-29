"""Дата карточки ленты из данных страницы для скрипта: только кандидату без своей даты, при точном совпадении адреса и
только у ленты с селектором ссылок.

Страницы синтетические: настоящий HTML сайтов в репо не кладём."""

import json
from html import escape

from oiltech_digest.ingestion import request_parser

LISTING = "https://example.com/discover/news"
SOURCE = {"article_link_selector": 'a[href*="/discover/news/"]'}
CARDS = "".join(f'<a href="/discover/news/{slug}"><h3>Contractor completes a {slug} project offshore</h3></a>'
                for slug in ("first-well", "second-well", "third-well"))


def _page(items: list[dict], cards: str = CARDS) -> bytes:
    data = escape(json.dumps({"Overview": {"TotalCount": len(items), "Items": items}}))
    return f'<html><body><div data-module="Overview" data-content="{data}"></div>{cards}</body></html>'.encode()


def _dates(source: dict, body: bytes) -> dict[str, str | None]:
    return {c.url.rsplit("/", 1)[-1]: c.published_at.date().isoformat() if c.published_at else None
            for c in request_parser.extract_candidate_links(source, LISTING, body)}


def test_cards_without_dates_take_them_from_page_data_by_exact_link():
    body = _page([{"Date": "2026-09-28T00:00:00Z", "Link": "/discover/news/first-well"},
                  {"Date": "2026-09-22T00:00:00Z", "Link": "https://example.com/discover/news/second-well"},
                  {"Date": "2026-09-10T00:00:00Z", "Link": "/discover/news/other-news"}])

    assert _dates(SOURCE, body) == {"first-well": "2026-09-28", "second-well": "2026-09-22", "third-well": None}


def test_own_card_date_wins_over_page_data():
    cards = '<a href="/discover/news/first-well"><h3>Contractor completes a first well project</h3> 05.11.2026</a>'

    assert _dates(SOURCE, _page([{"Date": "2026-09-28", "Link": "/discover/news/first-well"}], cards)) == {
        "first-well": "2026-11-05"}


def test_page_data_is_not_used_without_a_link_selector_and_bad_json_is_ignored():
    items = [{"Date": "2026-09-28T00:00:00Z", "Link": "/discover/news/first-well"}]

    assert set(_dates({}, _page(items)).values()) == {None}
    broken = b'<html><body><div data-content="{not json"></div>' + CARDS.encode() + b"</body></html>"
    assert set(_dates(SOURCE, broken).values()) == {None}
