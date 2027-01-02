"""Уведомления о выпуске: команда шага и точка списка на тестовой базе."""

from __future__ import annotations

from oiltech_digest import config
from tests.notifications_support import bell, feed_signal, issue, set_card, sql  # noqa: F401: фикстуры


def test_everyone_admitted_learns_that_the_issue_is_out(bell):
    for key in ("hi", "mid", "sep"):
        bell.mark(bell.analyst, key, 2026, 9, 20, 10)
    set_card(feed_signal(bell.articles["mid"]), signal_category="business")

    bell.at(2026, 10, 11, 7, 50)
    assert "вышел выпуск 0" in bell.step()
    bell.at(2026, 10, 11, 8, 20)
    assert "вышел выпуск 3" in bell.step()

    for person in (bell.analyst, bell.colleague, bell.admin):
        answer = person.bell()
        [row] = answer["items"]
        assert (row["kind"], row["title"]) == ("issue", "Вышел выпуск за сентябрь")
        assert row["text"] == "В нём 3 материала, 2 о технологиях и 1 о бизнесе."
        assert row["at"] == "2026-10-11T08:00:00+03:00"
        assert row["action"] == {"label": "Открыть выпуск", "url": "?screen=digest&month=2026-09", "phone": True}
        assert (row["state"], answer["count"]) == ("new", 1)


def test_an_issue_of_one_section_names_only_it(bell):
    bell.mark(bell.analyst, "hi", 2026, 9, 20, 10)
    bell.at(2026, 10, 11, 9)
    bell.step()
    assert bell.analyst.row("issue")["text"] == "В нём 1 материал о технологиях."


def test_an_empty_issue_gives_no_notification(bell):
    bell.at(2026, 10, 11, 9)
    assert "вышел выпуск 0" in bell.step()
    assert bell.analyst.bell()["items"] == []


def test_a_late_step_catches_up_for_a_week_and_keeps_the_planned_moment(bell):
    bell.mark(bell.analyst, "hi", 2026, 9, 20, 10)
    bell.at(2026, 10, 18, 8)
    assert "вышел выпуск 0" in bell.step()
    bell.at(2026, 10, 18, 7, 59)
    assert "вышел выпуск 3" in bell.step()
    assert bell.analyst.row("issue")["at"] == "2026-10-11T08:00:00+03:00"


def test_the_late_step_catches_up_over_the_end_of_the_month(bell, monkeypatch):
    """Месяц закрывается 28-го, а шаг простоял до 2-го числа следующего: о выпуске всё ещё сказано."""
    monkeypatch.setattr(config, "FEED_ROLLOVER_DAY", 28)
    bell.mark(bell.analyst, "aug", 2026, 8, 25, 10)
    bell.at(2026, 10, 2, 9)
    assert "вышел выпуск 3" in bell.step()
    assert bell.analyst.row("issue")["title"] == "Вышел выпуск за август"


def test_recipients_are_chosen_once(bell):
    """Кого допустили после события, тот его не получает, даже если шаг ещё догоняет пропущенное."""
    sql("UPDATE users SET admitted_at = NULL WHERE id = %s", (bell.colleague.id,))
    bell.mark(bell.analyst, "hi", 2026, 9, 20, 10)
    bell.at(2026, 10, 11, 9)
    assert "вышел выпуск 2" in bell.step()
    sql("UPDATE users SET admitted_at = now() WHERE id = %s", (bell.colleague.id,))
    assert "вышел выпуск 0" in bell.step()
    assert bell.colleague.bell()["items"] == [] and bell.analyst.bell()["count"] == 1
