"""Закрытые сайты: честная подпись, дата из структурированных данных, заголовок из иероглифов и регион «mac», за
страницами которого сервер сам не ходит."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace

import pytest

from oiltech_digest import network_policy, source_watch
from oiltech_digest.db import repository
from oiltech_digest.ingestion import (article_page, body_repair, dates, http_client, page_data, request_parser, rss_parser,
                                      source_diagnostics, source_overrides, verdicts)
from tests.industry_events_support import admin, clock  # noqa: F401: фикстуры
from tests.mac_collector_support import TEXT, add_source, sql

NOW = datetime(2026, 12, 30, 4, 30, tzinfo=timezone.utc)
MAC = {"id": 1, "name": "Журнал", "parse_strategy": "request", "network_region": "mac", "listing_url": "https://journal.example/latest"}


# --- подпись ------------------------------------------------------------------------------------


def test_collector_names_itself_and_does_not_pose_as_a_browser():
    headers = http_client._DEFAULT_HEADERS
    assert headers["User-Agent"].startswith("OilTechDigest/")
    assert not any(word in headers["User-Agent"] for word in ("Mozilla", "Chrome", "Safari", "AppleWebKit"))
    assert headers["Accept-Language"]  # без него часть сайтов отказывает и честному имени


# --- дата ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("raw, read", [
    ("2026-12-22T21:54:09.381Z", "2026-12-22T21:54:09.381000+00:00"), ("2026-12-22T21:54:09+03:00", "2026-12-22T21:54:09+03:00"),
    ("2026-12-22T21:54", "2026-12-22T21:54:00+00:00"), ("2026-12-22", "2026-12-22T00:00:00+00:00")])
@pytest.mark.parametrize("url", ["https://x.example/a", "https://x.example/2026/12/22/a"])
def test_date_of_the_structured_data_is_read_with_its_time(raw, read, url):
    """Дата бывает только в JSON-LD, вложенная в граф: раньше такие статьи сутки стояли без даты. Время при этом не теряется,
    есть дата в адресе статьи или нет."""
    graph = {"@graph": [{"@type": "WebPage"}, {"@type": "NewsArticle", "datePublished": raw}]}
    page = (f'<html><head><script type="application/ld+json">{json.dumps(graph)}</script></head><body><article><h1>Operators Post '
            f"More Oil per Foot in the Basin</h1><p>{TEXT}</p></article></body></html>")
    _, published, _ = article_page.parse_article_page(page.encode(), "Operators Post More Oil per Foot in the Basin", url=url)
    assert published.isoformat() == read


@pytest.mark.parametrize("text", ["артикул 2026-12-22TX", "номер 2026-12-225"])
def test_number_that_only_looks_like_a_date_is_not_one(text):
    assert dates.date_from_text(text) is None


# --- заголовок ----------------------------------------------------------------------------------


def _chinese_feed(selector):
    html = ('<html><body><ul><li><a href="/system/2026/12/29/030211226.shtml">辽河油田复合吞吐技术试验成功</a>'
            '<span>2026-12-29</span></li><li><a href="/about/">新闻中心</a></li></ul></body></html>')
    source = {"id": 1, "listing_selector": "li", "article_link_selector": selector} if selector else {"id": 1}
    return request_parser.extract_candidate_links(source, "https://news.example/kj/", html.encode(), limit=5)


def test_short_title_in_characters_is_kept_without_the_date_beside_it():
    [candidate] = _chinese_feed('a[href*="/system/20"]')
    assert candidate.title == "辽河油田复合吞吐技术试验成功"
    assert candidate.published_at == datetime(2026, 12, 29, tzinfo=timezone.utc)


def test_menu_in_characters_does_not_become_an_article_without_a_selector():
    assert all("新闻中心" not in candidate.title for candidate in _chinese_feed(None))


def test_title_in_another_column_of_the_card_is_found_for_a_read_more_link():
    def card(slug, title):
        return (f'<li><div><div><div><h3>{title}</h3></div><div><div><div><div><p><a href="/researches/{slug}/">Читать далее</a>'
                "</p></div></div></div></div></div></div></li>")
    html = f"<html><body><ul>{card('cod', 'Развитие ЦОД как вызов для энергетики')}{card('les', 'Декарбонизация магистральной логистики')}</ul></body></html>"
    found = request_parser.extract_candidate_links({"id": 1, "article_link_selector": 'a[href*="/researches/"]'},
                                                   "https://school.example/research/", html.encode(), limit=5)
    assert [item.title for item in found] == ["Развитие ЦОД как вызов для энергетики", "Декарбонизация магистральной логистики"]


# --- полный текст в ленте RSS -------------------------------------------------------------------

LONG = (TEXT * 3).strip()


def _entry(summary, full):
    encoded = f"<content:encoded><![CDATA[{full}]]></content:encoded>" if full else ""
    return rss_parser.extract_articles_from_feed(
        {"id": 1, "category": "Международные"},
        f"""<?xml version="1.0"?><rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel>
        <title>Издание</title><item><title>Operators Post More Oil per Foot in the Basin</title><link>https://x.example/a</link>
        <description>{summary}</description>{encoded}</item></channel></rss>""".encode(), None)[0][0]["raw_text"]


def test_full_text_of_the_feed_wins_over_the_teaser():
    assert _entry("Short teaser of the story.", f"<p>{LONG}</p>") == LONG


def test_feed_without_full_text_keeps_the_teaser():
    """Начало статьи вместо всей хуже анонса: с анонсом полный текст ещё добирается со страницы."""
    assert _entry("Short teaser of the story.", "") == "Short teaser of the story."
    assert _entry("Short teaser of the story.", "<p>" + "The beginning of the story. " * 25 + "</p>") == "Short teaser of the story."


def test_noise_is_judged_by_the_teaser_as_before(monkeypatch):
    judged = []
    monkeypatch.setattr(rss_parser, "should_keep_article", lambda title, text, source: judged.append(text) or
                        SimpleNamespace(keep=True, matched_noise=[]))
    _entry("Short teaser of the story.", LONG)
    assert judged == ["Short teaser of the story."]


def test_footer_added_by_the_blog_engine_is_not_a_part_of_the_text():
    full = f"<p>{LONG}</p><p>The post <a href='x'>Operators Post More Oil</a> appeared first on <a href='y'>Basin Magazine</a>.</p>"
    assert _entry("Short teaser.", full) == LONG


# --- текст у службы сайта -----------------------------------------------------------------------


def test_only_the_news_page_of_that_site_is_asked_from_its_service():
    news = "https://www.qatarenergy.qa/en/MediaCenter/Pages/newsdetails.aspx?ItemId=3933"
    assert page_data.data_url(news).endswith("/GetNewsDetails/1033/3933")
    for other in ("https://www.qatarenergy.qa/en/MediaCenter/Pages/news.aspx", news.replace("3933", "1/../x"),
                  news.replace("qatarenergy.qa", "qatarenergy.qa.evil.example"), "https://journal.example/a", None):
        assert page_data.data_url(other) is None


@pytest.mark.parametrize("answer", [b"", b"<html>login</html>", b"[]", b'{"Title": null, "Description": null}'])
def test_broken_answer_of_the_service_is_an_empty_article(answer):
    candidate = request_parser.CandidateLink("https://www.qatarenergy.qa/en/x/newsdetails.aspx?ItemId=5", "Заголовок новости из ленты", 1)
    got = request_parser.article_from_page(candidate, {"id": 1}, answer, None)
    assert (got.article, got.failure) == (None, verdicts.TOO_SHORT)


def test_title_of_the_service_cannot_break_out_of_the_page():
    page = page_data.as_page(json.dumps({"Title": '"><script>x</script>', "Description": "<p>текст</p>"}))
    assert b"<script>" not in page


# --- регион «mac»: сервер за страницами не ходит ------------------------------------------------


def test_server_collecting_passes_mac_sources_by(monkeypatch):
    ours = {"id": 2, "name": "Сайт", "parse_strategy": "request", "network_region": "auto", "enabled": True}
    monkeypatch.setattr(repository, "get_enabled_sources", lambda: [MAC, ours])
    asked = []
    monkeypatch.setattr(request_parser, "parse_source", lambda source, max_age: asked.append(source["id"]) or
                        {"added": 0, "attempted": 0, "skipped_old": 0, "skipped_irrelevant": 0})
    rss_parser.parse_all(workers=1)
    assert asked == [2]


def test_diagnostics_does_not_open_the_closed_site(monkeypatch):
    monkeypatch.setattr(source_diagnostics, "probe_url", lambda *args, **kwargs: pytest.fail("сервер пошёл на закрытый сайт"))
    assert source_diagnostics.diagnose_source(MAC)["verdict"] == "collected_on_mac"


def test_full_text_of_mac_articles_is_not_fetched_by_the_server(isolated_db):
    for region in ("mac", "external", "auto"):
        source_id = add_source(f"Источник {region}", network_region=region)
        sql("INSERT INTO articles (source_id, title, url, url_key, raw_text, full_text_status) VALUES (%s, %s, %s, %s, 'анонс', NULL)",
            (source_id, f"Статья {region}", f"https://x.example/{region}", f"x.example/{region}"))
    assert [row["title"] for row in repository.get_articles_needing_full_text(limit=10)] == ["Статья auto"]


def test_scrape_button_says_who_brings_the_pages(admin):  # noqa: F811
    source_id = add_source()
    response = admin.post(f"/api/sources/{source_id}/scrape?background=true")
    assert response.status_code == 409 and "«Добор новостей»" in response.json()["detail"]


# --- сторож источников --------------------------------------------------------------------------


def _mac_feed(**changes):
    return {"listing": "ok", "status": 200, "candidates": 15, "known": 12, "skipped": 0,
            "checked_at": NOW - timedelta(hours=5), **changes}


@pytest.mark.parametrize("feed, verdict, reason", [
    (None, None, "ленту ещё не открывали"),
    (_mac_feed(), source_watch.OK, ""),
    (_mac_feed(listing="empty", candidates=0, known=0), source_watch.FEED_EMPTY, "на странице нет статей"),
    (_mac_feed(listing="refused", status=403), source_watch.FEED_FAILED, "сайт отказал, код 403"),
    (_mac_feed(listing="no_answer", status=None), source_watch.FEED_FAILED, "сайт не открылся"),
    (_mac_feed(checked_at=NOW - timedelta(days=3)), source_watch.OK, ""),
    (_mac_feed(checked_at=NOW - timedelta(days=4)), source_watch.FEED_FAILED, "ленту не открывали 4 дн."),
])
def test_watch_judges_mac_sources_by_the_last_pass(monkeypatch, feed, verdict, reason):
    monkeypatch.setattr(source_diagnostics, "diagnose_source", lambda *args, **kwargs: pytest.fail("сервер пошёл на закрытый сайт"))
    path, check = source_watch.check_feed(MAC, [], feed, NOW)
    assert (path, check.verdict, check.reason) == ("Mac", verdict, reason)


def test_watch_sees_that_everything_on_the_mac_feed_is_known():
    """Отсеянная статья тоже разобрана: на тихой ленте из-за неё одной тревога была бы ложной."""
    assert source_watch.check_mac_feed(_mac_feed(known=15), NOW).all_known
    assert source_watch.check_mac_feed(_mac_feed(known=14, skipped=1), NOW).all_known
    assert not source_watch.check_mac_feed(_mac_feed(), NOW).all_known


def test_watch_does_not_measure_article_pages_of_mac_sources():
    feed = source_watch.check_mac_feed(_mac_feed(), NOW)
    assert source_watch.second_step_measure(MAC, "Mac", feed, {"passports": {}, "candidates": {}, "nl": {}}) is None


# --- реестр -------------------------------------------------------------------------------------


def test_every_mac_source_is_a_plain_page():
    """Программа на Mac носит только страницы: у источника с браузером или RSS ядро ленту не попросит."""
    mac = {name: fields for name, fields in source_overrides.SOURCE_OVERRIDES.items() if network_policy.collected_on_mac(fields)}
    assert mac and all(fields["parse_strategy"] == "request" and fields["listing_url"].startswith("https://") for fields in mac.values())


def test_repair_of_bodies_leaves_closed_sources_alone(isolated_db):
    for region in ("mac", "external", "auto"):
        source_id = add_source(f"Источник {region}", network_region=region)
        sql("INSERT INTO articles (source_id, title, url, url_key, raw_text, full_text_status) VALUES (%s, %s, %s, %s, 'анонс', 'failed')",
            (source_id, f"Статья {region}", f"https://x.example/{region}", f"x.example/{region}"))
    found = body_repair.candidate_articles(source_id=None, days=7, statuses=["failed"])
    assert [row["title"] for row in found] == ["Статья auto"]
