"""Дата карточки ленты из данных страницы для скрипта (JSON в атрибутах data-*): только кандидату без своей даты, по
ключу адреса с query и только у ленты с селектором ссылок.

Страницы синтетические: настоящий HTML сайтов в репо не кладём."""

import json
from html import escape

from oiltech_digest.ingestion import request_parser

LISTING = "https://example.com/discover/news"
SOURCE = {"article_link_selector": 'a[href*="/discover/news/"]'}
CARDS = "".join(f'<a href="/discover/news/{slug}"><h3>Contractor completes a {slug} project offshore</h3></a>'
                for slug in ("first-well", "second-well", "third-well"))


def _page(items: list[dict], cards: str = CARDS, attribute: str = "data-content") -> bytes:
    data = escape(json.dumps({"Overview": {"TotalCount": len(items), "Items": items}}))
    return f'<html><body><div data-module="Overview" {attribute}="{data}"></div>{cards}</body></html>'.encode()


def _dates(source: dict, body: bytes) -> dict[str, str | None]:
    return {c.url.rsplit("/", 1)[-1]: c.published_at.date().isoformat() if c.published_at else None
            for c in request_parser.extract_candidate_links(source, LISTING, body)}


def test_cards_without_dates_take_them_from_page_data_by_link():
    body = _page([{"Date": "2026-09-28T00:00:00Z", "Link": "/discover/news/first-well"},
                  {"Date": "2026-09-22T00:00:00Z", "Link": "https://example.com/discover/news/second-well"},
                  {"Date": "2026-09-10T00:00:00Z", "Link": "/discover/news/other-news"}])

    assert _dates(SOURCE, body) == {"first-well": "2026-09-28", "second-well": "2026-09-22", "third-well": None}


def test_own_card_date_and_date_selector_win_over_page_data():
    items = [{"Date": "2026-09-28", "Link": "/discover/news/first-well"}]
    own = '<a href="/discover/news/first-well"><h3>Contractor completes a first well project</h3> 05.11.2026</a>'
    with_date_node = ('<div class="card"><a href="/discover/news/first-well"><h3>Contractor completes a first well '
                      'project</h3></a><span class="when">12.11.2026</span></div>')

    assert _dates(SOURCE, _page(items, own)) == {"first-well": "2026-11-05"}
    assert _dates({**SOURCE, "listing_selector": "div.card", "article_date_selector": "span.when"},
                  _page(items, with_date_node)) == {"first-well": "2026-11-12"}


def test_query_is_part_of_the_link():
    cards = "".join(f'<a href="/discover/news/view?id={n}"><h3>Contractor completes well number {n} offshore</h3></a>'
                    for n in (1, 2))
    body = _page([{"Date": "2026-09-28", "Link": "/discover/news/view?id=1"}], cards)

    dates = {c.url.rsplit("=", 1)[-1]: c.published_at for c in request_parser.extract_candidate_links(SOURCE, LISTING, body)}

    assert dates["1"] is not None and dates["2"] is None


def test_only_strict_plausible_dates_are_taken():
    items = [{"Date": "September", "Link": "/discover/news/first-well"},
             {"Date": "2026", "Link": "/discover/news/second-well"},
             {"Date": "0001-01-01T00:00:00", "Link": "/discover/news/third-well"}]

    assert set(_dates(SOURCE, _page(items)).values()) == {None}


def test_page_data_is_not_used_without_a_link_selector():
    items = [{"Date": "2026-09-28T00:00:00Z", "Link": "/discover/news/first-well"}]
    cards = f'<div class="list">{CARDS}</div>'

    assert set(_dates({}, _page(items, cards)).values()) == {None}
    assert set(_dates({"listing_selector": "div.list"}, _page(items, cards)).values()) == {None}


def test_broken_data_does_not_break_the_listing():
    broken_json = b'<html><body><div data-content="{not json"></div>' + CARDS.encode() + b"</body></html>"
    deep_json = (b'<html><body><div data-content="' + b"[" * 20000 + b'"></div>' + CARDS.encode() + b"</body></html>")
    bad_link = _page([{"Date": "2026-09-28", "Link": "http://[bad"},
                      {"Date": "2026-09-22", "Link": "/discover/news/second-well"}])

    assert set(_dates(SOURCE, broken_json).values()) == {None}
    assert set(_dates(SOURCE, deep_json).values()) == {None}
    assert _dates(SOURCE, bad_link)["second-well"] == "2026-09-22"
