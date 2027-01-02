"""Что видно о сборе с Mac: окно программы и блок «Сбор с Mac» экрана «Источники»."""

from __future__ import annotations

import pytest

from oiltech_digest import mac_collector
from tests.industry_events_support import admin, clock  # noqa: F401: фикстуры
from tests.mac_collector_support import (FIRST, SECOND, SITE, Program, add_source, age_feeds, feed, owner,  # noqa: F401
                                         parse_here, sql, story)

OTHER = "https://www.company.example"


@pytest.fixture()
def mac(owner):
    return Program(owner.post("/api/mac-collector/key").json()["key"])


def _window(mac):
    return mac.client.get("/api/mac-collector/status").json()


def _collect(mac, pages, manual=True):
    """Проход: лента каждого источника и все её новые статьи. `pages`: источник → статьи ленты или код отказа."""
    plan = mac.plan(manual)
    for source_id, got in pages.items():
        if isinstance(got, int):
            mac.listing(plan["pass_id"], source_id, "<html>Request blocked</html>", status=got)
            continue
        for item in mac.listing(plan["pass_id"], source_id, feed(*got)).json()["articles"]:
            title = next(title for path, title, _ in got if item["url"].endswith(path))
            mac.article(plan["pass_id"], source_id, item["url"], story(title))
    return mac.finish(plan["pass_id"]).json()


def _decide(url, decision, title_ru=None):
    [(article_id,)] = sql("SELECT id FROM articles WHERE url = %s", (url,))
    sql("INSERT INTO signals (signal_key, title, theme, origin, origin_article_id, selector, otbor_decision) "
        "VALUES (%s, 'x', 'x', 'feed', %s, 'otbor', %s)", (url, article_id, decision))
    if title_ru:
        sql("INSERT INTO article_cards (article_id, title_ru) VALUES (%s, %s)", (article_id, title_ru))


def test_feeds_are_shown_as_sites(mac):
    news, drilling = add_source("Журнал"), add_source("Журнал \u2014 Бурение", path="/drilling")
    company = add_source("Компания", site=OTHER)
    _collect(mac, {news: [FIRST], drilling: [SECOND], company: 403})

    assert _window(mac)["sites"] == [
        {"host": "journal.example", "feeds": 2, "added": 2, "trouble": None, "seen": True},
        {"host": "company.example", "feeds": 1, "added": 0, "trouble": "сайт отказал, код 403", "seen": True}]


def test_site_that_opened_in_part_says_how_many_feeds_did_not(mac):
    news, drilling = add_source("Журнал"), add_source("Журнал \u2014 Бурение", path="/drilling")
    _collect(mac, {news: [FIRST], drilling: 404})

    [site] = _window(mac)["sites"]

    assert (site["added"], site["trouble"]) == (1, "1 из 2 лент не открылись")


def test_site_whose_articles_did_not_open_is_not_a_quiet_one(mac):
    source_id = add_source()
    plan = mac.plan()
    [item] = mac.listing(plan["pass_id"], source_id, feed(FIRST)).json()["articles"]
    mac.article(plan["pass_id"], source_id, item["url"], "<html>Subscribe</html>", status=403)

    assert _window(mac)["sites"][0]["trouble"] == "новые статьи не открылись"


def test_pass_that_is_going_is_not_shown_as_finished(mac):
    """Служба начала сбор сама, и человек открыл окно: «Нового нет» было бы неправдой."""
    add_source()
    plan = mac.plan()
    assert _window(mac)["last"]["running"] is True
    mac.finish(plan["pass_id"])
    assert _window(mac)["last"]["running"] is False
    mac.plan(manual=True)
    sql("UPDATE mac_collector_passes SET touched_at = now() - interval '4 minutes'")
    assert _window(mac)["last"]["running"] is False


def test_site_the_program_has_not_visited_yet(mac):
    add_source()
    assert _window(mac)["sites"] == [{"host": "journal.example", "feeds": 1, "added": 0, "trouble": None, "seen": False}]


def test_count_of_the_site_is_for_the_last_pass_only(mac):
    source_id, other = add_source(), add_source("Компания", site=OTHER)
    _collect(mac, {source_id: [FIRST], other: []})
    age_feeds(hours=1)
    plan = mac.plan(manual=True)
    mac.listing(plan["pass_id"], other, feed())
    mac.finish(plan["pass_id"])

    window = _window(mac)

    assert window["last"]["added"] == 0 and [site["added"] for site in window["sites"]] == [0, 0]


def test_brought_articles_show_what_became_of_them(mac):
    source_id = add_source("Журнал \u2014 Бурение")
    third = ("/third-well", "Contractor Opens a Training Centre for the Drilling Crews", "December 27, 2026")
    _collect(mac, {source_id: [SECOND, FIRST, third]})
    _decide(f"{SITE}/second-well", "accept", "Сервисная компания испытала новый скважинный прибор")
    _decide(f"{SITE}/first-well", "reject")

    shown = {item["url"]: (item["title"], item["source"], item["published_at"][:10], item["state"])
             for item in _window(mac)["articles"]}

    assert shown == {
        f"{SITE}/second-well": ("Сервисная компания испытала новый скважинный прибор", "Журнал, бурение", "2026-12-29", "feed"),
        f"{SITE}/first-well": (FIRST[1], "Журнал, бурение", "2026-12-28", "out"),
        f"{SITE}/third-well": (third[1], "Журнал, бурение", "2026-12-27", "waiting")}


def test_articles_collected_before_the_program_are_not_its_work(mac):
    source_id = add_source()
    sql("INSERT INTO articles (source_id, title, url, collected_at) VALUES (%s, 'Старая', %s, now() - interval '30 days')",
        (source_id, f"{SITE}/old"))
    assert _window(mac)["articles"] == []
    _collect(mac, {source_id: [FIRST]})

    assert [item["url"] for item in _window(mac)["articles"]] == [f"{SITE}/first-well"]


def test_accepted_article_comes_back_to_the_window_at_once(mac):
    source_id = add_source("Журнал \u2014 Бурение")
    plan = mac.plan()
    [item] = mac.listing(plan["pass_id"], source_id, feed(FIRST)).json()["articles"]

    got = mac.article(plan["pass_id"], source_id, item["url"], story(FIRST[1])).json()["article"]

    assert (got["title"], got["source"], got["state"]) == (FIRST[1], "Журнал, бурение", "waiting")
    assert got["url"] == item["url"] and got["published_at"].startswith("2026-12-28") and got["collected_at"]


@pytest.mark.parametrize("stored, shown", [
    ("JPT \u2014 Бурение", "JPT, бурение"), ("JPT \u2014 R&D и инновации", "JPT, R&D и инновации"),
    ("JPT: The Way Ahead", "JPT: The Way Ahead"), ("QatarEnergy", "QatarEnergy")])
def test_feed_name_for_a_reader(mac, stored, shown):
    add_source(stored)
    assert mac.plan()["sources"][0]["name"] == shown


def test_window_tells_the_last_pass_and_the_next_time(mac):
    source_id = add_source()
    _collect(mac, {source_id: [FIRST]})

    window = _window(mac)

    assert window["paused"] is False and window["next_at"] > window["last"]["started_at"] and window["last"]["added"] == 1


def test_screen_shows_the_same_and_the_key_without_the_key(owner, mac):
    source_id = add_source()
    _collect(mac, {source_id: [FIRST]})

    seen, window = owner.get("/api/mac-collector/overview").json(), _window(mac)

    assert {name: seen[name] for name in ("last", "sites", "articles")} == {name: window[name] for name in ("last", "sites", "articles")}
    assert set(seen["key"]) == {"paused_at", "last_seen_at"} and seen["key"]["last_seen_at"]


def test_silence_is_counted_from_the_last_open_feed_or_from_the_key(owner, mac):
    """Первый же неудачный проход не повод писать «больше трёх дней»: программу поставили только что."""
    source_id = add_source()
    stale = lambda: owner.get("/api/mac-collector/overview").json()["stale"]  # noqa: E731
    _collect(mac, {source_id: 403})
    assert stale() is False
    sql("UPDATE mac_collector_keys SET issued_at = now() - interval '4 days'")
    assert stale() is True
    _collect(mac, {source_id: [FIRST]})
    assert stale() is False
    age_feeds(hours=24 * mac_collector.STALE_DAYS + 1)
    assert stale() is True


def test_a_try_without_vpn_does_not_cancel_yesterdays_collect(owner, mac):
    """Вчера всё собралось, сегодня нажали кнопку без VPN: новостей нет день, а не «больше трёх дней»."""
    source_id = add_source()
    _collect(mac, {source_id: [FIRST]})
    sql("UPDATE mac_collector_keys SET issued_at = now() - interval '10 days'")
    age_feeds(hours=24)
    mac.listing(mac.plan(manual=True)["pass_id"], source_id, status=None)

    shown = owner.get("/api/mac-collector/overview").json()
    assert shown["sites"][0]["trouble"] == "сайт не открылся"
    assert shown["stale"] is False
