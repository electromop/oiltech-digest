"""Сбор с Mac: программа приносит страницы, а решает и разбирает ядро. Что ядро просит, что принимает, когда зовёт
снова и когда останавливает проход."""

from __future__ import annotations

from datetime import timedelta
import json

import pytest

from oiltech_digest import mac_collector
from oiltech_digest.db import mac_collector_store as store
from tests.mac_collector_support import (FIRST, SECOND, SITE, add_source, age_feeds, feed, program, sql, story)


@pytest.fixture()
def mac(isolated_db):
    return program()


def _collect(mac, source_id, *articles, manual=False):
    plan = mac.plan(manual)
    wanted = mac.listing(plan["pass_id"], source_id, feed(*articles)).json()["articles"]
    outcomes = [mac.article(plan["pass_id"], source_id, item["url"], story(title)).json()["outcome"]
                for item, title in zip(wanted, [title for _, title, _ in articles])]
    return wanted, outcomes, mac.finish(plan["pass_id"]).json()


def test_new_articles_of_the_feed_are_parsed_and_stored_by_the_core(mac):
    source_id = add_source()

    wanted, outcomes, total = _collect(mac, source_id, SECOND, FIRST)

    assert [item["url"] for item in wanted] == [f"{SITE}/second-well", f"{SITE}/first-well"]
    assert outcomes == ["added", "added"] and total["added"] == 2
    rows = sql("SELECT url, title, published_at::date::text, length(raw_text) > 500, selector FROM articles ORDER BY id")
    assert rows == [(f"{SITE}/second-well", SECOND[1], "2026-12-29", True, "otbor"),
                    (f"{SITE}/first-well", FIRST[1], "2026-12-28", True, "otbor")]


def test_known_articles_are_not_asked_again(mac):
    source_id = add_source()
    _collect(mac, source_id, FIRST)
    age_feeds(hours=21)

    wanted, _, total = _collect(mac, source_id, SECOND, FIRST)

    assert [item["url"] for item in wanted] == [f"{SITE}/second-well"] and total == {"added": 1, "feeds": 1, "failed": 0}
    assert sql("SELECT candidates, known FROM mac_collector_feeds ORDER BY pass_id DESC LIMIT 1") == [(2, 1)]


def test_only_enabled_mac_sources_are_planned(mac):
    wanted = add_source("Открытый")
    add_source("Выключен", enabled=False)
    add_source("Архив", enabled=False, archived_at="2026-12-01")
    add_source("Сервер", network_region="auto")
    add_source("Голландия", network_region="external")
    add_source("Лента RSS", parse_strategy="rss")

    plan = mac.plan()

    assert [source["id"] for source in plan["sources"]] == [wanted]
    assert plan["user_agent"] == "OilTechDigest/1.0" and plan["sources"][0]["url"] == f"{SITE}/latest"


def test_article_the_core_did_not_ask_for_is_refused(mac):
    """Украденным ключом чужую страницу в ленту не положить: адрес должен быть из ленты этого прохода."""
    source_id = add_source()
    plan = mac.plan()
    mac.listing(plan["pass_id"], source_id, feed(FIRST))

    refused = mac.article(plan["pass_id"], source_id, f"{SITE}/injected", story("Injected Story About the Oil Market"))

    assert refused.status_code == 409 and sql("SELECT count(*) FROM articles") == [(0,)]


def test_links_to_another_site_are_not_asked(mac):
    source_id = add_source()
    plan = mac.plan()
    foreign = feed(FIRST).replace("</body>", '<div class="card"><a href="https://evil.example/x">A Foreign Story About '
                                             'Oil and Gas</a></div></body>')

    answer = mac.listing(plan["pass_id"], source_id, foreign).json()

    assert [item["url"] for item in answer["articles"]] == [f"{SITE}/first-well"]


def test_the_same_article_is_taken_once(mac):
    source_id = add_source()
    plan = mac.plan()
    [item] = mac.listing(plan["pass_id"], source_id, feed(FIRST)).json()["articles"]
    page = story(FIRST[1])

    assert mac.article(plan["pass_id"], source_id, item["url"], page).json()["outcome"] == "added"
    assert mac.article(plan["pass_id"], source_id, item["url"], page).status_code == 409
    assert mac.listing(plan["pass_id"], source_id, feed(SECOND)).status_code == 409


def test_refusal_stops_the_site_but_not_the_others(mac):
    first, second = add_source("Журнал: новости"), add_source("Журнал: бурение", path="/drilling")
    other = add_source("Компания", site="https://company.example")
    plan = mac.plan()

    answer = mac.listing(plan["pass_id"], first, "<html>Request blocked</html>", status=403).json()
    mac.listing(plan["pass_id"], other, feed(FIRST, site="https://company.example"))

    assert answer == {"articles": [], "stop": True, "trouble": "сайт отказал, код 403"}
    rows = sql("SELECT source_id, listing, status FROM mac_collector_feeds ORDER BY source_id")
    assert rows == [(first, "refused", 403), (second, "refused", 403), (other, "ok", 200)]


def test_missing_page_of_one_section_does_not_stop_the_site(mac):
    first = add_source("Журнал: новости")
    add_source("Журнал: бурение", path="/drilling")
    plan = mac.plan()

    assert mac.listing(plan["pass_id"], first, "<html>Not found</html>", status=404).json()["stop"] is False
    assert sql("SELECT listing FROM mac_collector_feeds") == [("http_error",)]


@pytest.mark.parametrize("status, html, again", [
    (200, feed(FIRST), False),                       # собрано: следующий раз завтра
    (403, "<html>Request blocked</html>", False),    # сайт отказал: стучаться каждый час незачем
    (None, None, True),                              # ответа нет, VPN выключен: через час снова
])
def test_next_automatic_pass(mac, status, html, again):
    source_id = add_source()
    plan = mac.plan()
    mac.listing(plan["pass_id"], source_id, html, status=status)
    mac.finish(plan["pass_id"])
    age_feeds(hours=1)

    assert mac.plan()["due"] is again
    age_feeds(hours=20)
    sql("UPDATE mac_collector_passes SET finished_at = now()")
    assert mac.plan()["due"] is True


def test_button_goes_at_any_time_but_not_twice_in_a_row(mac):
    source_id = add_source()
    _collect(mac, source_id, FIRST, manual=True)

    early = mac.plan(manual=True)
    assert (early["due"], early["reason"]) == (False, "Все ленты уже собраны") and early["next_at"]
    age_feeds(hours=1)
    assert mac.plan(manual=True)["due"] is True


def test_button_repeats_at_once_after_a_failure(mac):
    source_id = add_source()
    plan = mac.plan(manual=True)
    mac.listing(plan["pass_id"], source_id, "<html>blocked</html>", status=403)
    mac.finish(plan["pass_id"])

    assert mac.plan(manual=True)["due"] is True


def test_two_passes_do_not_run_together_and_a_broken_one_is_closed(mac):
    add_source()
    first = mac.plan()
    assert mac.plan(manual=True)["reason"] == "Сбор уже идёт"

    sql("UPDATE mac_collector_passes SET touched_at = now() - interval '16 minutes'")
    second = mac.plan(manual=True)

    assert second["due"] is True and second["pass_id"] != first["pass_id"]
    assert mac.finish(first["pass_id"]).status_code == 409


def test_switching_off_stops_the_pass_that_is_going(mac):
    source_id = add_source()
    plan = mac.plan()
    store.set_paused(True)

    refused = mac.listing(plan["pass_id"], source_id, feed(FIRST))

    assert (refused.status_code, refused.json()["detail"]) == (409, "Сбор с Mac выключен на экране «Источники»")
    assert mac.finish(plan["pass_id"]).status_code == 200


def test_daily_limit_holds_when_all_the_feeds_are_taken_before_the_articles(mac, monkeypatch):
    """Так пойдёт не программа, а чужой запрос с украденным ключом: каждая принятая статья стоит денег."""
    monkeypatch.setattr(mac_collector, "DAY_LIMIT", 1)
    first, second = add_source("Новости"), add_source("Бурение", path="/drilling")
    plan = mac.plan()
    asked = [(source_id, item, mac.listing(plan["pass_id"], source_id, feed(item)).json()["articles"][0]["url"])
             for source_id, item in ((first, FIRST), (second, SECOND))]

    codes = [mac.article(plan["pass_id"], source_id, url, story(item[1])).status_code for source_id, item, url in asked]

    assert codes == [200, 429] and sql("SELECT count(*) FROM articles") == [(1,)]


def test_daily_limit_of_articles_holds_through_the_key(mac, monkeypatch):
    monkeypatch.setattr(mac_collector, "DAY_LIMIT", 1)
    source_id = add_source()

    wanted, outcomes, _ = _collect(mac, source_id, SECOND, FIRST)

    assert [item["url"] for item in wanted] == [f"{SITE}/second-well"] and outcomes == ["added"]


def test_article_page_that_did_not_open_is_asked_next_time(mac):
    source_id = add_source()
    plan = mac.plan()
    [item] = mac.listing(plan["pass_id"], source_id, feed(FIRST)).json()["articles"]

    answer = mac.article(plan["pass_id"], source_id, item["url"], None, status=None).json()
    mac.finish(plan["pass_id"])
    age_feeds(hours=21)

    assert answer == {"outcome": "fetch_failed", "article": None, "stop": True}
    again = mac.plan()
    assert mac.listing(again["pass_id"], source_id, feed(FIRST)).json()["articles"] == [item]


def test_collect_since_holds_for_pages_from_the_mac(mac):
    source_id = add_source(collect_since="2026-12-29")
    plan = mac.plan()

    answer = mac.listing(plan["pass_id"], source_id, feed(SECOND, FIRST)).json()

    assert [item["url"] for item in answer["articles"]] == [f"{SITE}/second-well"]
    assert sql("SELECT skipped FROM mac_collector_feeds") == [(1,)]


def test_paused_collecting_plans_nothing(mac):
    add_source()
    assert store.set_paused(True)
    assert mac.plan(manual=True)["reason"] == "Сбор с Mac выключен на экране «Источники»"
    assert store.set_paused(False)
    assert mac.plan()["due"] is True


def test_news_drawn_by_a_script_is_asked_from_the_service_of_the_site(mac):
    site = "https://www.qatarenergy.qa"
    source_id = add_source("QatarEnergy", site=site)
    plan = mac.plan()
    path = "/en/MediaCenter/Pages/newsdetails.aspx?ItemId=77"
    title = "QatarEnergy Signs a Long-Term Supply Agreement for LNG"

    [item] = mac.listing(plan["pass_id"], source_id, feed((path, title, "22 December 2026"), site=site)).json()["articles"]
    data = {"Title": title, "Description": f"<p>DOHA. {title}. " + "The parties agreed on deliveries of LNG. " * 12 + "</p>",
            "PublicationDate": {"RFCDateTime": "22 December 2026"}}
    answer = mac.article(plan["pass_id"], source_id, item["url"], json.dumps(data))

    assert item == {"url": site + path, "fetch": f"{site}/_vti_bin/QPInternetService.svc/GetNewsDetails/1033/77"}
    assert answer.json()["outcome"] == "added"
    [(url, stored, day, text)] = sql("SELECT url, title, published_at::date::text, raw_text FROM articles")
    assert (url, stored, day) == (site + path, title, "2026-12-22") and "deliveries of LNG" in text


def test_pass_every_leaves_a_margin_to_a_day():
    """Ровно сутки сдвигали бы сбор всё позже: включили Mac на полчаса раньше вчерашнего, и проход ждал бы ещё час."""
    assert timedelta(hours=12) < mac_collector.PASS_EVERY < timedelta(hours=24)
