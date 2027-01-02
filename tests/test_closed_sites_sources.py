"""Скрипт возврата источников: имена совпадают с реестром, архив снимается только у названных, повтор ничего не меняет."""

from pathlib import Path

from oiltech_digest.db import connection, mac_collector_store
from oiltech_digest.ingestion import source_overrides
from tests.mac_collector_support import sql

SCRIPT = (Path(__file__).resolve().parents[1] / "scripts" / "sources" / "closed-sites-sources.sql").read_text(encoding="utf-8")
ARCHIVED = {"Hart Energy": "Media", "CNPC": "Company / NOC", "CNPC / 中国石油": "RSS", "Halliburton": "Company", "Baker Hughes": "Company",
            "Weatherford": "Company", "NOV": "Company", "Subsea7": "Company", "Saudi Aramco": "Company / NOC",
            "QatarEnergy": "Company / NOC", "S&P Global Commodity Insights": "Analytics", "BCG Energy": "Consulting / Strategy",
            "IOGP Safety": "RSS", "Сколково Energy": "Analytics",
            "Deloitte Energy, Resources & Industrials": "Consulting / Analytics"}
NEW = {"Neftegaz.RU, журнал: нефтесервис", "Neftegaz.RU, журнал: бурение", "TotalEnergies USA", "JPT: The Way Ahead"}


def _run():
    with connection.get_connection() as conn:
        conn.execute(SCRIPT)
        conn.commit()


def _state():
    return sql("SELECT name, enabled, archived_at IS NULL, collect_since::date::text, network_region, parse_strategy, listing_url "
               "FROM sources ORDER BY name")


def test_sources_come_back_with_their_settings_and_only_once(isolated_db):
    for name, kind in {**ARCHIVED, "TechCrunch": "Tech"}.items():
        sql("INSERT INTO sources (name, source_type, url, enabled, archived_at, parse_strategy, network_region) "
            "VALUES (%s, %s, 'https://x.example', FALSE, now(), 'playwright', 'external')", (name, kind))
    sql("INSERT INTO sources (name, source_type, url, enabled, parse_strategy, network_region) "
        "VALUES ('PetroChina / 中国石油股份', 'RSS', 'https://x.example', TRUE, 'playwright', 'external')")

    _run()
    source_overrides.apply_overrides()
    first = _state()
    _run()
    again = source_overrides.apply_overrides()

    assert _state() == first and again["changed"] == 0
    rows = {row[0]: row for row in first}
    assert set(rows) == set(ARCHIVED) | NEW | {"TechCrunch", "PetroChina / 中国石油股份"}
    assert rows["TechCrunch"][1:3] == (False, False)
    for name in set(ARCHIVED) | NEW | {"PetroChina / 中国石油股份"}:
        settings = source_overrides.SOURCE_OVERRIDES[name]
        assert rows[name][1:3] == (True, True), name
        assert rows[name][4:6] == (settings.get("network_region", rows[name][4]), settings["parse_strategy"]), name
        assert rows[name][4] != "external", f"{name}: остался маршрут через NL"
    assert {source["name"] for source in mac_collector_store.sources()} == {
        "QatarEnergy", "Deloitte Energy, Resources & Industrials", "JPT: The Way Ahead"}


def test_feeds_without_dates_have_no_start_date(isolated_db):
    """У ленты без дат граница начала сбора открывала бы старые статьи на каждом проходе."""
    for name, kind in ARCHIVED.items():
        sql("INSERT INTO sources (name, source_type, enabled, archived_at) VALUES (%s, %s, FALSE, now())", (name, kind))
    _run()
    undated = {row[0] for row in sql("SELECT name FROM sources WHERE collect_since IS NULL")}
    assert undated == {"Сколково Energy", "Deloitte Energy, Resources & Industrials", "Neftegaz.RU, журнал: нефтесервис",
                       "Neftegaz.RU, журнал: бурение", "JPT: The Way Ahead"}
