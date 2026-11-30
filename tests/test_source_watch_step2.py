"""Второй шаг сторожа вёрстки: каждая известная поломка извлечения видна сразу, а редизайн без поломки не тревожит.

Поломки взяты из истории проекта: OPEC (заголовок «Press Releases» у всех релизов), Eni (текст виджета чат-бота на
каждой странице), Pipeline & Gas Journal (одна дата у всех статей), Jereh (соседние новости в конце текста), АНГИ
(лента без селектора берёт меньше половины новостей), Automation.com и Sinopec (у всех статей текст начинается с меню,
замер 30.11), селектор блока ленты, который после редизайна ничего не находит (сбор тогда берёт всю страницу).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import re

from oiltech_digest import source_watch_pages as pages
from oiltech_digest import source_watch_passport as passport
from oiltech_digest import source_watch_rules as rules
from oiltech_digest.ingestion import http_client, normalize, request_parser, telegram_parser

NOW = datetime(2026, 11, 30, 4, 30, tzinfo=timezone.utc)  # 07:30 МСК
SITE = "https://site.example"
LISTING = {"id": 7, "name": "Лента", "parse_strategy": "request", "listing_url": f"{SITE}/news",
           "url": SITE, "network_region": "auto"}

PARAGRAPH = ("The operator confirmed that the subsea compression system entered service after a six month "
             "commissioning campaign, raising recovery from the field and cutting the energy use of the platform. ")


def _history(count=12):
    return [f"{SITE}/news/2026/11/{day:02d}/field-update-number-{day}" for day in range(1, count + 1)]


def _listing_html(featured: list[str], news: list[str], menu: list[str] = ()) -> bytes:
    def anchors(urls):
        return "".join(f'<div class="item"><a href="{url}">{_title_of(url)}</a></div>' for url in urls)

    return (f'<html><body><header class="site-header"><nav class="main-nav">{anchors(menu)}</nav></header>'
            f'<main><div class="featured">{anchors(featured)}</div><div class="news-list">{anchors(news)}</div>'
            f'</main><footer class="footer"><a href="{SITE}/privacy">Privacy policy</a></footer></body></html>'
            ).encode()


def _title_of(url: str) -> str:
    slug = url.rstrip("/").rsplit("/", 1)[-1].replace("-", " ")
    return f"Operator reports {slug} for the quarter"


def _article_html(title: str, published: str, body: str, *, wrapper: str = "post") -> bytes:
    return (f'<html><head><meta property="og:title" content="{title}">'
            f'<meta property="article:published_time" content="{published}"></head><body>'
            f'<header class="top"><nav class="menu"><a href="/">Home</a></nav></header>'
            f'<article class="{wrapper}"><h1>{title}</h1><div class="{wrapper}-body"><p>{body}</p></div></article>'
            f'<footer class="foot">Site</footer></body></html>').encode()


# --- шаблон адреса статей ------------------------------------------------------------------------------------------

def test_template_learns_sections_dates_and_slugs():
    """OilCapital: дата в адресе стоит сегментом, у нескольких статей одного дня она одинаковая, но это не раздел."""
    history = [f"https://oilcapital.example/news/2026-11-{day:02d}/topic-{n}-{day}" for day in (25, 26, 27)
               for n in range(4)]
    templates = rules.derive_templates(history)
    assert rules.describe_template(templates[0]) == "oilcapital.example/news/{дата}/{слаг}"
    assert rules.matches(templates, "https://www.oilcapital.example/news/2026-11-30/opec-quotas-2027-5745023")
    assert not rules.matches(templates, "https://oilcapital.example/about/company")
    assert rules.coverage(templates, history) == 1.0


def test_issue_segment_with_a_year_is_not_a_section():
    """Petroleum Economist: «november-2026» в адресе это номер выпуска, следующий выпуск тоже статьи."""
    history = [f"https://pe.example/magazine/2026/{issue}-2026/{section}/article-title-{n}"
               for issue in ("october", "november") for section in ("lng", "oil") for n in range(3)]
    templates = rules.derive_templates(history)
    assert rules.matches(templates, "https://pe.example/magazine/2026/december-2026/lng/new-article-title")


def test_too_few_or_scattered_urls_give_no_usable_template():
    assert rules.derive_templates([f"{SITE}/a"]) == []
    scattered = [f"{SITE}/{name}" for name in ("about", "contacts/office", "media/news/x-1", "careers/apply/now/1")]
    assert rules.coverage(rules.derive_templates(scattered), scattered) < passport.TEMPLATE_COVERAGE


# --- каркас страницы -----------------------------------------------------------------------------------------------

def test_skeleton_ignores_text_counts_and_generated_classes():
    day_one = _listing_html([], _history(3))
    day_two = _listing_html([], _history(9)).replace(b'class="news-list"', b'class="news-list css-1x2y3z"')
    assert rules.similarity(rules.skeleton(day_one), rules.skeleton(day_two)) == 1.0
    redesign = (b'<html><body><div class="shell"><section class="feed-grid"><article class="card"><a href="/x">'
                b'Title of the news item here</a></article></section></div></body></html>')
    assert rules.similarity(rules.skeleton(day_one), rules.skeleton(redesign)) < rules.LAYOUT_SIMILARITY


# --- сверка контрольной статьи -------------------------------------------------------------------------------------

def _fresh(title="Subsea compression reaches first gas", day="2026-11-10", text=PARAGRAPH * 5, checks=None):
    return {"status": "ok", "title": title, "published_at": f"{day}T08:00:00+00:00", "head": rules.head(text),
            "chars": len(text), "checks": checks or ["title", "date", "text"]}


def test_control_differences_name_what_drifted():
    etalon = _fresh()
    assert rules.control_differences(etalon, _fresh()) == []
    differences = rules.control_differences(etalon, _fresh(title="Press Releases", day="2025-10-01",
                                                            text="Cookie settings " * 40 + PARAGRAPH * 20))
    assert differences[0] == "заголовок «Press Releases» вместо «Subsea compression reaches first gas»"
    assert differences[1] == "дата 01.10.2025 вместо 10.11.2026"
    assert differences[2].startswith("текст начинается иначе: «cookie settings")
    assert differences[3].startswith("текст длиннее вдвое")
    # RSS: заголовок и дату даёт лента, страница сверяется только текстом.
    assert rules.control_differences(etalon, _fresh(title="", day="2020-01-01", checks=["text"])) == []


def test_cross_signs_without_etalon():
    """Дата сверяется с датами статей в базе: эталон, снятый со сломанной даты, признак бы погасил."""
    pairs = [({**_fresh(title=f"Title {n}"), "stored_published_at": f"2026-11-{10 + n}T08:00:00+00:00"},
              _fresh(title="Press Releases", day="2025-10-01", text=f"Article {n} " + PARAGRAPH)) for n in range(3)]
    signs = rules.cross_signs(pairs)
    assert [kind for kind, _ in signs] == ["title", "date"]
    assert signs[1][1] == "одна дата 01.10.2025 у 3 разных статей"
    same_day_in_base = [({**stored, "stored_published_at": "2026-11-10T08:00:00+00:00"}, fresh)
                        for stored, fresh in pairs]
    assert [kind for kind, _ in rules.cross_signs(same_day_in_base)] == ["title"]
    widget = [(_fresh(title=f"Title {n}"), _fresh(title=f"Title {n}", text="Chat with our assistant " * 30))
              for n in range(2)]
    assert [kind for kind, _ in rules.cross_signs(widget)] == ["text"]


def test_shared_head_needs_three_of_the_latest():
    menu = "Explore ISA explore international society of automation " * 8
    texts = [menu + f"article {n} " + PARAGRAPH for n in range(3)] + [f"Own article {n} " + PARAGRAPH * 3
                                                                       for n in range(3)]
    count, sample = rules.shared_head(texts)
    assert count == 3 and sample.startswith("explore isa explore")
    assert rules.shared_head(texts[2:]) is None
    assert rules.shared_head(["short"] * 6) is None


def test_extraction_version_is_a_stable_fingerprint():
    assert rules.extraction_version() == rules.extraction_version()
    assert re.fullmatch(r"[0-9a-f]{12}", rules.extraction_version())


# --- опора без селекторов ------------------------------------------------------------------------------------------

def _measure_listing(monkeypatch, source, html):
    monkeypatch.setattr(http_client, "fetch", lambda url, timeout=0: html)
    return pages.measure(source, {"listing": True, "articles": []})["listing"]


def test_reference_finds_fresh_articles_the_selector_misses(monkeypatch):
    """АНГИ и OilCapital: свежие статьи на странице есть, а способ сбора их не берёт. Ссылки меню над лентой опора не
    считает (без этого фильтра 14 источников из 60 тревожили бы зря)."""
    history = _history()
    known = {normalize.url_key(url) for url in history}
    fresh = [f"{SITE}/news/2026/11/29/drilling-contract-awarded", f"{SITE}/news/2026/11/28/second-train-started"]
    menu = [f"{SITE}/news/2026/11/30/pinned-menu-story", f"{SITE}/about/company-profile"]
    html = _listing_html(featured=[], news=fresh + history[:6], menu=menu)
    stale = {**LISTING, "article_link_selector": "div.news-list div.item:nth-child(n+3) a"}
    findings, details = passport.judge_listing(_measure_listing(monkeypatch, stale, html), history, known)
    assert (details["fresh"], details["missed"]) == (2, 2)
    assert [finding.verdict for finding in findings] == [passport.FEED_MISSES]
    assert findings[0].reason.startswith("свежих статей на странице, которых способ сбора не берёт: 2, например")

    working = {**LISTING, "article_link_selector": "div.news-list a"}
    findings, details = passport.judge_listing(_measure_listing(monkeypatch, working, html), history, known)
    assert (findings, details["missed"]) == ([], 0)
    # Чего опора не видит: свежая статья под блоком уже собранных («главное»). Тревоги нет: лучше пропуск, чем
    # ложная тревога у частой ленты, где предфильтр отсеивает свежие статьи ниже первых двенадцати.
    html = _listing_html(featured=history[:3], news=fresh + history[3:9])
    featured = {**LISTING, "article_link_selector": "div.featured a"}
    assert passport.judge_listing(_measure_listing(monkeypatch, featured, html), history, known)[1]["fresh"] == 0


def test_reference_sees_a_selector_block_that_is_gone_and_a_menu_listing(monkeypatch):
    history = _history()
    known = {normalize.url_key(url) for url in history}
    gone = {**LISTING, "listing_selector": "div.press-list"}
    listing = _measure_listing(monkeypatch, gone, _listing_html([], history[:6]))
    assert listing["selector"] == {"listing": 0}
    findings, _ = passport.judge_listing(listing, history, known)
    assert findings[0].reason == "селектор блока ленты не находит узлов: сбор берёт ссылки со всей страницы"

    pages_menu = [f"{SITE}/company/{name}-overview-page" for name in ("about", "board", "values", "careers")]
    menu = {**LISTING, "article_link_selector": "div.featured a"}
    findings, _ = passport.judge_listing(_measure_listing(monkeypatch, menu, _listing_html(pages_menu, [])), history,
                                         known)
    assert [finding.reason.split(":")[-1].strip() for finding in findings] == ["лента отдаёт не статьи"]


def test_reference_ignores_old_pinned_items_over_a_dated_feed():
    """China University of Petroleum (сухой прогон 30.11): над двенадцатью свежими датированными стоят закреплённые
    материалы 2025 года без даты. Лента с датами: свежей считается только статья с датой не старше кандидатов сбора."""
    history = _history()
    known = {normalize.url_key(url) for url in history}
    pinned = [[f"{SITE}/news/2025/06/1{n}/pinned-admission-story-{n}", f"Pinned story {n} about admission tests",
               None] for n in range(4)]
    dated = [[url, f"Field update {n}", f"2026-11-{n + 1:02d}T00:00:00+00:00"] for n, url in enumerate(history[:6])]
    listing = {"status": "ok", "candidates": dated, "links": pinned + dated, "selector": {}}
    findings, details = passport.judge_listing(listing, history, known)
    assert (findings, details["fresh"]) == ([], 0)
    fresh = [f"{SITE}/news/2026/11/29/new-dated-story", "New dated story about the field", "2026-11-29T00:00:00+00:00"]
    listing = {**listing, "links": [fresh] + pinned + dated}
    findings, details = passport.judge_listing(listing, history, known)
    assert details["fresh"] == 1  # одной мало для тревоги
    undated = {**listing, "candidates": [[url, title, None] for url, title, _ in dated]}
    assert passport.judge_listing(undated, history, known)[1]["fresh"] == 5  # без дат: по месту


def test_reference_ignores_section_index_pages(monkeypatch):
    """JOGMEC на сухом прогоне 30.11: «свежими статьями» опора сочла индексные страницы разделов."""
    history = [f"{SITE}/activities/oil/report-{n}.html" for n in range(12)]
    known = {normalize.url_key(url) for url in history}
    sections = [f"{SITE}/activities/{name}/index.html" for name in ("oil", "gas", "ccs")]
    listing = _measure_listing(monkeypatch, {**LISTING, "article_link_selector": "div.featured a"},
                               _listing_html(featured=history[:3], news=sections + history[3:9]))
    assert [link[0] for link in listing["links"]] == history[:3] + history[3:9]
    findings, details = passport.judge_listing(listing, history, known)
    assert (findings, details["fresh"]) == ([], 0)


def test_reference_is_silent_without_a_template_of_the_source(monkeypatch):
    history = [SITE + "/" + "/".join(f"part{k}" for k in range(depth)) for depth in range(1, 13)]
    listing = _measure_listing(monkeypatch, LISTING, _listing_html([], [f"{SITE}/news/2026/11/29/new-story-1"]))
    findings, details = passport.judge_listing(listing, history, set())
    assert (findings, details["reference"]) == ([], "нет шаблона адреса")


# --- статьи тем же путём, что у сбора ------------------------------------------------------------------------------

def test_request_control_goes_through_the_collection_article_fetch(monkeypatch):
    url = f"{SITE}/news/2026-11-10/subsea-compression"
    html = _article_html("Subsea compression reaches first gas", "2026-11-10T08:00:00Z", PARAGRAPH * 5)
    monkeypatch.setattr(request_parser, "fetch", lambda target, timeout=0: html if target == url else None)
    monkeypatch.setattr(request_parser, "final_url_of", lambda target: target)
    result = pages.measure(LISTING, {"listing": False, "articles": [{"url": url, "title": "Card title"}]})
    record = result["articles"][0]
    assert (record["status"], record["title"], record["published_at"][:10]) == (
        "ok", "Subsea compression reaches first gas", "2026-11-10")
    assert "the operator confirmed" in record["head"] and record["chars"] >= len(PARAGRAPH) * 5 - 5
    assert record["skeleton"] and result["version"] == rules.extraction_version()
    missing = pages.measure(LISTING, {"articles": [{"url": f"{SITE}/gone"}]})["articles"][0]
    assert missing["status"] == "fetch_failed"


def test_telegram_control_post_comes_from_the_channel_preview_before_it(monkeypatch):
    asked = []
    post = ('<div class="tgme_widget_message" data-post="channel/9"><div class="tgme_widget_message_text '
            'js-message_text">Бурение на шельфе завершено досрочно.<br/>Подробности в отчёте компании.</div>'
            '<a class="tgme_widget_message_date" href="https://t.me/channel/9"><time '
            'datetime="2026-11-10T10:00:00+00:00"></time></a></div>')
    page = f'<html><head><meta charset="utf-8"></head><body>{post}</body></html>'.encode()
    monkeypatch.setattr(telegram_parser, "fetch", lambda url, timeout=0: asked.append(url) or page)
    source = {"id": 3, "parse_strategy": "telegram", "url": "https://t.me/channel"}
    record = pages.measure(source, {"articles": [{"url": "https://t.me/channel/9"}]})["articles"][0]
    assert asked == ["https://t.me/s/channel?before=10"]
    assert (record["status"], record["published_at"][:10]) == ("ok", "2026-11-10")
    assert record["head"].startswith("бурение на шельфе")
    assert pages.measure(source, {"articles": [{"url": "https://t.me/channel/8"}]})["articles"][0]["status"] == \
        "not_found"


def test_rss_control_checks_only_the_page_text(monkeypatch):
    url = f"{SITE}/2026/11/10/story"
    html = _article_html("Page title", "2026-11-10T08:00:00Z", PARAGRAPH * 4)
    monkeypatch.setattr(http_client, "fetch", lambda target, timeout=0: html)
    monkeypatch.setattr(http_client, "final_url_of", lambda target: target)
    source = {"id": 4, "parse_strategy": "rss", "rss_url": f"{SITE}/rss"}
    record = pages.measure(source, {"articles": [{"url": url, "title": "Feed title"}]})["articles"][0]
    assert (record["status"], record["checks"]) == ("ok", ["text"])


# --- паспорт: контрольные статьи -----------------------------------------------------------------------------------

def _candidate(n, *, head=None, days_ago=None):
    return {"id": 100 + n, "url": f"{SITE}/news/2026-11-{n:02d}/story-{n}", "title": f"Story {n} about the field",
            "published_at": datetime(2026, 11, n, 8, tzinfo=timezone.utc),
            "collected_at": NOW - timedelta(days=days_ago if days_ago is not None else 30 - n),
            "head": head or f"Story {n} opening. " + PARAGRAPH}


def _measured(candidates, changes=None):
    changes = changes or {}
    articles = []
    for item in candidates:
        n = int(item["url"].rsplit("-", 1)[-1])
        text = changes.get(n, {}).get("text", f"Story {n} opening. " + PARAGRAPH * 5)
        articles.append({"url": item["url"], "status": changes.get(n, {}).get("status", "ok"),
                         "title": changes.get(n, {}).get("title", item["title"]),
                         "published_at": changes.get(n, {}).get("published_at", item["published_at"].isoformat()),
                         "head": rules.head(text), "chars": len(text), "checks": ["title", "date", "text"],
                         "skeleton": rules.skeleton(_article_html(item["title"], "2026-11-10", text))})
    return {"version": "v1", "articles": articles}


def _judge(current, measurement, candidates, texts=()):
    return passport.judge(LISTING, current, measurement, now=NOW, history=_history(), known_keys=set(),
                          texts=list(texts), candidates=candidates)


def test_first_pass_picks_three_different_controls():
    """Начало текста, общее у двух кандидатов, это общий блок страницы: такие в контрольные не идут."""
    candidates = [_candidate(n) for n in range(1, 7)] + [_candidate(n, head="Cookie banner text " * 20)
                                                         for n in (7, 8)]
    plan = passport.plan(LISTING, None, candidates)
    assert plan["listing"] and len(plan["articles"]) == passport.CONTROLS + passport.SPARE
    assert {item["url"] for item in plan["articles"]}.isdisjoint({candidates[6]["url"], candidates[7]["url"]})
    planned = [item for item in candidates if item["url"] in {entry["url"] for entry in plan["articles"]}]
    findings, new, details = _judge(None, _measured(planned), candidates)
    assert findings == [] and details["controls"]["added"] == 3
    assert [control["article_id"] for control in new["controls"]] == [101, 102, 103]
    assert new["extraction_version"] == "v1" and {control["version"] for control in new["controls"]} == {"v1"}
    assert passport.plan(LISTING, new, candidates)["articles"] == [
        passport._plan_item(control) for control in new["controls"]]


def _controls(candidates):
    return _judge(None, _measured(candidates), candidates)[1]


def test_one_drifted_control_is_a_publisher_edit_two_are_an_alarm():
    candidates = [_candidate(n) for n in range(1, 4)]
    current = _controls(candidates)
    edited = _measured(candidates, {1: {"title": "Story 1 about the field, updated"}})
    findings, new, _ = _judge(current, edited, candidates)
    assert findings == []
    assert new["controls"][0]["title"] == "Story 1 about the field, updated"  # эталон переснят

    broken = _measured(candidates, {1: {"title": "Press Releases"}, 2: {"title": "Press Releases 2"}})
    findings, new, _ = _judge(current, broken, candidates)
    assert [finding.verdict for finding in findings] == [passport.ARTICLE_DRIFT]
    assert findings[0].reason.startswith("у 2 из 3 контрольных статей: заголовок «Press Releases»")
    assert new["controls"][0]["title"] == "Story 1 about the field"  # эталон держит тревогу до починки


def test_cross_signs_alarm_even_when_each_control_could_be_an_edit():
    """Eni: виджет чат-бота вместо текста на каждой странице. Одна общая строка у всех свежих извлечений."""
    candidates = [_candidate(n) for n in range(1, 4)]
    current = _controls(candidates)
    widget = "Chat with our virtual assistant about Eni services " * 20
    findings, _, _ = _judge(current, _measured(candidates, {n: {"text": widget} for n in (1, 2, 3)}), candidates)
    assert [finding.verdict for finding in findings] == [passport.ARTICLE_DRIFT, passport.SAME_TEXT]


def test_code_update_rebaselines_controls_without_alarm():
    """Выкат, который меняет извлечение (29.11 заголовки без имени сайта у 23 источников): расхождение не тревожит,
    эталоны переснимаются."""
    candidates = [_candidate(n) for n in range(1, 4)]
    current = _controls(candidates)
    changed = _measured(candidates, {n: {"title": f"Story {n}"} for n in (1, 2, 3)})
    changed["version"] = "v2"
    findings, new, details = _judge(current, changed, candidates)
    assert findings == [] and details["controls"]["rebaselined"] == 3
    assert [control["title"] for control in new["controls"]] == ["Story 1", "Story 2", "Story 3"]
    assert new["extraction_version"] == "v2" and {control["version"] for control in new["controls"]} == {"v2"}


def test_control_missed_on_the_update_day_keeps_its_old_version():
    """Контрольная, что не открылась в день выката, сверяется назавтра со своей версией: эталон переснимется, а не
    даст ложную тревогу; сходящаяся при новом разборе получает новую версию без пересъёмки."""
    candidates = [_candidate(n) for n in range(1, 4)]
    current = _controls(candidates)
    update_day = _measured(candidates, {1: {"status": "fetch_failed"}})
    update_day["version"] = "v2"
    _, new, _ = _judge(current, update_day, candidates)
    assert [control.get("version") for control in new["controls"]] == ["v1", "v2", "v2"]
    next_day = _measured(candidates, {1: {"title": "Story 1"}})
    next_day["version"] = "v2"
    findings, new, details = _judge(new, next_day, candidates)
    assert findings == [] and details["controls"]["rebaselined"] == 1 and new["controls"][0]["title"] == "Story 1"


def test_page_not_found_is_a_lost_control_not_a_publisher_edit():
    """Страница «не найдено» с кодом 200 у одной из трёх: не новый эталон, а потеря; через две проверки замена."""
    candidates = [_candidate(n) for n in range(1, 5)]
    current = _controls(candidates[:3])
    gone = {1: {"title": "Page not found", "text": "Sorry, the page you are looking for does not exist. " * 12}}
    findings, new, details = _judge(current, _measured(candidates[:3], gone), candidates)
    assert findings == [] and details["controls"]["failed"] == 1
    assert [(control["article_id"], control["failures"]) for control in new["controls"]] == [
        (102, 0), (103, 0), (101, 1)]
    findings, new, _ = _judge(new, _measured(candidates[:4], gone), candidates)
    assert findings == [] and [control["article_id"] for control in new["controls"]] == [102, 103, 104]


def test_broken_extraction_at_selection_alarms_and_takes_no_etalons():
    """Разбор сломан до того, как сняты эталоны (первый проход после выката или сброса паспорта): признаки считаются
    по кандидатам, и сломанное эталоном не становится."""
    candidates = [_candidate(n) for n in range(1, 6)]
    broken = _measured(candidates, {n: {"title": "Press Releases", "published_at": "2025-10-01T00:00:00+00:00"}
                                    for n in range(1, 6)})
    findings, new, details = _judge(None, broken, candidates)
    assert [finding.verdict for finding in findings] == [passport.ARTICLE_DRIFT, passport.ARTICLE_DRIFT]
    assert findings[0].reason == "один заголовок «Press Releases» у 5 разных статей"
    assert findings[1].reason == "одна дата 01.10.2025 у 5 разных статей"
    assert new["controls"] == [] and details["controls"]["added"] == 0


def test_nl_measurement_is_judged_once():
    """Ручная проверка в те же сутки берёт прежние находки замера NL: неудача не считается дважды, ждущий каркас не
    подтверждается той же страницей."""
    candidates = [_candidate(n) for n in range(1, 4)]
    current = _controls(candidates)
    measurement = {**_measured(candidates, {1: {"status": "fetch_failed"}, 2: {"title": "Press Releases"},
                                            3: {"title": "Press Releases 3"}}), "job": 77}
    findings, new, _ = _judge(current, measurement, candidates)
    assert [finding.verdict for finding in findings] == [passport.ARTICLE_DRIFT]
    again, same, details = _judge(new, measurement, candidates)
    assert (again, same["controls"], details) == (findings, new["controls"], {"reused_job": 77})


def test_lost_control_is_replaced_after_two_failures_and_dead_pages_alarm():
    candidates = [_candidate(n) for n in range(1, 6)]
    current = _controls(candidates[:3])
    once = _measured(candidates[:3], {1: {"status": "fetch_failed"}})
    findings, new, _ = _judge(current, once, candidates)
    assert findings == [] and new["controls"][0]["failures"] == 1
    twice = _measured(candidates[:4], {1: {"status": "fetch_failed"}})
    _, new, details = _judge(new, twice, candidates)
    assert [control["article_id"] for control in new["controls"]] == [102, 103, 104]
    assert details["controls"]["added"] == 1

    dead = _measured(candidates[:3], {n: {"status": "redirected_home"} for n in (1, 2, 3)})
    findings, _, _ = _judge(current, dead, candidates)
    assert [finding.reason for finding in findings] == ["ни одна из 3 статей не извлеклась: увод на главную сайта"]
    # Только сетевые отказы (t.me с ядра рвёт соединения): не тревога, закрытый путь видят первый шаг и молчание.
    offline = _measured(candidates[:3], {n: {"status": "fetch_failed"} for n in (1, 2, 3)})
    assert _judge(current, offline, candidates)[0] == []


def test_shared_head_in_the_database_is_one_text_at_different_addresses():
    menu = "Products and services unconventional completion and dissolvable technology " * 4
    texts = [menu + f"story {n}" for n in range(4)] + ["Own text " + PARAGRAPH * 3] * 2
    findings, _, _ = _judge(None, None, [], texts)
    assert [finding.verdict for finding in findings] == [passport.SAME_TEXT]
    assert findings[0].reason.startswith("у 4 из 6 последних статей одно начало текста: «products and services")


# --- паспорт: каркас -----------------------------------------------------------------------------------------------

def test_layout_change_needs_confirmation_and_is_shown_for_two_checks():
    old = rules.skeleton(_listing_html([], _history(6)))
    new = rules.skeleton(b'<html><body><div class="shell"><section class="feed-grid"><article class="card">'
                         b'<a href="/x">Title of the news item</a></article></section></div></body></html>')
    layout: dict = {}
    assert passport.judge_layout(layout, "listing", old, NOW) is None  # первый каркас: эталон
    assert passport.judge_layout(layout, "listing", new, NOW + timedelta(days=1)) is None  # одна страница: ждём
    finding = passport.judge_layout(layout, "listing", new, NOW + timedelta(days=2))
    assert finding.verdict == passport.LAYOUT_CHANGED and finding.reason.startswith("ленты 02.12 (сходство с прежней 0")
    # Следующая проверка через трое суток (сторож стоял): смена всё равно видна вторую проверку подряд.
    assert passport.judge_layout(layout, "listing", new, NOW + timedelta(days=5)).verdict == passport.LAYOUT_CHANGED
    assert passport.judge_layout(layout, "listing", new, NOW + timedelta(days=6)) is None  # новый каркас: эталон
    # Случайная страница (заглушка, ошибка) и возврат: не смена.
    assert passport.judge_layout(layout, "listing", old, NOW + timedelta(days=7)) is None
    assert passport.judge_layout(layout, "listing", new, NOW + timedelta(days=8)) is None
    assert layout["listing"]["pending"] is None
