"""Уведомление «Неполадки источников»: команда шага и точка списка. Понедельник 21 сентября 2026."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import re

import pytest

from oiltech_digest import source_watch
from oiltech_digest.feed_window import MSK
from tests.notifications_support import bell, issue, sql  # noqa: F401: фикстуры

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def launched(bell):  # noqa: F811: фикстура
    bell.since("2026-09-10")


def source(name: str, *, enabled: bool = True) -> int:
    sql("INSERT INTO sources (name, source_type, url, enabled, parse_strategy) VALUES (%s, 'Media', %s, %s, 'rss')",
        (name, f"https://{abs(hash(name))}.example", enabled))
    return sql("SELECT max(id) FROM sources")[0][0]


def checks(source_id: int, *days: tuple[int, str] | tuple[int, str, bool]) -> None:
    """Проверки сторожа: день сентября, вердикт и подтвердила ли эта проверка смену вердикта."""
    for day, verdict, *confirmed in days:
        sql("INSERT INTO source_watch_checks (source_id, checked_at, verdict, notified) VALUES (%s, %s, %s, %s)",
            (source_id, datetime(2026, 9, day, 7, 20, tzinfo=MSK), verdict, bool(confirmed and confirmed[0])))


def broken(name: str, verdict: str = "feed_failed", *, first: int = 15) -> int:
    """Источник, чью тревогу подтвердила вторая проверка подряд, с неё он не чинился."""
    number = source(name)
    checks(number, (first - 1, "ok"), (first, verdict), (first + 1, verdict, True))
    return number


def test_admins_learn_on_monday_what_is_broken_longer_than_three_days(bell):
    broken("Обзор промысла", "feed_failed", first=15)
    silent = source("Вестник бурения")
    checks(silent, (16, "silent"), (17, "silent", True))
    sql("INSERT INTO articles (source_id, title, url, published_at, collected_at, raw_text, language)"
        " VALUES (%s, 'Последняя', 'https://v.example/1', '2026-08-30 12:00+03', '2026-08-31 12:00+03', 'Текст.', 'ru')", (silent,))
    bell.at(2026, 9, 21, 8, 50)
    assert "неполадки источников 0" in bell.step()
    bell.at(2026, 9, 21, 9, 40)
    assert "неполадки источников 1" in bell.step()

    row = bell.admin.row("sources")
    assert row["title"] == "Неполадки у 2 источников дольше 3 дней"
    assert row["lines"] == [{"name": "Вестник бурения", "state": "молчит с 30 августа"},
                            {"name": "Обзор промысла", "state": "не открывается с 15 сентября"}]
    assert row["text"] == "Всего с тревогой 2."
    assert (row["at"], row["state"]) == ("2026-09-21T09:00:00+03:00", "new")
    assert row["action"] == {"label": "Открыть источники", "url": "?screen=sources&problem=watch", "phone": False}
    assert bell.analyst.bell()["items"] == [] and bell.colleague.bell()["items"] == []


WORDS = {"feed_failed": "не открывается с 15 сентября", "silent": "молчит с 15 сентября",
         "feed_empty": "отдаёт пустую ленту с 15 сентября", "feed_frozen": "лента застыла 15 сентября",
         "feed_misses": "лента пропускает статьи с 15 сентября", "same_text": "один текст у разных статей с 15 сентября",
         "article_drift": "статьи извлекаются иначе с 15 сентября", "layout_changed": "сменилась вёрстка 15 сентября"}


def test_no_alarm_is_left_without_words_here_and_on_the_sources_screen():
    """Тревоги колокольчика, сторожа и фильтра сторожа на экране «Источники» одни и те же."""
    alarms = set(source_watch.VERDICTS) - {source_watch.OK, source_watch.UNKNOWN}
    screen = (ROOT / "frontend/src/features/sources/sourceUtils.ts").read_text(encoding="utf-8")
    block = screen.split("const WATCH", 1)[1].split("\n};", 1)[0]
    assert set(WORDS) == alarms == set(re.findall(r"^  (\w+): \{", block, re.M))


@pytest.mark.parametrize("verdict, state", [*WORDS.items(), ("something_new", "есть неполадка с 15 сентября")])
def test_every_alarm_has_its_words(bell, verdict, state):
    broken("Обзор промысла", verdict)
    bell.at(2026, 9, 21, 9, 40)
    bell.step()
    assert bell.admin.row("sources")["lines"] == [{"name": "Обзор промысла", "state": state}]


def test_three_days_are_counted_from_the_check_that_confirmed_the_alarm(bell):
    fresh = source("Свежая поломка")
    checks(fresh, (18, "feed_failed"), (19, "feed_failed", True))  # подтверждена в субботу, к понедельнику два дня
    bell.at(2026, 9, 21, 9, 40)
    assert "неполадки источников 0" in bell.step()
    # Во вторник три дня прошло, но о ней скажет следующий понедельник.
    bell.at(2026, 9, 22, 12)
    assert "неполадки источников 0" in bell.step()
    bell.at(2026, 9, 28, 9, 40)
    assert "неполадки источников 1" in bell.step()


def test_a_week_without_new_breaks_is_silent_and_a_new_one_lists_all(bell):
    broken("Обзор промысла")
    bell.at(2026, 9, 21, 9, 40)
    bell.step()
    bell.at(2026, 9, 28, 9, 40)
    assert "неполадки источников 0" in bell.step()
    assert bell.admin.row("sources")["at"] == "2026-09-21T09:00:00+03:00"
    broken("Вестник бурения", first=25)
    bell.at(2026, 10, 5, 9, 40)
    assert "неполадки источников 1" in bell.step()
    row = bell.admin.row("sources")
    assert (row["at"][:10], [line["name"] for line in row["lines"]]) == ("2026-10-05", ["Вестник бурения", "Обзор промысла"])


def test_another_alarm_of_the_same_source_is_the_same_break(bell):
    number = broken("Обзор промысла", "silent", first=12)
    bell.at(2026, 9, 21, 9, 40)
    assert "неполадки источников 1" in bell.step()
    checks(number, (22, "feed_empty"), (23, "feed_empty", True))
    bell.at(2026, 9, 28, 9, 40)
    assert "неполадки источников 0" in bell.step()
    # Источник в строке один раз, слово по последней тревоге, день первой тревожной проверки.
    assert bell.admin.row("sources")["lines"] == [{"name": "Обзор промысла", "state": "отдаёт пустую ленту с 12 сентября"}]


def test_repaired_source_leaves_the_row_and_the_last_one_takes_the_row_away(bell):
    first, second = broken("Обзор промысла"), broken("Вестник бурения", first=14)
    bell.at(2026, 9, 21, 9, 40)
    bell.step()
    checks(first, (22, "ok"))
    assert len(bell.admin.row("sources")["lines"]) == 2  # одна удачная проверка ещё не починка
    checks(first, (23, "ok", True))
    row = bell.admin.row("sources")
    assert (row["title"], [line["name"] for line in row["lines"]]) == ("Неполадки у 1 источника дольше 3 дней", ["Вестник бурения"])
    checks(second, (22, "ok"), (23, "ok", True))
    assert bell.admin.rows("sources") == []


def test_broken_again_after_the_repair_is_a_new_break(bell):
    number = broken("Обзор промысла", first=12)
    bell.at(2026, 9, 21, 9, 40)
    bell.step()
    checks(number, (22, "ok"), (23, "ok", True), (24, "feed_failed"), (25, "feed_failed", True))
    bell.at(2026, 9, 26, 12)
    assert bell.admin.rows("sources") == []
    bell.at(2026, 9, 28, 9, 40)
    assert "неполадки источников 1" in bell.step()
    assert bell.admin.row("sources")["lines"][0]["state"] == "не открывается с 24 сентября"


def test_a_failed_check_is_not_an_alarm_and_does_not_end_the_break(bell):
    never = source("Проверка падала")
    checks(never, (14, "unknown"), (15, "unknown"), (16, "unknown"))
    number = source("Обзор промысла")
    checks(number, (13, "ok"), (14, "unknown"), (15, "feed_failed"), (16, "feed_failed", True), (20, "unknown"))
    bell.at(2026, 9, 21, 9, 40)
    bell.step()
    row = bell.admin.row("sources")
    assert row["lines"] == [{"name": "Обзор промысла", "state": "не открывается с 15 сентября"}]
    assert row["text"] == "Всего с тревогой 0."  # последняя проверка упала: и «Источники» такой источник не показывают


def test_alarm_confirmed_before_the_launch_is_not_reported(bell):
    bell.since("2026-09-17")
    broken("Старая поломка", first=13)
    bell.at(2026, 9, 21, 9, 40)
    assert "неполадки источников 0" in bell.step()
    broken("Новая поломка", first=17)
    assert "неполадки источников 1" in bell.step()
    row = bell.admin.row("sources")
    assert ([line["name"] for line in row["lines"]], row["text"]) == (["Новая поломка"], "Всего с тревогой 2.")


def test_switched_off_and_archived_sources_are_not_in_the_row(bell):
    off, archived, kept = broken("Выключенный"), broken("Архивный"), broken("Обзор промысла")
    bell.at(2026, 9, 21, 9, 40)
    bell.step()
    sql("UPDATE sources SET enabled = FALSE WHERE id = %s", (off,))
    sql("UPDATE sources SET archived_at = now() WHERE id = %s", (archived,))
    row = bell.admin.row("sources")
    assert ([line["name"] for line in row["lines"]], row["text"]) == (["Обзор промысла"], "Всего с тревогой 1.")
    assert kept


def test_five_names_and_the_rest_by_number(bell):
    for n in range(7):
        broken(f"Источник {n}", first=11 + n % 5)
    bell.at(2026, 9, 21, 9, 40)
    bell.step()
    row = bell.admin.row("sources")
    assert row["title"] == "Неполадки у 7 источников дольше 3 дней"
    assert (len(row["lines"]), row["text"]) == (5, "Ещё у 2 источников. Всего с тревогой 7.")


def test_total_is_what_the_sources_screen_shows_with_the_watch_filter(bell):
    broken("Обзор промысла")
    checks(source("Разовый сбой"), (20, "ok"), (21, "feed_failed"))
    broken("Выключенный")
    sql("UPDATE sources SET enabled = FALSE WHERE name = 'Выключенный'")
    bell.at(2026, 9, 21, 9, 40)
    bell.step()
    enabled = {one["id"] for one in bell.admin.get("/api/sources?limit=500").json() if one["enabled"] and not one["archived_at"]}
    on_screen = [one for one in bell.admin.get("/api/source-health?limit=500").json()
                 if one["id"] in enabled and one["watch_verdict"] not in (None, "ok", "unknown")]
    assert bell.admin.row("sources")["text"] == f"Всего с тревогой {len(on_screen)}." and len(on_screen) == 2


def test_who_lost_the_admin_role_stops_seeing_it(bell):
    broken("Обзор промысла")
    bell.at(2026, 9, 21, 9, 40)
    bell.step()
    assert bell.admin.bell()["count"] == 1
    sql("UPDATE users SET role = 'user' WHERE id = %s", (bell.admin.id,))
    sql("UPDATE users SET role = 'admin' WHERE id = %s", (bell.analyst.id,))
    assert (bell.admin.bell()["count"], bell.admin.bell()["items"]) == (0, [])
    assert bell.analyst.bell()["items"] == []  # стал администратором после события
