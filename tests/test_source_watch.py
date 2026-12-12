"""Сторож вёрстки источников: каждая тихая поломка прохода 26.11 видна сразу, редкий источник тревоги не даёт.

Поломки взяты из прохода по источникам 26.11: три журнала (RSS 404 после редизайна), КМГ (RSS отдаёт ошибку PHP),
Минобрнауки (HTML вместо RSS), JPT (браузер упёрся в защиту сайта, на NL все задачи blocked:403), ФИПС (свежайшая
запись ленты 2020 года), главная вместо ленты (0 ссылок на статьи).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import re

import pytest
from psycopg.types.json import Jsonb

from oiltech_digest import background_jobs, config, contract, external_worker, lanes, source_watch
from oiltech_digest.db import connection, repository, source_watch_store
from oiltech_digest.ingestion import normalize, playwright_parser, source_diagnostics
from oiltech_digest.ingestion.source_diagnostics import ProbeResult

NOW = datetime(2026, 11, 27, 4, 30, tzinfo=timezone.utc)  # 07:30 МСК
SOURCE = {"id": 1, "name": "Источник", "parse_strategy": "rss", "rss_url": "https://example.com/rss",
          "network_region": "auto", "created_at": NOW - timedelta(days=200)}


def _diagnose(monkeypatch, report):
    monkeypatch.setattr(source_diagnostics, "diagnose_source", lambda source, limit=5: report)


# --- путь сбора на ядре -------------------------------------------------------------------------------------------

def test_rss_404_is_a_feed_that_does_not_open(monkeypatch):
    _diagnose(monkeypatch, {"verdict": "rss_fetch_failed", "rss_probe": {"status": 404}})
    feed = source_watch.check_core_feed(SOURCE)
    assert (feed.verdict, feed.reason) == (source_watch.FEED_FAILED, "код 404")


@pytest.mark.parametrize("body, reason", [
    (b"<br />\n<b>Fatal error</b>:  Allowed memory size of 268435456 bytes exhausted", "RSS: вместо ленты текст ошибки сервера"),
    (b'<!DOCTYPE html>\n<html lang="ru"><head><meta name="robots"></head><body>', "RSS: вместо ленты HTML-страница"),
])
def test_rss_answering_with_an_error_or_a_page_is_a_feed_without_articles(monkeypatch, body, reason):
    """Код 200, а записей нет: так молчали КМГ (ошибка PHP) и Минобрнауки (служебная страница)."""
    monkeypatch.setattr(source_diagnostics, "probe_url",
                        lambda url, timeout=0: (ProbeResult(url=url, status=200, bytes=len(body)), body))
    feed = source_watch.check_core_feed(SOURCE)
    assert (feed.verdict, feed.reason) == (source_watch.FEED_EMPTY, reason)


def test_browser_against_site_protection_is_not_an_empty_page(monkeypatch):
    """Стена защиты (403 браузеру) и страница без ссылок: разные поломки, сторож их различает."""
    source = {**SOURCE, "parse_strategy": "playwright", "listing_url": "https://jpt.example/latest-news"}
    monkeypatch.setattr(playwright_parser, "is_available", lambda: True)
    monkeypatch.setattr(playwright_parser, "render_listing_candidates", lambda *args, **kwargs: [])
    monkeypatch.setattr(playwright_parser, "last_fetch_status", lambda: "blocked:403")
    feed = source_watch.check_core_feed(source)
    assert (feed.verdict, feed.reason) == (source_watch.FEED_FAILED, "защита сайта (blocked:403)")

    monkeypatch.setattr(playwright_parser, "last_fetch_status", lambda: None)
    assert source_watch.check_core_feed(source).verdict == source_watch.FEED_EMPTY


@pytest.mark.parametrize("report, verdict, reason", [
    ({"verdict": "no_candidates"}, source_watch.FEED_EMPTY, "на странице ленты нет ссылок на статьи"),
    ({"verdict": "no_posts"}, source_watch.FEED_EMPTY, "в канале нет постов"),
    ({"verdict": "missing_listing_url"}, source_watch.FEED_FAILED, "не задан адрес ленты"),
    ({"verdict": "listing_fetch_failed", "listing_probe": {"status": "ERR", "error": "ReadTimeout: read timed out"}},
     source_watch.FEED_FAILED, "нет ответа (ReadTimeout)"),
    ({"verdict": "collected_by_service"}, None, "собирает внешний сервис, путь здесь не проверить"),
    ({"verdict": "no_insertable_articles", "candidate_count": 1}, source_watch.OK, ""),
])
def test_core_feed_verdicts(monkeypatch, report, verdict, reason):
    _diagnose(monkeypatch, report)
    feed = source_watch.check_core_feed(SOURCE)
    assert (feed.verdict, feed.reason) == (verdict, reason)


def test_a_crashing_check_does_not_stop_the_watchdog(monkeypatch):
    def boom(source, limit=5):
        raise RuntimeError("сеть")

    monkeypatch.setattr(source_diagnostics, "diagnose_source", boom)
    feed = source_watch.check_core_feed(SOURCE)
    assert (feed.verdict, feed.reason) == (source_watch.UNKNOWN, "проверка упала: RuntimeError")
    # Упавшая проверка не «работает»: иначе две такие подряд объявили бы сломанный источник исправившимся.
    assert source_watch.judge(feed, _baseline(1, 20), SOURCE, NOW) == (source_watch.UNKNOWN, "проверка упала: RuntimeError")
    history = {1: {"last_two": ["unknown", "unknown"], "notified_verdict": "feed_failed"}}
    assert source_watch.confirmed_changes([_check(1, "unknown")], [5], history) == []


# --- путь сбора через NL ------------------------------------------------------------------------------------------

def test_nl_feed_blocked_in_every_job_of_the_day():
    jobs = [{"stats": {"listing": "blocked:403", "listing_candidates": 0}}] * 39
    feed = source_watch.check_nl_feed(jobs)
    assert (feed.verdict, feed.reason) == (source_watch.FEED_FAILED, "на NL blocked:403 во всех 39 задачах за сутки")


def test_nl_feed_alive_if_any_job_opened_it():
    jobs = [{"stats": {"listing": "fetch_failed"}}, {"stats": {"listing": "ok", "listing_candidates": 12}}]
    assert source_watch.check_nl_feed(jobs).verdict == source_watch.OK


def test_nl_rss_without_status_field_judged_by_what_came():
    empty = [{"stats": {"attempted": 0, "skipped_old": 0, "skipped_irrelevant": 0}}] * 3
    assert source_watch.check_nl_feed(empty).verdict == source_watch.FEED_EMPTY
    old_only = [{"stats": {"attempted": 0, "skipped_old": 10, "skipped_irrelevant": 0}}]
    assert source_watch.check_nl_feed(old_only).verdict == source_watch.OK


def test_no_nl_jobs_means_the_path_is_not_checked():
    assert source_watch.check_nl_feed([]).verdict is None


# --- порог молчания по истории источника --------------------------------------------------------------------------

def test_threshold_follows_the_source_own_history():
    assert source_watch.threshold_days(24, 100) == source_watch.MIN_SILENCE_DAYS  # пишет каждый день: неделя
    assert source_watch.threshold_days(30 * 24, 8) == 60  # пишет раз в месяц: два месяца
    assert source_watch.threshold_days(30 * 24, 3) == source_watch.SHORT_HISTORY_DAYS  # истории мало: две недели


def _baseline(silent_days, p90_hours, gaps=50):
    return {"articles": 30, "last_collected_at": NOW - timedelta(days=silent_days), "p90_gap_hours": p90_hours,
            "gaps": gaps}


def test_rare_source_gives_no_alarm():
    """Редкий источник (раз в месяц) молчит 44 дня: это его обычный темп, тревоги нет."""
    feed = source_watch.FeedCheck(source_watch.OK)
    assert source_watch.judge(feed, _baseline(44, 30 * 24), SOURCE, NOW)[0] == source_watch.OK


def test_frequent_source_silent_longer_than_usual():
    feed = source_watch.FeedCheck(source_watch.OK)
    verdict, reason = source_watch.judge(feed, _baseline(10.5, 20), SOURCE, NOW)
    # Календарные дни по Москве, как «N дн. назад» на экране: 16.11 19:30 МСК -> 27.11 07:30 МСК это 11 дней.
    assert (verdict, reason) == (source_watch.SILENT, "нет новых статей 11 дн., порог источника 7 дн.")


def test_quiet_site_is_not_a_broken_source():
    """Сургутнефтегаз 26.11: лента открывается, свежайший релиз 15.09 у нас есть, новых 69 дней нет: сайт молчит сам."""
    feed = source_watch.FeedCheck(source_watch.OK, top_url="https://example.com/press/15-09", top_dated=True)
    verdict, reason = source_watch.judge(feed, _baseline(69, None, gaps=2), SOURCE, NOW, top_known=True)
    assert verdict == source_watch.OK and reason.startswith("сайт молчит сам")
    # Лентой стоит меню (Jereh 26.11): «свежайшая статья» без даты, и что она собрана, ничего не значит.
    menu = source_watch.FeedCheck(source_watch.OK, top_url="https://example.com/business-area/compressors")
    assert source_watch.judge(menu, _baseline(69, None, gaps=2), SOURCE, NOW, top_known=True)[0] == source_watch.SILENT
    # Свежайшей статьи ленты у нас нет, а источник молчит: что-то теряем.
    assert source_watch.judge(feed, _baseline(69, None, gaps=2), SOURCE, NOW)[0] == source_watch.SILENT
    # На NL все кандидаты ленты знакомы: то же.
    nl = source_watch.FeedCheck(source_watch.OK, all_known=True)
    assert source_watch.judge(nl, _baseline(69, None, gaps=2), SOURCE, NOW)[0] == source_watch.OK


def test_nl_jobs_tell_whether_everything_on_the_feed_is_known():
    known = [{"stats": {"listing": "ok", "listing_candidates": 4, "skipped_known": 4}}]
    assert source_watch.check_nl_feed(known).all_known
    fresh = [{"stats": {"listing": "ok", "listing_candidates": 12, "skipped_known": 10, "attempted": 2}}]
    assert not source_watch.check_nl_feed(fresh).all_known
    rss_dups = [{"stats": {"attempted": 25}, "applied": {"inserted": 0, "duplicates": 25}}]
    assert source_watch.check_nl_feed(rss_dups).all_known


def test_core_feed_reports_the_newest_item_of_the_feed(monkeypatch):
    _diagnose(monkeypatch, {"verdict": "ok", "candidates": [{"url": "https://example.com/news/1", "published_at": NOW}]})
    feed = source_watch.check_core_feed(SOURCE)
    assert (feed.top_url, feed.top_dated) == ("https://example.com/news/1", True)
    _diagnose(monkeypatch, {"verdict": "ok", "candidates": [{"url": "https://example.com/about", "published_at": None}]})
    assert not source_watch.check_core_feed(SOURCE).top_dated
    _diagnose(monkeypatch, {"verdict": "ok", "entries": [], "latest_entry": None})
    assert source_watch.check_core_feed(SOURCE).top_url is None


def test_diagnostics_retry_a_dropped_connection_the_way_collection_does(monkeypatch):
    """Telegram с ядра рвёт соединение через раз: сбор повторяет и берёт ленту, диагностика тоже должна."""
    import requests

    from oiltech_digest.ingestion import http_client

    def dropped(*args, **kwargs):
        raise requests.exceptions.ConnectionError("Connection reset by peer")

    class Session:
        """Сессия пробы (public_net.session): одна попытка запроса и закрытие."""

        def __init__(self, get) -> None:
            self.get = get

        def __enter__(self):
            return self

        def __exit__(self, *exc) -> bool:
            return False

    monkeypatch.setattr(source_diagnostics.public_net, "session", lambda: Session(dropped))
    monkeypatch.setattr(http_client, "fetch", lambda url, timeout=0: b"<html>posts</html>")
    probe, content = source_diagnostics.probe_url("https://t.me/s/channel")
    assert (probe.status, content) == ("OK*", b"<html>posts</html>")

    monkeypatch.setattr(http_client, "fetch", lambda url, timeout=0: None)
    probe, content = source_diagnostics.probe_url("https://t.me/s/channel")
    assert (probe.status, content) == ("ERR", None)
    assert probe.error.startswith("ConnectionError")

    # Таймаут не повторяем: мёртвый сайт держал бы «Диагностику» и заведение источника ещё три срока.
    def slow(*args, **kwargs):
        raise requests.exceptions.ReadTimeout("read timed out")

    calls = []
    monkeypatch.setattr(source_diagnostics.public_net, "session", lambda: Session(slow))
    monkeypatch.setattr(http_client, "fetch", lambda url, timeout=0: calls.append(url) or b"x")
    probe, content = source_diagnostics.probe_url("https://dead.example/rss")
    assert (probe.status, content, calls) == ("ERR", None, [])


def test_feed_failure_comes_before_silence():
    feed = source_watch.FeedCheck(source_watch.FEED_FAILED, "код 404")
    assert source_watch.judge(feed, _baseline(45, 20), SOURCE, NOW) == (source_watch.FEED_FAILED, "код 404")


def test_frozen_feed_by_its_newest_entry():
    """ФИПС: лента открывается, а свежайшая запись 2020 года."""
    feed = source_watch.FeedCheck(source_watch.OK, latest_entry=datetime(2020, 4, 29, tzinfo=timezone.utc))
    verdict, reason = source_watch.judge(feed, _baseline(1, 20), SOURCE, NOW)
    assert (verdict, reason) == (source_watch.FEED_FROZEN, "свежайшая запись 29.04.2020")
    # Редкая лента, свежайшая запись месяц назад: не застыла (порог мёртвой ленты диагностики 90 дней).
    rare = source_watch.FeedCheck(source_watch.OK, latest_entry=NOW - timedelta(days=30))
    assert source_watch.judge(rare, _baseline(1, 20), SOURCE, NOW)[0] == source_watch.OK


def test_source_without_articles():
    feed = source_watch.FeedCheck(source_watch.OK)
    new = {**SOURCE, "created_at": NOW - timedelta(days=10)}
    assert source_watch.judge(feed, None, new, NOW) == (source_watch.OK, "заведён недавно, статей ещё нет")
    assert source_watch.judge(feed, None, SOURCE, NOW) == (source_watch.SILENT, "ни одной статьи")


# --- раз в сутки, тревога после двух проверок подряд, сообщение ---------------------------------------------------

def test_runs_once_a_day_from_the_configured_hour(monkeypatch):
    monkeypatch.setattr(source_watch, "HOUR", 7)
    morning = datetime(2026, 11, 27, 3, 59, tzinfo=timezone.utc)  # 06:59 МСК
    assert not source_watch.due(None, morning)
    assert source_watch.due(None, NOW)
    assert not source_watch.due(NOW - timedelta(minutes=20), NOW)  # сегодня с 07:00 уже была
    assert source_watch.due(NOW - timedelta(hours=20), NOW)  # вчерашняя


def _check(source_id, verdict, name="Источник"):
    return {"source_id": source_id, "name": name, "verdict": verdict, "reason": "код 404", "path": "ядро", "details": {}}


def test_alarm_only_after_two_checks_in_a_row():
    checks = [_check(1, source_watch.FEED_FAILED), _check(2, source_watch.FEED_FAILED), _check(3, source_watch.OK)]
    history = {
        1: {"last_two": ["feed_failed", "feed_failed"], "notified_verdict": None},  # подтверждено: тревога
        2: {"last_two": ["feed_failed", "ok"], "notified_verdict": None},  # разовый сбой: ждём
        3: {"last_two": ["ok", "ok"], "notified_verdict": "feed_failed"},  # снова работает
    }
    changes = source_watch.confirmed_changes(checks, [11, 12, 13], history)
    assert [(c.source_id, c.before, c.after, c.check_id) for c in changes] == [
        (1, "ok", "feed_failed", 11), (3, "feed_failed", "ok", 13)]


def test_already_announced_verdict_is_not_repeated():
    history = {1: {"last_two": ["feed_failed", "feed_failed"], "notified_verdict": "feed_failed"}}
    assert source_watch.confirmed_changes([_check(1, "feed_failed")], [5], history) == []


def test_message_lists_alarms_and_recoveries_without_dashes():
    changes = [source_watch.Change(13, "LNG Industry", "ok", "feed_failed", "код 404", 1),
               source_watch.Change(96, "КазМунайГаз", "feed_empty", "ok", "", 2)]
    text = source_watch.message(changes, NOW)
    assert "1. LNG Industry: лента не открывается: код 404" in text
    assert "Снова работает (1):\n1. КазМунайГаз" in text
    assert not re.search("[–—]", text)
    long = [source_watch.Change(i, f"Источник {i}", "ok", "silent", "x" * 200, i) for i in range(100)]
    assert len(source_watch.message(long, NOW)) <= source_watch.MESSAGE_LIMIT + 2


def test_alarm_goes_to_the_log_and_to_admins_only_with_the_flag(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(background_jobs, "enqueue", lambda kind, payload, **kw: calls.append((kind, kw)) or {"id": 1})
    change = [source_watch.Change(13, "LNG Industry", "ok", "feed_failed", "код 404", 1)]

    monkeypatch.setattr(source_watch, "NOTIFY_ENABLED", False)
    assert source_watch.notify(change, NOW) is None
    assert "ТРЕВОГА source-watch: #13 LNG Industry" in capsys.readouterr().out
    assert calls == []

    monkeypatch.setattr(source_watch, "NOTIFY_ENABLED", True)
    assert source_watch.notify(change, NOW) == {"id": 1}
    assert calls == [(source_watch.KIND, {"queue_name": lanes.NOTIFY, "execution_region": "external",
                                          "capability": None})]


def test_notify_kind_is_served_only_by_new_nl_builds(monkeypatch):
    assert source_watch.KIND in lanes.EXTERNAL_LANES[lanes.NOTIFY]
    assert contract.CONTRACT >= 15
    assert contract.required_contract(source_watch.KIND, {}) == 15
    assert external_worker._handler(source_watch.KIND) is source_watch.send_notification
    with pytest.raises(RuntimeError):
        background_jobs._HANDLERS[source_watch.KIND]({"text": "x"}, 1)

    from oiltech_digest import admission

    monkeypatch.setattr(admission, "send_notification", lambda payload, heartbeat=None: {"admission_notify": True,
                                                                                          "message_id": 7})
    assert source_watch.send_notification({"text": "x"}) == {source_watch.KIND: True, "message_id": 7}


# --- проход целиком на временной базе -----------------------------------------------------------------------------

def _source(conn, name, **fields):
    columns = {"name": name, "source_type": "News", "url": f"https://{name}.example", "enabled": True,
               "parse_strategy": "rss", "rss_url": f"https://{name}.example/rss", **fields}
    keys = ", ".join(columns)
    return conn.execute(f"INSERT INTO sources ({keys}) VALUES ({', '.join(['%s'] * len(columns))}) RETURNING id",
                        tuple(columns.values())).fetchone()[0]


def _article(conn, source_id, n, collected_at):
    url = f"https://a{source_id}.example/{n}"
    conn.execute("INSERT INTO articles (source_id, title, url, url_key, collected_at, raw_text, language) "
                 "VALUES (%s, %s, %s, %s, %s, 'Text', 'en')",
                 (source_id, f"Статья {n}", url, normalize.url_key(url), collected_at))


def test_watch_run_records_alarms_and_shows_them_on_the_sources_screen(isolated_db, monkeypatch, capsys):
    monkeypatch.setattr(config, "FETCH_EXTERNAL_ENABLED", True)
    monkeypatch.setattr(config, "EXTERNAL_WORKERS_ENABLED", True)
    monkeypatch.setattr(source_watch, "NOTIFY_ENABLED", False)
    now = datetime.now(timezone.utc)
    with connection.get_connection() as conn:
        rss = _source(conn, "lng")
        nl = _source(conn, "jpt", parse_strategy="request", listing_url="https://jpt.example/news",
                     network_region="external")
        archived = _source(conn, "old", enabled=False)
        conn.execute("UPDATE sources SET archived_at = now() WHERE id = %s", (archived,))
        for n in range(8):  # выходит каждый день, последняя статья вчера
            _article(conn, rss, n, now - timedelta(days=n + 1))
            _article(conn, nl, n, now - timedelta(days=n + 1))
        for n in range(3):
            conn.execute("INSERT INTO background_jobs (kind, queue_name, status, payload_json, result_json, finished_at) "
                         "VALUES ('scrape_source', 'external-fetch', 'ok', %s, %s, now() - interval '1 hour')",
                         (Jsonb({"source_id": nl}), Jsonb({"stats": {"listing": "fetch_failed", "listing_candidates": 0}})))
        conn.commit()
    _diagnose(monkeypatch, {"verdict": "rss_fetch_failed", "rss_probe": {"status": 404}})

    first = source_watch.run(force=True)
    assert {c["source_id"]: (c["verdict"], c["path"]) for c in first.checks} == {
        rss: ("feed_failed", "ядро"), nl: ("feed_failed", "NL")}
    assert first.changes == []  # одна проверка ещё не тревога

    second = source_watch.run(force=True)
    assert sorted(c.source_id for c in second.changes) == [rss, nl]
    assert "ТРЕВОГА source-watch" in capsys.readouterr().out
    assert source_watch.run(force=True).changes == []  # объявленное не повторяется

    health = {row["id"]: row for row in repository.source_health_report()}
    assert (health[rss]["verdict"], health[rss]["watch_verdict"], health[rss]["watch_reason"]) == (
        "ok", "feed_failed", "код 404")
    assert health[nl]["watch_reason"] == "на NL не открылась во всех 3 задачах за сутки"
    assert health[archived]["watch_verdict"] is None

    assert source_watch.run(force=True, dry_run=True).checks  # без записи
    with connection.get_connection() as conn:
        assert conn.execute("SELECT count(*) FROM source_watch_checks").fetchone()[0] == 6
        full_run = source_watch_store.last_check_at(conn)
    source_watch.run(source_ids=[rss], force=True)  # ручная проверка одного источника
    with connection.get_connection() as conn:
        assert source_watch_store.last_check_at(conn) == full_run  # суточный шаг она не сдвигает


def test_quiet_site_with_known_newest_item_gives_no_alarm(isolated_db, monkeypatch):
    """Сквозь базу: источник молчит 40 дней, лента открывается, её свежайшая статья у нас есть: тревоги нет."""
    from oiltech_digest import source_watch_pages

    monkeypatch.setattr(source_watch_pages, "measure", lambda source, plan, heartbeat=None: None)  # без сети
    now = datetime.now(timezone.utc)
    with connection.get_connection() as conn:
        source_id = _source(conn, "quiet", parse_strategy="request", listing_url="https://quiet.example/news")
        _article(conn, source_id, 1, now - timedelta(days=40))
        conn.commit()
    newest = f"https://www.a{source_id}.example/1/"  # то же по ключу адреса: схема, www и слэш не в счёт
    _diagnose(monkeypatch, {"verdict": "ok", "candidates": [{"url": newest, "published_at": now - timedelta(days=40)}]})
    check = source_watch.run(force=True, dry_run=True).checks[0]
    assert (check["verdict"], check["reason"].split(":")[0]) == ("ok", "сайт молчит сам")

    _diagnose(monkeypatch, {"verdict": "ok", "candidates": [{"url": "https://quiet.example/news/new",
                                                             "published_at": now - timedelta(days=1)}]})
    assert source_watch.run(force=True, dry_run=True).checks[0]["verdict"] == "silent"

    # Статья, помеченная на удаление, для сбора всё равно знакома: и для сторожа.
    with connection.get_connection() as conn:
        conn.execute("UPDATE articles SET pending_deletion = TRUE WHERE source_id = %s", (source_id,))
        conn.commit()
        assert source_watch_store.collected_url_keys(conn, [normalize.url_key(newest)]) == {normalize.url_key(newest)}


def test_silence_baseline_counts_gaps_between_hours_of_collection(isolated_db):
    now = datetime.now(timezone.utc)
    with connection.get_connection() as conn:
        source_id = _source(conn, "weekly")
        for n in range(6):  # раз в неделю, по две статьи в один проход
            _article(conn, source_id, 2 * n, now - timedelta(days=7 * n + 1))
            _article(conn, source_id, 2 * n + 1, now - timedelta(days=7 * n + 1))
        conn.commit()
        baseline = source_watch_store.silence_baseline(conn)[source_id]
    assert baseline["gaps"] == 5
    assert round(baseline["p90_gap_hours"]) == 7 * 24
    assert source_watch.threshold_days(baseline["p90_gap_hours"], baseline["gaps"]) == 14
