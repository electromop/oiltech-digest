"""Второй шаг сторожа вёрстки целиком на временной базе: паспорт источника, тревога после двух проверок подряд,
смена вёрстки одним сообщением, источник NL по замеру из задачи сбора. Сеть подменена: страницы ленты и статей
отдаёт тест, база настоящая (временная схема)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from psycopg.types.json import Jsonb

from oiltech_digest import config, source_watch, source_watch_pages
from oiltech_digest import source_watch_passport as passport
from oiltech_digest.db import connection, source_watch_store
from oiltech_digest.ingestion import external_fetch, http_client, normalize, request_parser, source_diagnostics

SITE = "https://site.example"
PARAGRAPH = ("The operator confirmed that the subsea compression system entered service after a six month "
             "commissioning campaign, raising recovery from the field and cutting the energy use of the platform. ")


def _source(conn, name, **fields):
    columns = {"name": name, "source_type": "News", "url": SITE, "enabled": True, "parse_strategy": "request",
               "listing_url": f"{SITE}/news", "article_link_selector": "div.news-list a", **fields}
    keys = ", ".join(columns)
    return conn.execute(f"INSERT INTO sources ({keys}) VALUES ({', '.join(['%s'] * len(columns))}) RETURNING id",
                        tuple(columns.values())).fetchone()[0]


def _url(day):
    return f"{SITE}/news/2026/11/{day:02d}/field-update-number-{day}"


def _articles(conn, source_id, now, days=range(1, 13), text=None):
    for day in days:
        url = _url(day)
        body = text or (f"Field update {day} opening paragraph. " + PARAGRAPH * 5)
        conn.execute("INSERT INTO articles (source_id, title, url, url_key, published_at, collected_at, raw_text, "
                     "language) VALUES (%s, %s, %s, %s, %s, %s, %s, 'en')",
                     (source_id, f"Field update number {day} reported", url, normalize.url_key(url),
                      datetime(2026, 11, day, 8, tzinfo=timezone.utc), now - timedelta(days=40 - day), body))


class Site:
    """Сайт для теста: лента, страницы статей и что на них меняется."""

    def __init__(self):
        self.titles: dict[str, str] = {}
        self.wrapper = "post"
        self.listing_layout = "news-list"

    def listing(self) -> bytes:
        items = "".join(f'<div class="item"><a href="{_url(day)}">Field update number {day} reported</a></div>'
                        for day in range(12, 0, -1))
        if self.listing_layout == "news-list":
            body = f'<main><div class="news-list">{items}</div></main>'
        else:  # редизайн: другая обвязка, ссылки те же, селектор по-прежнему их находит
            body = f'<div class="shell"><section class="grid"><div class="news-list">{items}</div></section></div>'
        return f'<html><body><header class="top"><nav>Menu</nav></header>{body}</body></html>'.encode()

    def article(self, url: str) -> bytes | None:
        day = int(url.rsplit("-", 1)[-1])
        title = self.titles.get(url, f"Field update number {day} reported")
        return (f'<html><head><meta property="og:title" content="{title}"><meta property="article:published_time" '
                f'content="2026-11-{day:02d}T08:00:00Z"></head><body><article class="{self.wrapper}"><h1>{title}</h1>'
                f'<div class="{self.wrapper}-body"><p>Field update {day} opening paragraph. {PARAGRAPH * 5}</p>'
                f'</div></article></body></html>').encode()


@pytest.fixture
def site(monkeypatch):
    fake = Site()
    newest = {"url": _url(12), "published_at": datetime(2026, 11, 12, tzinfo=timezone.utc)}
    monkeypatch.setattr(source_diagnostics, "diagnose_source",
                        lambda source, limit=5: {"verdict": "ok", "candidates": [newest]})
    monkeypatch.setattr(http_client, "fetch", lambda url, timeout=0: fake.listing() if url.endswith("/news") else None)
    monkeypatch.setattr(request_parser, "fetch", lambda url, timeout=0: fake.article(url))
    monkeypatch.setattr(request_parser, "final_url_of", lambda url: url)
    monkeypatch.setattr(source_watch, "NOTIFY_ENABLED", False)
    return fake


def _passport(source_id):
    with connection.get_connection() as conn:
        return source_watch_store.passports(conn, [source_id]).get(source_id)


def test_passport_controls_and_an_alarm_after_two_checks(isolated_db, site, capsys):
    now = datetime.now(timezone.utc)
    with connection.get_connection() as conn:
        source_id = _source(conn, "feed")
        _articles(conn, source_id, now)
        conn.commit()

    assert source_watch.run(force=True, dry_run=True).checks[0]["verdict"] == "ok"
    assert _passport(source_id) is None  # сухой прогон паспорт не пишет

    first = source_watch.run(force=True, now=now)
    check = first.checks[0]
    assert (check["verdict"], check["details"]["second_step"]["controls"]["added"]) == ("ok", 3)
    stored = _passport(source_id)
    assert len(stored["controls"]) == 3 and stored["layout"]["listing"]["skeleton"]
    assert stored["extraction_version"]
    assert check["details"]["second_step"]["listing"]["missed"] == 0

    # OPEC: разбор берёт название раздела вместо заголовка у всех статей.
    for control in stored["controls"]:
        site.titles[control["url"]] = "Press Releases"
    broken = source_watch.run(force=True, now=now + timedelta(days=1))
    assert broken.checks[0]["verdict"] == passport.ARTICLE_DRIFT
    assert broken.changes == []  # одна проверка ещё не тревога
    second = source_watch.run(force=True, now=now + timedelta(days=2))
    assert [(c.before, c.after) for c in second.changes] == [("ok", passport.ARTICLE_DRIFT)]
    assert "ТРЕВОГА source-watch" in capsys.readouterr().out
    assert second.checks[0]["reason"].startswith("у 3 из 3 контрольных статей: заголовок «Press Releases»")

    # Ручной сброс паспорта: сайт сменился нарочно, а разбор верен.
    site.titles.clear()
    with connection.get_connection() as conn:
        assert source_watch_store.reset_passports(conn, [source_id]) == 1
        conn.commit()
    assert source_watch.run(force=True, now=now + timedelta(days=3)).checks[0]["verdict"] == "ok"


def test_one_text_at_different_addresses_from_the_database(isolated_db, site):
    """Automation.com и Sinopec (замер 30.11): у всех статей текст начинается с меню сайта."""
    now = datetime.now(timezone.utc)
    menu = "Explore ISA explore international society of automation standards training membership " * 4
    with connection.get_connection() as conn:
        source_id = _source(conn, "menu-head")
        _articles(conn, source_id, now, days=range(1, 9))
        _articles(conn, source_id, now, days=range(20, 24), text=menu + PARAGRAPH)
        conn.commit()
    check = source_watch.run(force=True, now=now, dry_run=True).checks[0]
    assert check["verdict"] == passport.SAME_TEXT
    assert check["reason"].startswith("у 4 из 6 последних статей одно начало текста: «explore isa explore")


def test_redesign_is_announced_once_and_then_becomes_the_baseline(isolated_db, site, capsys):
    now = datetime.now(timezone.utc)
    with connection.get_connection() as conn:
        source_id = _source(conn, "redesign")
        _articles(conn, source_id, now)
        conn.commit()
    verdicts = []
    for day in range(6):
        if day == 2:
            site.listing_layout, site.wrapper = "grid", "story"  # редизайн ленты и страниц статей
        result = source_watch.run(force=True, now=now + timedelta(days=day))
        verdicts.append((result.checks[0]["verdict"], [(c.before, c.after) for c in result.changes]))
    assert verdicts == [
        ("ok", []), ("ok", []),
        ("ok", []),  # новый каркас увиден впервые: ждём подтверждения
        (passport.LAYOUT_CHANGED, []),  # подтверждён
        (passport.LAYOUT_CHANGED, [("ok", passport.LAYOUT_CHANGED)]),  # две проверки подряд: одно сообщение
        ("ok", []),
    ]
    # Возврат к «работает» после смены вёрстки не объявляется «снова работает»: ничего не ломалось.
    assert source_watch.run(force=True, now=now + timedelta(days=6)).changes == []
    assert "исправилось" not in capsys.readouterr().out


def test_nl_source_is_judged_by_the_measurement_from_its_scrape_job(isolated_db, site, monkeypatch):
    """Источник NL: замер делает воркер в задаче сбора, ядро судит по нему на суточном проходе."""
    monkeypatch.setattr(config, "FETCH_EXTERNAL_ENABLED", True)
    monkeypatch.setattr(config, "EXTERNAL_WORKERS_ENABLED", True)
    now = datetime.now(timezone.utc)
    with connection.get_connection() as conn:
        source_id = _source(conn, "nl", network_region="external")
        _articles(conn, source_id, now)
        conn.commit()
    source = {"id": source_id, "parse_strategy": "request", "listing_url": f"{SITE}/news",
              "article_link_selector": "div.news-list a"}

    morning = datetime(2026, 11, 30, 1, 30, tzinfo=timezone.utc)  # 04:30 МСК: после окна радара
    plan = passport.nl_plan(source, now=morning)
    assert plan["listing"] and len(plan["articles"]) == passport.CONTROLS + passport.SPARE
    assert passport.nl_plan(source, now=morning + timedelta(hours=2)) is None  # раз в сутки
    assert passport.nl_plan(source, now=datetime(2026, 11, 30, 22, 30, tzinfo=timezone.utc)) is None  # 01:30 МСК
    assert passport.nl_plan(source, now=morning + timedelta(days=1))

    measurement = source_watch_pages.measure(source, plan)  # то, что воркер сделает у себя
    with connection.get_connection() as conn:
        conn.execute("INSERT INTO background_jobs (kind, queue_name, status, payload_json, result_json, finished_at) "
                     "VALUES ('scrape_source', 'external-fetch', 'ok', %s, %s, now() - interval '1 hour')",
                     (Jsonb({"source_id": source_id}),
                      Jsonb({"stats": {"listing": "ok", "listing_candidates": 12, "skipped_known": 12},
                             "watch": measurement})))
        conn.commit()
    check = source_watch.run(force=True, now=now).checks[0]
    assert (check["path"], check["verdict"]) == ("NL", "ok")
    assert len(_passport(source_id)["controls"]) == 3


def test_scrape_job_carries_the_plan_and_returns_the_measurement(monkeypatch):
    """Совместимая добавка: план в задаче сбора, замер в её итоге; сбой замера сбор не трогает."""
    monkeypatch.setattr(external_fetch.repository, "get_source", lambda source_id: {"id": source_id, "url": SITE})
    monkeypatch.setattr(external_fetch.repository, "recent_article_urls_for_site", lambda url: [])
    monkeypatch.setattr(external_fetch, "_prefilter_tag_keywords", lambda: {"positive": [], "negative": []})
    monkeypatch.setattr(passport, "nl_plan", lambda source: {"listing": True, "articles": []})
    assert external_fetch.build_scrape_source_payload(5, {})["watch"] == {"listing": True, "articles": []}
    monkeypatch.setattr(passport, "nl_plan", lambda source: None)
    assert "watch" not in external_fetch.build_scrape_source_payload(5, {})

    def broken(source):
        raise RuntimeError("база")

    monkeypatch.setattr(passport, "nl_plan", broken)
    assert "watch" not in external_fetch.build_scrape_source_payload(5, {})

    monkeypatch.setattr(external_fetch, "_process_source", lambda payload, heartbeat=None: {"stats": {"listing": "ok"}})
    monkeypatch.setattr(source_watch_pages, "measure", lambda source, plan, heartbeat=None: {"version": "x"})
    payload = {"source": {"id": 5}, "prefilter_tag_keywords": None}
    assert "watch" not in external_fetch.process_payload(payload)
    assert external_fetch.process_payload({**payload, "watch": {"articles": []}})["watch"] == {"version": "x"}

    def crash(source, plan, heartbeat=None):
        raise RuntimeError("сеть")

    monkeypatch.setattr(source_watch_pages, "measure", crash)
    result = external_fetch.process_payload({**payload, "watch": {"articles": []}})
    assert (result["stats"], result["watch"]) == ({"listing": "ok"}, {"error": "RuntimeError"})

    # Аренду отозвали или воркер останавливается (биение в замере): задачу обрывают, как и сам сбор.
    from oiltech_digest.processing.external_ai import LeaseLost, StopRequested

    for signal in (LeaseLost, StopRequested):
        def lost(source, plan, heartbeat=None, signal=signal):
            raise signal("lease")

        monkeypatch.setattr(source_watch_pages, "measure", lost)
        with pytest.raises(signal):
            external_fetch.process_payload({**payload, "watch": {"articles": []}})


def test_combined_verdict_keeps_the_heaviest_and_names_the_rest():
    findings = [passport.Finding(passport.LAYOUT_CHANGED, "ленты 30.11"),
                passport.Finding(passport.FEED_MISSES, "свежих статей на странице, которых способ сбора не берёт: 3")]
    assert source_watch.combine("silent", "нет новых статей 20 дн.", findings) == (
        passport.FEED_MISSES, "свежих статей на странице, которых способ сбора не берёт: 3; ещё: молчит дольше "
                              "обычного, сменилась вёрстка")
    assert source_watch.combine("ok", "", findings[:1]) == (passport.LAYOUT_CHANGED, "ленты 30.11")
    assert source_watch.combine("ok", "сайт молчит сам", []) == ("ok", "сайт молчит сам")


def test_a_crashing_second_step_keeps_the_first_step_verdict(isolated_db, site, monkeypatch):
    """Сбой второго шага у источника не роняет суточный проход: вердикт по первому шагу, паспорт прежний."""
    now = datetime.now(timezone.utc)
    with connection.get_connection() as conn:
        source_id = _source(conn, "crash")
        _articles(conn, source_id, now)
        conn.commit()

    def boom(*args, **kwargs):
        raise RuntimeError("разбор")

    monkeypatch.setattr(passport, "judge", boom)
    check = source_watch.run(force=True, now=now).checks[0]
    assert (check["verdict"], check["details"]["second_step"]) == ("ok", {"error": "RuntimeError"})
    assert _passport(source_id) is None
    monkeypatch.setattr(source_watch_pages, "measure", boom)
    assert source_watch.run(force=True, now=now, dry_run=True).checks[0]["verdict"] == "ok"


def test_rss_controls_only_where_collection_reads_the_page(isolated_db):
    """У ленты с полным текстом сбор страницу не открывает (Минэнерго, МФТИ на сухом прогоне 30.11): контрольных нет."""
    now = datetime.now(timezone.utc)
    with connection.get_connection() as conn:
        feed_text = _source(conn, "rss-full", parse_strategy="rss", rss_url=f"{SITE}/rss")
        page_text = _source(conn, "rss-page", parse_strategy="rss", rss_url=f"{SITE}/rss2")
        listing = _source(conn, "listing")
        for source_id, days in ((feed_text, range(1, 4)), (page_text, range(4, 7)), (listing, range(7, 10))):
            _articles(conn, source_id, now, days=days)
        conn.execute("UPDATE articles SET full_text_status = 'ok' WHERE source_id = %s", (page_text,))
        conn.commit()
        sources = source_watch_store.watched_sources(conn, [feed_text, page_text, listing])
        candidates = passport.load_candidates(conn, sources)
    assert (len(candidates.get(feed_text, [])), len(candidates[page_text]), len(candidates[listing])) == (0, 3, 3)
