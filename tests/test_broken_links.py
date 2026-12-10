"""Битый адрес ссылки пропускает только себя: разбор ленты, замер ленты сторожем, поиск ленты RSS и посты LinkedIn
идут дальше без него.

Битый адрес: хост с незакрытой квадратной скобкой («http://[bad»), не IP в скобках, знак, который NFKC делает
разделителем адреса (полноширинная косая черта в имени сайта). На таком адресе urljoin и urlsplit бросают ValueError.

Страницы синтетические: настоящий HTML сайтов в репо не кладём."""

from __future__ import annotations

import pytest

from oiltech_digest import config
from oiltech_digest import source_watch_pages as pages
from oiltech_digest.ingestion import http_client, linkedin_posts, post_images, request_parser, rss_discovery

SITE = "https://example.com"
LISTING = f"{SITE}/news"
BROKEN = ["http://[bad", "https://[bad]/news/2026/12/03/third-rig", "https://example.com／news/2026/12/03/third-rig"]
FIRST = f"{SITE}/news/2026/12/01/first-contract"
SECOND = f"{SITE}/news/2026/12/02/second-well"


def _card(href: str, title: str, day: int) -> str:
    return f'<article><a href="{href}">{title}</a><time>{day:02d}.12.2026</time></article>'


def _listing(broken: str, base: str = "") -> bytes:
    """Две нормальные карточки, между ними карточка с битой ссылкой."""
    cards = (_card("/news/2026/12/01/first-contract", "Contractor signs a first offshore drilling contract", 1)
             + _card(broken, "Broken link card with a headline long enough for a title", 3)
             + _card("/news/2026/12/02/second-well", "Operator completes a second well ahead of the plan", 2))
    head = f'<head><meta charset="utf-8"><base href="{base}"></head>' if base else '<head><meta charset="utf-8"></head>'
    return f"<html>{head}<body>{cards}</body></html>".encode()


@pytest.mark.parametrize("broken", BROKEN)
@pytest.mark.parametrize("source", [{}, {"article_link_selector": "article a"},
                                    {"listing_selector": "article", "article_date_selector": "time"}],
                         ids=["без селекторов", "селектор ссылок", "селекторы блока и даты"])
def test_broken_link_on_the_listing_skips_only_itself(source, broken):
    candidates = request_parser.extract_candidate_links(source, LISTING, _listing(broken))

    assert [(item.url, item.published_at.day) for item in candidates] == [(SECOND, 2), (FIRST, 1)]


@pytest.mark.parametrize("broken", BROKEN)
def test_broken_base_href_resolves_links_from_the_page_address(broken):
    """Битый `<base href>`: относительные ссылки разрешаются от адреса страницы, как у браузера."""
    candidates = request_parser.extract_candidate_links({}, LISTING, _listing(broken, base=broken))

    assert [item.url for item in candidates] == [SECOND, FIRST]


@pytest.mark.parametrize("broken", BROKEN)
def test_source_watch_measures_the_listing_without_the_broken_link(monkeypatch, broken):
    monkeypatch.setattr(http_client, "fetch", lambda url, timeout=0: _listing(broken, base=broken))
    source = {"id": 7, "name": "Лента", "parse_strategy": "request", "listing_url": LISTING, "url": SITE}

    listing = pages.measure(source, {"listing": True, "articles": []})["listing"]

    assert listing["status"] == "ok"
    assert [link[0] for link in listing["candidates"]] == [SECOND, FIRST]
    assert sorted(link[0] for link in listing["links"]) == [FIRST, SECOND]


def test_feed_discovery_skips_a_broken_alternate_link():
    page = ('<html><head><meta charset="utf-8">'
            + "".join(f'<link rel="alternate" type="application/rss+xml" href="{href}">' for href in BROKEN)
            + '<link rel="alternate" type="application/rss+xml" href="/feed.xml"></head></html>').encode()

    assert rss_discovery._links_from_html(page, SITE) == [f"{SITE}/feed.xml"]


@pytest.mark.parametrize("broken", BROKEN)
def test_broken_post_and_image_addresses_are_not_used(monkeypatch, broken):
    """Битый адрес поста LinkedIn: пост без адреса (не пишется, остальные пишутся); битый адрес картинки: пост идёт
    без картинки, скачивания нет."""
    monkeypatch.setattr(config, "PUBLIC_BASE_URL", "https://platform.example")

    def download(*args, **kwargs):
        raise AssertionError("битый адрес картинки не качается")

    assert linkedin_posts.post_url(broken) is None
    assert post_images.allowed_source(broken) is False
    assert post_images.save(broken, download=download) is None
