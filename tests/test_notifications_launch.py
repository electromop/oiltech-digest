"""Запуск колокольчика одной настройкой, повтор шага, хранение 90 дней и таблицы: команда, точки и сессия."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from oiltech_digest import notifications
from tests.notifications_support import bell, issue, sql  # noqa: F401: фикстуры


def shown_in_session(person) -> bool:
    return person.client.get("/api/auth/me").json()["user"]["notifications"]


def test_empty_setting_hides_the_bell_and_stops_the_step(bell):
    bell.mark(bell.analyst, "hi", 2026, 9, 20, 10)
    bell.at(2026, 10, 11, 9)
    bell.step()
    assert shown_in_session(bell.analyst) is True and bell.analyst.bell()["count"] == 1

    bell.since("")
    assert "колокольчик не запущен" in bell.step()
    assert shown_in_session(bell.analyst) is False
    assert (bell.analyst.bell()["count"], bell.analyst.bell()["items"]) == (0, [])


@pytest.mark.parametrize("since", ["2026-10-11T08:01", "2026-10-11T05:01:00+00:00", "завтра"])
def test_events_before_the_launch_give_nothing(bell, since):
    bell.mark(bell.analyst, "hi", 2026, 9, 20, 10)
    bell.since(since)
    bell.at(2026, 10, 11, 9)
    bell.step()
    assert bell.analyst.bell()["items"] == []


def test_the_event_at_the_moment_of_the_launch_counts(bell):
    bell.mark(bell.analyst, "hi", 2026, 9, 20, 10)
    bell.since("2026-10-11T08:00")
    bell.at(2026, 10, 11, 9)
    bell.step()
    assert bell.analyst.bell()["count"] == 1


def test_until_the_moment_of_the_launch_the_bell_is_off(bell):
    """Дату запуска ставят и заранее: пока она не наступила, колокольчика нет ни в шапке, ни в шаге."""
    bell.since("2099-01-01")
    assert "колокольчик не запущен" in bell.step()
    assert shown_in_session(bell.analyst) is False


def test_a_repeated_step_changes_nothing(bell):
    bell.mark(bell.analyst, "hi", 2026, 9, 20, 10)
    bell.at(2026, 10, 11, 9)
    bell.step()
    before = sql("SELECT * FROM notifications ORDER BY id"), bell.analyst.bell()
    assert "вышел выпуск 0" in bell.step()
    assert (sql("SELECT * FROM notifications ORDER BY id"), bell.analyst.bell()) == before


def test_steps_at_the_same_time_make_each_row_once(bell):
    bell.mark(bell.analyst, "hi", 2026, 9, 20, 10)
    bell.at(2026, 10, 11, 9)
    with ThreadPoolExecutor(4) as pool:
        made = list(pool.map(lambda _n: notifications.step(), range(4)))
    assert [failed for _rows, failed in made] == [[]] * 4
    assert sum(rows["вышел выпуск"] for rows, _failed in made) == 3
    assert sql("SELECT count(*) FROM notifications WHERE kind = 'issue'") == [(3,)]


def test_failure_of_one_kind_does_not_stop_the_others(bell, caplog):
    bell.mark(bell.analyst, "hi", 2026, 9, 20, 10)
    bell.at(2026, 10, 11, 9)
    sql("ALTER TABLE feedback_settings RENAME TO feedback_settings_gone")
    printed = bell.step()
    assert "вышел выпуск 3" in printed
    assert "не заведено, повторит следующий цикл: предложения правил" in printed
    assert "@" not in printed + caplog.text
    sql("ALTER TABLE feedback_settings_gone RENAME TO feedback_settings")
    assert "не заведено" not in bell.step()


def test_rows_older_than_ninety_days_are_cleaned_up(bell, capsys):
    from oiltech_digest import cli

    for days in (89, 91):
        sql("INSERT INTO notifications (user_id, kind, event_key, event_at, data) VALUES"
            " (%s, 'issue', %s, now() - make_interval(days => %s), '{}')", (bell.analyst.id, f"issue:{days}", days))
        sql("INSERT INTO notification_memory (kind, subject, state, noted_at) VALUES"
            " ('event', %s, 'issue', now() - make_interval(days => %s)), ('material', %s, 'accept:', now() - make_interval(days => %s))",
            (f"issue:{days}", days, str(days), days))
    cli.main(["maintenance-cleanup"])
    assert "notifications=1" in capsys.readouterr().out
    assert sql("SELECT event_key FROM notifications") == [("issue:89",)]
    # Память об итогах и поломках остаётся: без неё старое решение пришло бы снова.
    assert sql("SELECT kind, subject FROM notification_memory ORDER BY kind, subject") == [
        ("event", "issue:89"), ("material", "89"), ("material", "91")]


def test_the_step_is_in_the_scheduler_cycle_after_the_source_watch():
    from tests.test_notifications_schema import ROOT

    steps = [line.split('"')[1] for line in (ROOT / "scripts/docker-scheduler.sh").read_text(encoding="utf-8").splitlines()
             if line.strip().startswith("run_step ")]
    assert steps.index("source-watch") < steps.index("notifications")
