"""Битый адрес ссылки пропускает только себя: разбор ленты, замер ленты сторожем, поиск ленты RSS и посты LinkedIn
идут дальше без него.

Битый адрес: хост с незакрытой квадратной скобкой («http://[bad»), не IP в скобках, знак, который NFKC делает
разделителем адреса (полноширинная косая черта в имени сайта). На таком адресе urljoin и urlsplit бросают ValueError.

Страницы синтетические: настоящий HTML сайтов в репо не кладём."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading

from fastapi.testclient import TestClient
import pytest

from oiltech_digest import api, colleague_materials, config, signal_dedup
from oiltech_digest import source_watch_pages as pages
from oiltech_digest.db import repository
from oiltech_digest.ingestion import (dates, http_client, linkedin_posts, post_images, relevance_filter, request_parser,
                                      rss_discovery, rss_parser, source_diagnostics, telegram_parser)
from oiltech_digest.ingestion.normalize import url_key
from oiltech_digest.processing import digest, digest_pdf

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


# --- остальные пути: лента RSS, загрузка, настройки источника, страница статьи, выпуск --------------------------------

def _rss(*items: tuple[str, str]) -> bytes:
    entries = "".join(f"<item><title>{title}</title><link>{link}</link><pubDate>Tue, 08 Dec 2026 10:00:00 GMT</pubDate>"
                      "<description>Operator news text for the feed entry</description></item>"
                      for link, title in items)
    return (f'<?xml version="1.0" encoding="utf-8"?><rss version="2.0"><channel><title>Лента</title>'
            f"<link>{SITE}/</link>{entries}</channel></rss>").encode()


@pytest.mark.parametrize("broken", BROKEN)
def test_feed_entry_with_a_broken_link_is_skipped(monkeypatch, broken):
    """Пункт ленты RSS с битой ссылкой не становится статьёй: открыть её читатель не сможет, как пункт без ссылки."""
    monkeypatch.setattr(relevance_filter, "tag_keywords", lambda: ((), ()))
    feed = _rss((FIRST, "Contractor signs a first offshore drilling contract"),
                (broken, "Broken link item with a headline long enough for a title"),
                (SECOND, "Operator completes a second well ahead of the plan"))

    records, _ = rss_parser.extract_articles_from_feed({"id": 1, "name": "Лента"}, feed)

    assert [record["url"] for record in records] == [FIRST, SECOND]


def test_download_of_a_broken_address_returns_nothing_without_a_request(monkeypatch):
    def no_request(*args, **kwargs):
        raise AssertionError("битый адрес не качается")

    monkeypatch.setattr(http_client, "_get_session", no_request)
    monkeypatch.setattr(source_diagnostics.public_net, "session", no_request)
    for broken in BROKEN:
        assert http_client.fetch(broken) is None
        assert http_client.probe(broken) is None
        result, content = source_diagnostics.probe_url(broken)
        assert (result.status, content) == ("ERR", None)


def test_feed_discovery_goes_on_past_a_broken_address_and_a_failed_source(monkeypatch):
    """Источник с битым адресом и источник, на котором поиск ленты упал, не обрывают шаг для остальных."""
    sources = [{"id": 1, "name": "Битый адрес", "url": "http://[bad"},
               {"id": 2, "name": "Упал", "url": "https://fails.example/"},
               {"id": 3, "name": "Живой", "url": "https://site.example/"}]
    monkeypatch.setattr(rss_discovery, "probe", lambda url, timeout=0: None)
    monkeypatch.setattr(rss_discovery.repository, "get_sources_for_discovery", lambda **kwargs: sources)
    real = rss_discovery.discover_feed

    def discover(site_url, timeout=0):
        if "fails" in site_url:
            raise RuntimeError("сбой разбора")
        return real(site_url, timeout=timeout)

    monkeypatch.setattr(rss_discovery, "discover_feed", discover)

    stats = rss_discovery.discover_all(dry_run=True, workers=1)

    assert (stats["checked"], stats["errors"]) == (3, 1)
    assert sorted(item["name"] for item in stats["results"]) == ["Битый адрес", "Живой"]


@pytest.mark.parametrize("broken", BROKEN)
def test_broken_source_address_is_not_a_channel_or_a_page(broken):
    assert linkedin_posts.page_from_url(broken) is None
    assert telegram_parser.channel_from_url(broken) is None
    assert telegram_parser.preview_url_for_source({"url": broken}) is None


@pytest.mark.parametrize("broken", BROKEN)
def test_article_page_with_a_broken_own_address_is_still_read(broken):
    """Дату в пути адреса регулярное выражение находит и у битого адреса; без неё разбор пути не роняет страницу."""
    page = ("<html><head><title>Operator completes a second well</title></head><body><article>"
            "<h1>Operator completes a second well ahead of the plan</h1><p>"
            + "The operator completed the well ahead of plan and under budget. " * 10 + "</p></article></body></html>")

    title, _, text = request_parser.parse_article_page(page.encode(), "Operator completes", url=broken)

    assert dates.url_date(broken) == (None if broken == "http://[bad" else dates.UrlDate(2026, 12, 3))
    assert title.startswith("Operator completes a second well") and "under budget" in text


@pytest.mark.parametrize("broken", BROKEN)
def test_issue_dedup_and_colleague_link_skip_a_broken_address(broken):
    """Битый адрес у материала или картинки не роняет PDF и выпуск, подсказку судье «Дедупа»; ссылку коллеги с битым
    адресом бот отклоняет понятной причиной."""
    assert digest_pdf._safe_href(broken) == ""
    assert digest._is_unusable_digest_image_url(broken) is True
    assert signal_dedup._hosts([broken, "https://www.site.example/a"]) == "site.example"
    with pytest.raises(colleague_materials.InvalidMaterial):
        colleague_materials.check_url(broken)


def test_site_lists_skip_a_source_with_a_broken_address(isolated_db):
    """Список сайтов, которые сбор охватывает целиком, и знакомые адреса сайта для воркера NL: источник с битым
    адресом пропускается, остальные считаются."""
    when = datetime.now(timezone.utc) - timedelta(days=1)
    with repository.get_connection() as conn:
        for name, site in (("Битый адрес", "http://[bad"), ("Живой", "https://www.good.example/news")):
            source_id = conn.execute("INSERT INTO sources (name, source_type, url, enabled, parse_strategy) "
                                     "VALUES (%s, 'News', %s, TRUE, 'rss') RETURNING id", (name, site)).fetchone()[0]
            url = f"https://good.example/news/article-{source_id}"
            conn.execute("INSERT INTO articles (source_id, title, url, url_key, published_at, collected_at, raw_text, "
                         "language) VALUES (%s, %s, %s, %s, %s, %s, 'Текст статьи сбора', 'en')",
                         (source_id, f"Статья {source_id}", url, url_key(url), when, when))
        conn.commit()

    sites = repository.covered_collection_sites(since=when - timedelta(days=1), until=when + timedelta(days=1),
                                                min_articles=1)

    assert sites == ["good.example"]
    assert repository.recent_article_urls_for_site("http://[bad") == []


class _Redirect(BaseHTTPRequestHandler):
    """Сайт, который переадресует на битый адрес."""

    def do_GET(self) -> None:  # noqa: N802: имя задаёт http.server
        self.send_response(302)
        self.send_header("Location", "http://[bad/news/2026/12/03/third-rig")
        self.end_headers()

    def log_message(self, *args) -> None:
        pass


def test_redirect_to_a_broken_address_returns_nothing(loopback_is_public):
    """Переадресация на битый адрес: requests бросает ValueError мимо своих ошибок; загрузка отдаёт «нет», а диагностика
    ERR, как на битый адрес на входе, и не роняет проверку всего источника."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Redirect)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/news"
    try:
        assert http_client.fetch(url) is None
        assert http_client.probe(url) is None
        result, content = source_diagnostics.probe_url(url)
        assert (result.status, content) == ("ERR", None)
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("address, reason", [("http://[bad", "не разобрать"),
                                             ("http://10.0.0.5/news", "внутренней сети")])
def test_source_with_a_broken_or_internal_address_is_not_created(isolated_db, monkeypatch, address, reason):
    """Битый адрес и адрес во внутренней сети: понятный отказ при заведении, а не источник, включённый через зарубежный
    воркер (проба приняла бы ERR за блокировку с РФ-ядра)."""
    def no_probe(url):
        raise AssertionError("с таким адресом проба не нужна")

    monkeypatch.setattr(api, "probe_strategies", no_probe)
    api.app.dependency_overrides[api.require_admin] = lambda: {"id": 1, "email": "admin@example.com", "role": "admin"}
    try:
        response = TestClient(api.app).post("/api/sources", json={"name": "Битый адрес", "url": address})
    finally:
        api.app.dependency_overrides.clear()

    assert response.status_code == 400 and reason in response.json()["detail"]
    with repository.get_connection() as conn:
        assert conn.execute("SELECT count(*) FROM sources WHERE name = 'Битый адрес'").fetchone()[0] == 0
