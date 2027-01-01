"""Напоминание «Скоро закроется выпуск»: команда шага и точка списка. Сентябрь закрывается в ночь на 11 октября."""

from __future__ import annotations

import pytest

from oiltech_digest import config
from tests.digest_user_path_support import add_signal, msk
from tests.notifications_support import bell, feed_signal, issue, set_card, sql  # noqa: F401: фикстуры


def strong(bell, key: str, *, band: str = "strong", category: str = "technology", seen: str = "2026-09-12 10:00+03") -> int:
    """Карточка ленты с баллом, видная в витрине своей категории."""
    signal_id = feed_signal(bell.articles[key])
    set_card(signal_id, otbor_decision="accept", signal_category=category, score_band=band, score=80, first_seen_at=seen)
    return signal_id


def past_issue(bell) -> None:
    """Август закрыт с одной отметкой аналитика: он отмечает карточки в выпуск."""
    bell.mark(bell.analyst, "aug", 2026, 8, 25, 10)


def marked_in(month: int, person) -> None:
    """Карточка радара этого месяца, которую человек отметил «в дайджест» в том же месяце."""
    signal_id = add_signal(f"radar-{month}", first_seen=msk(2026, month, 20, 12))
    sql("INSERT INTO signal_marks (signal_id, status, set_by_user_id, updated_at) VALUES (%s, 'digest', %s, %s)",
        (signal_id, person.id, msk(2026, month, 26, 12)))


def test_who_marks_cards_is_reminded_on_the_first_day(bell):
    past_issue(bell)
    strong(bell, "hi")
    strong(bell, "mid", band="useful", category="business")
    strong(bell, "low", band="watch")
    bell.at(2026, 10, 1, 8, 55)
    assert "закрывается выпуск 0" in bell.step()
    bell.at(2026, 10, 1, 9, 30)
    assert "закрывается выпуск 1" in bell.step()

    row = bell.analyst.row("close")
    assert row["title"] == "Выпуск за сентябрь закрывается 10 октября"
    assert row["text"] == "Отмечено 0 карточек. Сильных и полезных в лентах 2, в прошлый выпуск вошло 1."
    assert (row["at"], row["left"], row["until"]) == ("2026-10-01T09:00:00+03:00", "осталось 9 дней", "10 октября")
    assert row["deadline"] == "2026-10-11T00:00:00+03:00"
    assert row["action"] == {"label": "Открыть ленту", "url": "?screen=signal-radar&month=2026-09", "phone": True}
    assert (row["state"], bell.analyst.bell()["count"]) == ("due", 1)
    assert bell.colleague.bell()["items"] == [] and bell.admin.bell()["items"] == []


def test_nobody_marked_two_issues_all_admins_are_reminded(bell):
    bell.at(2026, 10, 1, 9, 30)
    assert "закрывается выпуск 1" in bell.step()
    assert bell.admin.row("close")["state"] == "due"
    assert bell.analyst.bell()["items"] == []


@pytest.mark.parametrize("month, who", [(7, "colleague"), (6, "admin")])
def test_marks_of_two_last_issues_are_looked_at(bell, month, who):
    """Закрыты июль и август: отметка в июле считается, в июне уже нет, и напоминание получают администраторы."""
    marked_in(month, bell.colleague)
    bell.at(2026, 10, 1, 9, 30)
    assert "закрывается выпуск 1" in bell.step()
    assert getattr(bell, who).row("close")["state"] == "due"


def test_who_lost_the_admission_is_not_reminded(bell):
    past_issue(bell)
    sql("UPDATE users SET admitted_at = NULL WHERE id = %s", (bell.analyst.id,))
    bell.at(2026, 10, 1, 9, 30)
    assert "закрывается выпуск 1" in bell.step()
    assert bell.admin.row("close")["state"] == "due"


def test_text_names_the_last_mark_and_what_came_after_it(bell):
    past_issue(bell)
    strong(bell, "hi", seen="2026-09-10 10:00+03")
    strong(bell, "mid", seen="2026-09-20 10:00+03")
    strong(bell, "low", seen="2026-09-25 10:00+03")
    bell.mark(bell.colleague, "hi", 2026, 9, 18, 12)
    bell.at(2026, 10, 1, 9, 30)
    bell.step()
    assert bell.analyst.row("close")["text"] == "Отмечена 1 карточка, последняя 18 сентября. После неё пришли ещё 2 сильные и полезные."


def test_reminder_goes_out_for_who_marked_and_stays_for_the_others(bell):
    past_issue(bell)
    marked_in(8, bell.colleague)
    bell.at(2026, 10, 1, 9, 30)
    assert "закрывается выпуск 2" in bell.step()

    bell.mark(bell.analyst, "hi", 2026, 10, 2, 12)
    bell.at(2026, 10, 2, 12, 1)
    mine, other = bell.analyst.bell(), bell.colleague.bell()
    assert (mine["count"], mine["items"][0]["state"]) == (0, "past")
    assert mine["items"][0]["text"] == "Отмечена 1 карточка. Отмечать можно до 10 октября."
    assert (other["count"], other["items"][0]["state"]) == (1, "due")
    # Снял отметку: дело снова не сделано.
    bell.mark(bell.analyst, "hi", 2026, 10, 2, 13, status="new")
    bell.at(2026, 10, 2, 13, 1)
    assert bell.analyst.row("close")["state"] == "due"


def test_the_repeat_comes_only_to_who_marked_nothing_since_the_first(bell):
    """Отметка до 1-го числа от повтора не освобождает: после первого напоминания человек ничего не сделал."""
    past_issue(bell)
    marked_in(8, bell.colleague)
    bell.mark(bell.colleague, "mid", 2026, 9, 20, 12)
    bell.at(2026, 10, 1, 9, 30)
    bell.step()
    bell.mark(bell.analyst, "hi", 2026, 10, 3, 12)
    bell.at(2026, 10, 8, 8, 59)
    assert "закрывается выпуск 0" in bell.step()
    bell.at(2026, 10, 8, 9, 20)
    assert "закрывается выпуск 1" in bell.step()

    repeat = bell.colleague.row("close")
    assert (repeat["at"], repeat["left"], repeat["state"]) == ("2026-10-08T09:00:00+03:00", "осталось 2 дня", "due")
    assert bell.analyst.row("close")["at"] == "2026-10-01T09:00:00+03:00"


def test_after_the_closing_the_released_issue_takes_the_place(bell):
    past_issue(bell)
    bell.at(2026, 10, 1, 9, 30)
    bell.step()
    bell.mark(bell.colleague, "hi", 2026, 10, 5, 12)
    bell.at(2026, 10, 10, 23, 59)
    assert bell.analyst.row("close")["left"] == "осталось 0 часов"
    bell.at(2026, 10, 11, 0, 0)
    assert bell.analyst.bell()["items"] == []
    bell.at(2026, 10, 11, 8, 30)
    bell.step()
    assert [row["kind"] for row in bell.analyst.bell()["items"]] == ["issue"]


def test_the_step_refreshes_numbers_of_a_burning_reminder(bell):
    past_issue(bell)
    bell.at(2026, 10, 1, 9, 30)
    bell.step()
    assert "Сильных и полезных в лентах 0" in bell.analyst.row("close")["text"]
    strong(bell, "hi")
    bell.at(2026, 10, 1, 10, 30)
    assert "закрывается выпуск 0" in bell.step()
    assert "Сильных и полезных в лентах 1" in bell.analyst.row("close")["text"]


def test_a_mark_between_steps_never_gives_a_wrong_number(bell):
    """Отметку поставили после шага: сколько пришло после неё, ещё не посчитано, и текст об этом молчит."""
    past_issue(bell)
    strong(bell, "mid", seen="2026-09-20 10:00+03")
    bell.mark(bell.colleague, "hi", 2026, 9, 18, 12)
    bell.at(2026, 10, 1, 9, 30)
    bell.step()
    assert bell.analyst.row("close")["text"] == "Отмечена 1 карточка, последняя 18 сентября. После неё пришла ещё 1 сильная или полезная."
    bell.mark(bell.colleague, "low", 2026, 10, 1, 10)
    bell.at(2026, 10, 1, 10, 1)
    assert bell.analyst.row("close")["text"] == "Отмечены 2 карточки, последняя 1 октября."


def test_the_closing_day_may_be_moved_inside_the_window(bell, monkeypatch):
    """День закрытия сменили после напоминания: заголовок, остаток срока и конец строки идут за ним."""
    past_issue(bell)
    bell.at(2026, 10, 1, 9, 30)
    bell.step()
    monkeypatch.setattr(config, "FEED_ROLLOVER_DAY", 15)
    bell.at(2026, 10, 5, 12)
    row = bell.analyst.row("close")
    assert (row["title"], row["until"], row["left"]) == (
        "Выпуск за сентябрь закрывается 14 октября", "14 октября", "осталось 9 дней")
    strong(bell, "hi")
    bell.at(2026, 10, 11, 12)
    bell.step()
    assert "Сильных и полезных в лентах 1" in bell.analyst.row("close")["text"]
    monkeypatch.setattr(config, "FEED_ROLLOVER_DAY", 11)
    assert bell.analyst.rows("close") == []


def test_an_early_closing_leaves_no_room_for_the_repeat(bell, monkeypatch):
    monkeypatch.setattr(config, "FEED_ROLLOVER_DAY", 3)
    past_issue(bell)
    bell.at(2026, 10, 2, 23, 30)
    assert "закрывается выпуск 1" in bell.step()
    row = bell.analyst.row("close")
    assert (row["title"], row["at"]) == ("Выпуск за сентябрь закрывается 2 октября", "2026-10-01T09:00:00+03:00")
    bell.at(2026, 10, 3, 0, 0)
    assert bell.analyst.bell()["items"] == []


def test_a_missed_reminder_is_caught_up_until_the_closing(bell):
    past_issue(bell)
    bell.at(2026, 10, 9, 15)
    assert "закрывается выпуск 2" in bell.step()
    assert [row["at"] for row in bell.analyst.rows("close")] == ["2026-10-08T09:00:00+03:00"]
