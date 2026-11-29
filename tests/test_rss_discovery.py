"""Тесты автообнаружения: на инлайн-фикстурах, без сети."""

from oiltech_digest.db import connection
from oiltech_digest.ingestion import rss_discovery

HTML_WITH_LINK = b"""<html><head>
<link rel="alternate" type="application/rss+xml" href="/feed.xml">
</head><body>x</body></html>"""

HTML_NO_LINK = b"<html><head><title>x</title></head><body>y</body></html>"

RSS_SAMPLE = b"""<?xml version="1.0"?>
<rss version="2.0"><channel><title>T</title>
<item><title>A</title><link>https://e.com/a</link>
<pubDate>Wed, 07 May 2026 12:00:00 +0000</pubDate></item>
</channel></rss>"""


def test_links_from_html_found():
    links = rss_discovery._links_from_html(HTML_WITH_LINK, "https://site.com")
    assert "https://site.com/feed.xml" in links


def test_links_from_html_absent():
    assert rss_discovery._links_from_html(HTML_NO_LINK, "https://site.com") == []


def test_links_from_html_broken_does_not_raise():
    assert rss_discovery._links_from_html(b"\x00\x01 not html", "https://site.com") == []


def test_looks_like_feed():
    assert rss_discovery._looks_like_feed(RSS_SAMPLE) is True
    assert rss_discovery._looks_like_feed(HTML_NO_LINK) is False
    assert rss_discovery._looks_like_feed(None) is False
    assert rss_discovery._looks_like_feed(b"") is False


def test_discovery_skips_sources_configured_by_overrides(isolated_db):
    """Источник с явным listing_url НЕ отдаётся автообнаружению RSS.

    Порядок на деплое: bootstrap применяет реестр оверрайдов, а первый же цикл планировщика
    запускает discover-rss (RUN_DISCOVER_ON_START=1 по умолчанию, дальше каждые 24 цикла).
    discover_feed пробует НЕ listing_url, а `url`: то есть главную страницу издания. Если
    главная рекламирует RSS (у федеральных СМИ рекламирует всегда), update_source_rss
    перезаписывает parse_strategy на 'rss' и подставляет ОБЩИЙ фид издания: ровно тот
    мусор, ради которого правился источник (#61). Оверрайд откатывался бы в том же деплое,
    до первого парса, и выглядело бы это как «починили, а в ленте всё так же кот Ларри».

    Тот же довод уже зафиксирован в докстринге get_sources_for_discovery для 'playwright';
    здесь он распространяется на request-источники с ручным листингом.
    """
    from oiltech_digest.db import repository

    with connection.get_connection() as conn:
        overridden_id = conn.execute(
            """INSERT INTO sources (name, source_type, url, parse_strategy, listing_url, enabled)
               VALUES ('РБК Энергетика', 'Media', 'https://www.rbc.ru', 'request',
                       'https://www.rbc.ru/tags/?tag=нефть+и+газ', TRUE) RETURNING id"""
        ).fetchone()[0]
        plain_id = conn.execute(
            """INSERT INTO sources (name, source_type, url, parse_strategy, enabled)
               VALUES ('Обычный источник', 'Media', 'https://example.com', 'request', TRUE)
               RETURNING id"""
        ).fetchone()[0]
        conn.commit()

    candidate_ids = {s["id"] for s in repository.get_sources_for_discovery(only_missing=True)}

    assert overridden_id not in candidate_ids, (
        "источник с ручным listing_url попал в автообнаружение — discover-rss перезапишет "
        "parse_strategy и вернёт общую ленту издания"
    )
    # Источник без ручной настройки автообнаружение по-прежнему видит.
    assert plain_id in candidate_ids


def test_discovery_write_skips_a_source_configured_while_the_step_ran(isolated_db):
    """discover-rss берёт список в начале шага, а пишет позже. Реестр, применённый в это время, дал источнику листинг и
    браузер: запись результата их не трогает. Источник без ручной настройки запись по-прежнему получает."""
    from oiltech_digest.db import repository

    with connection.get_connection() as conn:
        configured_id = conn.execute(
            """INSERT INTO sources (name, source_type, url, parse_strategy, enabled)
               VALUES ('Компания с лентой релизов', 'Company', 'https://example.org', 'request', TRUE) RETURNING id"""
        ).fetchone()[0]
        plain_id = conn.execute(
            """INSERT INTO sources (name, source_type, url, parse_strategy, enabled)
               VALUES ('Обычный сайт', 'Media', 'https://example.net', 'request', TRUE) RETURNING id"""
        ).fetchone()[0]
        conn.commit()
    assert {configured_id, plain_id} <= {s["id"] for s in repository.get_sources_for_discovery(only_missing=True)}

    # Пока шёл поиск лент, реестр применили: у первого источника листинг и браузер.
    with connection.get_connection() as conn:
        conn.execute("UPDATE sources SET parse_strategy = 'playwright', listing_url = 'https://example.org/news' "
                     "WHERE id = %s", (configured_id,))
        conn.commit()

    assert repository.update_source_rss(configured_id, None, "request") is False
    assert repository.update_source_rss(plain_id, "https://example.net/feed", "rss") is True
    with connection.get_connection() as conn:
        rows = dict(conn.execute("SELECT id, parse_strategy FROM sources WHERE id = ANY(%s)",
                                 ([configured_id, plain_id],)).fetchall())
    assert rows == {configured_id: "playwright", plain_id: "rss"}


def test_discover_all_counts_sources_changed_while_the_step_ran(isolated_db, monkeypatch):
    """Шаг целиком: пока искали ленту, одному источнику реестр дал листинг и браузер, другому свою RSS. Оба остаются
    как их настроили, в статистике это пропуски; третий, обычный, получает найденное."""
    with connection.get_connection() as conn:
        ids = {name: conn.execute(
            "INSERT INTO sources (name, source_type, url, parse_strategy, enabled) VALUES (%s, 'Media', %s, 'request', TRUE) "
            "RETURNING id", (name, f"https://{name}.example")).fetchone()[0] for name in ("listing", "feed", "plain")}
        conn.commit()

    def discover_feed(url, timeout):
        with connection.get_connection() as conn:
            if url == "https://listing.example":
                conn.execute("UPDATE sources SET parse_strategy = 'playwright', listing_url = 'https://listing.example/news' "
                             "WHERE id = %s", (ids["listing"],))
            if url == "https://feed.example":
                conn.execute("UPDATE sources SET parse_strategy = 'rss', rss_url = 'https://feed.example/rss' WHERE id = %s",
                             (ids["feed"],))
            conn.commit()
        return None

    monkeypatch.setattr(rss_discovery, "discover_feed", discover_feed)
    stats = rss_discovery.discover_all(only_missing=True, workers=1)

    with connection.get_connection() as conn:
        rows = {row[0]: (row[1], row[2]) for row in conn.execute(
            "SELECT id, parse_strategy, rss_url FROM sources WHERE id = ANY(%s)", (list(ids.values()),)).fetchall()}
    assert rows[ids["listing"]] == ("playwright", None)
    assert rows[ids["feed"]] == ("rss", "https://feed.example/rss")
    assert rows[ids["plain"]] == ("request", None)
    assert (stats["checked"], stats["skipped"], stats["request"]) == (3, 2, 1)
