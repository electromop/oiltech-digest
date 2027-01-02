"""Напоминание «Предложения правил скоро устареют»: команда шага и точка списка. Недельный срез по понедельникам в 9:00,
напоминание в четверг 1 октября 2026 в 10:00, новый список 5 октября."""

from __future__ import annotations

from datetime import datetime

import psycopg
import pytest

from oiltech_digest.db import feedback_store, rule_check_store
from oiltech_digest.feed_window import MSK
from tests.expert_rules_support import checked, decide, proposal
from tests.notifications_support import bell, issue, sql  # noqa: F401: фикстуры
from tests.os_v2_support import mark, marks_contour  # noqa: F401: фикстура
from tests.os_journal_support import business, settings
from tests.otbor_support import contour  # noqa: F401: фикстура

FLOW = {"pct": 12.0, "size": 50, "discrepancies": [{"key": "a"}, {"key": "b"}]}


def waiting_rules(*, good: int = 0, to_label: int = 0, worse: int = 0, unchecked: int = 0) -> list[int]:
    """Предложения одного списка: готовые к согласованию, ждущие разметки, с худшей проверкой и без проверки."""
    found = []
    for agent, count, check in (("otbor", good, {}), ("card", to_label, {"toward": 2, "away": 2, "flow": FLOW}),
                                ("scores", worse, {"toward": 1, "away": 9}), ("dedup", unchecked, None)):
        step = {"otbor": "decision", "card": "theme", "scores": "criteria", "dedup": "same_event"}[agent]
        rules = [proposal(agent, step, f"Правило {agent} {n}.") for n in range(count)]
        if rules and check is not None:
            checked(rules[0], agent, also=tuple(rules[1:]), **check)
        found += rules
    return found


def decided(person, *moment: int) -> None:
    """Администратор отклонил предложение правила в этот день."""
    number = proposal("otbor", "decision", f"Прежнее правило {moment}.")
    assert decide(person, number, "dismiss").status_code == 200
    sql("UPDATE feedback_actions SET created_at = %s WHERE parent_id = %s", (datetime(*moment, tzinfo=MSK), number))


def new_list(*moment: int, carried: int, **more: int) -> None:
    """Недельное сведение записало новый список: прежние предложения без решения устарели. more: expired, сколько из них
    новый список не продолжил (у списков, записанных раньше этого счёта, поля нет)."""
    at = datetime(*moment, tzinfo=MSK)
    number = feedback_store.create_slice(trigger="schedule", status="running", window_from=at, window_to=at,
                                         week_start=at.date())
    sql("UPDATE feedback_actions SET status = 'stale' WHERE kind = 'rule_proposal' AND status = 'pending'")
    feedback_store.finish_slice(number, status="done", details={"rejected": [], "carried": carried, **more})
    sql("UPDATE feedback_slices SET finished_at = %s WHERE id = %s", (at, number))


@pytest.fixture(autouse=True)
def rules_only(bell):  # noqa: F811: фикстура
    """Колокольчик запущен после напоминания о выпуске, которое приходит в тот же день в 9:00: оно здесь не мешает."""
    bell.since("2026-10-01T09:30")


@pytest.fixture()
def two_admins(bell):  # noqa: F811: фикстура
    """Коллега тоже администратор, но правил не решает: решает admin."""
    sql("UPDATE users SET role = 'admin' WHERE id = %s", (bell.colleague.id,))
    decided(bell.admin, 2026, 8, 20, 12)
    return bell


def test_who_decides_rules_is_reminded_four_days_before_the_new_list(two_admins):
    bell = two_admins
    waiting_rules(good=4, to_label=3, worse=2, unchecked=3)
    bell.at(2026, 10, 1, 9, 50)
    assert "предложения правил 0" in bell.step()
    bell.at(2026, 10, 1, 10, 40)
    assert "предложения правил 1" in bell.step()

    row = bell.admin.row("decide")
    assert row["title"] == "Ждут решения 7 предложений правил"
    assert row["text"] == ("В понедельник, 5 октября, в 9:00 придёт новый список, и нерешённые предложения устареют."
                           " Ещё 5 согласовать нельзя.")
    assert (row["at"], row["left"], row["until"]) == ("2026-10-01T10:00:00+03:00", "осталось 3 дня", "5 октября")
    assert row["action"] == {"label": "Решить", "url": "?screen=feedback-journal", "phone": True}
    assert (row["state"], bell.admin.bell()["count"]) == ("due", 1)
    assert bell.colleague.bell()["items"] == [] and bell.analyst.bell()["items"] == []


def test_the_list_takes_one_connection_besides_the_login(two_admins, monkeypatch):
    """Новое соединение с базой стоит дороже самих запросов, а список спрашивает каждая открытая вкладка раз в минуту."""
    bell = two_admins
    waiting_rules(good=2, to_label=1, worse=1)
    bell.at(2026, 10, 1, 10, 40)
    bell.step()
    opened, connect = [], psycopg.connect
    monkeypatch.setattr(psycopg, "connect", lambda *args, **kwargs: opened.append(1) or connect(*args, **kwargs))
    assert bell.admin.row("decide")["state"] == "due"
    assert len(opened) == 2


def test_rows_of_the_check_are_not_carried_with_every_proposal(bell):
    rules = waiting_rules(good=2)
    sql("""UPDATE rule_checks SET details = details || '{"rows": [1, 2]}'""")
    found = rule_check_store.for_proposals(rules)
    assert sorted(found) == sorted(rules) and not any("rows" in one["details"] for one in found.values())


def test_nobody_decided_rules_for_eight_weeks_all_admins_are_reminded(bell):
    sql("UPDATE users SET role = 'admin' WHERE id = %s", (bell.colleague.id,))
    decided(bell.admin, 2026, 8, 5, 12)
    waiting_rules(good=1)
    bell.at(2026, 10, 1, 10, 40)
    assert "предложения правил 2" in bell.step()
    row = bell.colleague.row("decide")
    assert row["title"] == "Ждёт решения 1 предложение правил"
    assert row["text"] == "В понедельник, 5 октября, в 9:00 придёт новый список, и нерешённое предложение устареет."


def test_nothing_to_approve_gives_no_reminder(bell):
    waiting_rules(worse=2, unchecked=1)
    bell.at(2026, 10, 1, 10, 40)
    assert "предложения правил 0" in bell.step()
    assert bell.admin.bell()["items"] == []


def test_participants_edits_are_counted_but_do_not_remind_alone(bell, marks_contour):
    signal_id = business(bell.articles["hi"], region="Россия")
    mark(bell.colleague, signal_id, verdict="approved", attributes={"region": "Европа"})
    bell.at(2026, 10, 1, 10, 40)
    assert "предложения правил 0" in bell.step()
    rules = waiting_rules(good=2)
    assert "предложения правил 1" in bell.step()
    assert bell.admin.row("decide")["title"] == "Ждут решения 2 предложения правил и 1 правка участника"
    for number in rules:
        assert decide(bell.admin, number, "dismiss").status_code == 200
    assert (bell.admin.row("decide")["state"], bell.admin.bell()["count"]) == ("past", 0)


def test_the_reminder_goes_out_for_every_admin_when_one_has_decided(bell):
    sql("UPDATE users SET role = 'admin' WHERE id = %s", (bell.colleague.id,))
    rules = waiting_rules(good=1, worse=1)
    bell.at(2026, 10, 1, 10, 40)
    bell.step()
    assert bell.colleague.bell()["count"] == 1

    assert decide(bell.admin, rules[0], "dismiss").status_code == 200
    row = bell.colleague.row("decide")
    assert (row["title"], row["text"]) == ("Предложения правил разобраны", "Новый список придёт 5 октября. Ещё 1 согласовать нельзя.")
    assert (row["state"], row["action"], bell.colleague.bell()["count"]) == ("past", None, 0)


def test_it_burns_while_proposals_can_be_decided_even_if_the_list_is_late(bell):
    """Час среза прошёл, а список не записан: предложения ещё ждут. Срок тот же, что на экране «Обратная связь»."""
    waiting_rules(good=2)
    bell.at(2026, 10, 1, 10, 40)
    bell.step()
    bell.at(2026, 10, 5, 9, 20)
    late = bell.admin.row("decide")
    assert (late["state"], late["left"]) == ("due", "осталось 0 часов")
    assert late["text"] == "Новый список вот-вот придёт, и нерешённые предложения устареют."
    # Срез прошёл без нового списка (нет новых разметок): предложения остались, срок сдвинулся на неделю.
    feedback_store.create_slice(trigger="schedule", status="done", window_from=bell.now, window_to=bell.now,
                                week_start=bell.now.date(), note="новых разметок нет")
    bell.at(2026, 10, 5, 12)
    row = bell.admin.row("decide")
    assert (row["state"], row["until"], row["left"]) == ("due", "12 октября", "осталось 6 дней")
    assert row["text"].startswith("В понедельник, 12 октября, в 9:00 придёт новый список")


def test_while_the_list_is_being_made_it_is_about_to_come(bell):
    """Срез начат, сведение идёт: список запишут вот-вот, а не через неделю. Задача сведения пропала: ждать следующего."""
    waiting_rules(good=2)
    bell.at(2026, 10, 1, 10, 40)
    bell.step()
    bell.at(2026, 10, 5, 9, 25)
    number = feedback_store.create_slice(trigger="schedule", status="running", window_from=bell.now, window_to=bell.now,
                                         week_start=bell.now.date())
    row = bell.admin.row("decide")
    assert (row["state"], row["left"]) == ("due", "осталось 0 часов")
    assert row["text"] == "Новый список вот-вот придёт, и нерешённые предложения устареют."
    sql("UPDATE feedback_slices SET created_at = now() - interval '1 hour' WHERE id = %s", (number,))
    assert bell.admin.row("decide")["until"] == "12 октября"


def test_a_late_list_does_not_put_out_the_next_reminder(bell):
    """Список понедельника записан только в четверг, после напоминания: оно говорит уже о нём и горит до следующего."""
    waiting_rules(good=3)
    bell.at(2026, 10, 1, 10, 40)
    bell.step()
    new_list(2026, 10, 1, 14, 0, carried=3)
    waiting_rules(good=2)
    bell.at(2026, 10, 1, 15)
    row = bell.admin.row("decide")
    assert (row["state"], row["title"], row["until"]) == ("due", "Ждут решения 2 предложения правил", "5 октября")


@pytest.mark.parametrize("carried, expired, title, text", [
    (12, 7, "Без решения устарело 7 предложений правил", "Новый список пришёл 5 октября, в нём 5 прежних предложений."),
    (3, 1, "Без решения устарело 1 предложение правил", "Новый список пришёл 5 октября, в нём 2 прежних предложения."),
    (1, 0, "Предложения правил перешли в новый список", "Новый список пришёл 5 октября, в нём 1 прежнее предложение."),
])
def test_what_the_new_list_has_taken_over_is_not_expired(bell, carried, expired, title, text):
    waiting_rules(good=carried)
    bell.at(2026, 10, 1, 10, 40)
    bell.step()
    new_list(2026, 10, 5, 9, 30, carried=carried, expired=expired)
    bell.at(2026, 10, 5, 10)
    row = bell.admin.row("decide")
    assert (row["title"], row["text"], row["state"]) == (title, text, "past")


@pytest.mark.parametrize("expired, title", [
    (1, "Без решения устарело 1 предложение правил"), (3, "Без решения устарели 3 предложения правил"),
    (7, "Без решения устарело 7 предложений правил"),
])
def test_a_week_after_the_new_list_the_row_says_how_many_expired(bell, expired, title):
    waiting_rules(good=expired)
    bell.at(2026, 10, 1, 10, 40)
    bell.step()
    new_list(2026, 10, 5, 9, 30, carried=expired)
    bell.at(2026, 10, 5, 10)
    waiting_rules(good=2)  # новый список: свои предложения, к прежней строке они не относятся
    row = bell.admin.row("decide")
    assert (row["title"], row["text"]) == (title, "Новый список пришёл 5 октября.")
    assert (row["state"], row["action"], bell.admin.bell()["count"]) == ("past", None, 0)
    bell.at(2026, 10, 12, 9, 30)
    assert bell.admin.rows("decide") == []
    # Следующий список о прежней строке не говорит.
    new_list(2026, 10, 19, 9, 30, carried=2)
    bell.at(2026, 10, 19, 10)
    assert bell.admin.rows("decide") == []


def test_everything_decided_in_time_is_said_too(bell):
    [rule] = waiting_rules(good=1)
    bell.at(2026, 10, 1, 10, 40)
    bell.step()
    decide(bell.admin, rule, "dismiss")
    new_list(2026, 10, 5, 9, 30, carried=0)
    bell.at(2026, 10, 5, 10)
    assert bell.admin.row("decide")["title"] == "Предложения правил разобраны"
    assert bell.admin.row("decide")["text"] == "Новый список пришёл 5 октября."


def test_decided_without_a_new_list_is_said_for_a_week_only(bell):
    """Всё решено, а нового списка нет: строка говорит об этом ещё неделю после срока."""
    [rule] = waiting_rules(good=1)
    bell.at(2026, 10, 1, 10, 40)
    bell.step()
    decide(bell.admin, rule, "dismiss")
    bell.at(2026, 10, 12, 8, 59)
    assert bell.admin.row("decide")["title"] == "Предложения правил разобраны"
    bell.at(2026, 10, 12, 9, 0)
    assert bell.admin.rows("decide") == []


def test_next_week_brings_a_new_reminder_after_the_removed_one(bell):
    waiting_rules(good=1)
    bell.at(2026, 10, 1, 10, 40)
    bell.step()
    bell.admin.act("remove", [bell.admin.row("decide")["id"]])
    bell.at(2026, 10, 2, 10, 40)
    assert "предложения правил 0" in bell.step()
    assert bell.admin.rows("decide") == []
    bell.at(2026, 10, 8, 10, 40)
    assert "предложения правил 1" in bell.step()
    assert bell.admin.row("decide")["at"] == "2026-10-08T10:00:00+03:00"


def test_the_schedule_comes_from_the_contour_settings(bell):
    settings(None, slice_weekday="3", slice_time="14:30")
    waiting_rules(good=1)
    bell.at(2026, 10, 3, 10, 5)
    assert "предложения правил 1" in bell.step()
    row = bell.admin.row("decide")
    assert row["at"] == "2026-10-03T10:00:00+03:00"
    assert row["text"].startswith("В среду, 7 октября, в 14:30 придёт новый список")
