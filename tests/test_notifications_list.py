"""Список колокольчика: просмотрено, убрать, вернуть, число, предел и доступ. Точки платформы на тестовой базе."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from psycopg.types.json import Jsonb

from oiltech_digest.feed_window import MSK
from tests.notifications_support import Viewer, bell, issue, sql  # noqa: F401: фикстуры


def row(person, kind: str = "issue", *, key: str | None = None, at=datetime(2026, 10, 11, 8, tzinfo=MSK), data=None,
        subject: str = "", due_at=None) -> int:
    """Строка у человека, как её заводит шаг; номер."""
    data = {"month": "2026-09", "technology": 1, "business": 0} if data is None else data
    sql("INSERT INTO notifications (user_id, kind, subject, event_key, event_at, due_at, data) VALUES (%s, %s, %s, %s, %s, %s, %s)",
        (person.id, kind, subject, key or f"{kind}:{at.isoformat()}", at, due_at, Jsonb(data)))
    return sql("SELECT max(id) FROM notifications")[0][0]


@pytest.fixture()
def october(bell):  # noqa: F811: фикстура
    bell.at(2026, 10, 12, 12)
    return bell


def states(answer: dict) -> list[str]:
    return [one["state"] for one in answer["items"]]


def test_seen_goes_out_of_the_number(october):
    number = row(october.analyst)
    before = october.analyst.bell()
    assert (before["count"], states(before)) == (1, ["new"])
    after = october.analyst.act("seen", [number])
    assert (after["count"], states(after)) == (0, ["seen"])
    assert october.analyst.bell() == after


def test_a_row_that_came_while_the_list_was_open_stays_new(october):
    shown = row(october.analyst)
    came = row(october.analyst, at=datetime(2026, 10, 12, 8, tzinfo=MSK))  # сменила прежнюю, пока список был открыт
    answer = october.analyst.act("seen", [shown])
    assert [(one["id"], one["state"]) for one in answer["items"]] == [(came, "new")]


def test_remove_and_restore_give_the_same_list_back(october):
    first = row(october.admin)
    second = row(october.admin, subject="другой", at=datetime(2026, 10, 12, 9, tzinfo=MSK))
    october.admin.act("seen", [first])
    before = october.admin.bell()

    removed = october.admin.act("remove", [first])
    assert first not in [one["id"] for one in removed["items"]]
    assert october.admin.act("remove", [second])["items"] == []
    assert october.admin.act("restore", [first, second]) == before


def test_a_removed_row_does_not_bring_back_the_earlier_one(october):
    row(october.analyst)
    last = row(october.analyst, at=datetime(2026, 10, 12, 8, tzinfo=MSK))
    assert [one["id"] for one in october.analyst.bell()["items"]] == [last]
    assert october.analyst.act("remove", [last])["items"] == []
    october.at(2026, 10, 13, 12)
    assert october.analyst.bell()["items"] == []


def test_the_newest_is_on_top_and_no_more_than_fifty(october, monkeypatch):
    from oiltech_digest import notifications

    monkeypatch.setattr(notifications, "LIMIT", 2)
    start = datetime(2026, 10, 1, 9, tzinfo=MSK)
    numbers = [row(october.analyst, subject=str(n), at=start + timedelta(days=n)) for n in range(3)]
    answer = october.analyst.bell()
    assert [one["id"] for one in answer["items"]] == [numbers[2], numbers[1]]
    assert answer["count"] == 2


def test_many_materials_do_not_push_the_other_kinds_out(october, monkeypatch):
    """Строк о материалах может быть больше предела: лишними считаются они, а не «Вышел выпуск» раньше них."""
    from oiltech_digest import notifications

    monkeypatch.setattr(notifications, "LIMIT", 2)
    released = row(october.analyst, at=datetime(2026, 10, 1, 8, tzinfo=MSK))
    last = [row(october.analyst, subject=str(n), at=datetime(2026, 10, 2 + n, 9, tzinfo=MSK)) for n in range(3)][-1]
    assert [one["id"] for one in october.analyst.bell()["items"]] == [last, released]


# --- Доступ --------------------------------------------------------------------------------------


@pytest.mark.parametrize("path", ["", "/seen", "/remove", "/restore"])
def test_without_login_every_point_answers_401(october, path):
    from fastapi.testclient import TestClient

    from oiltech_digest import api

    client = TestClient(api.app)
    response = client.post(f"/api/notifications{path}", json={"ids": [1]}) if path else client.get("/api/notifications")
    assert response.status_code == 401


def test_a_strange_number_is_passed_like_a_missing_one(october):
    number = row(october.analyst)
    for action in ("seen", "remove", "restore"):
        assert october.colleague.act(action, [number]) == october.colleague.act(action, [10 ** 9])
    assert (october.analyst.bell()["count"], states(october.analyst.bell())) == (1, ["new"])


def test_a_person_restores_only_own_rows(october):
    number = row(october.analyst)
    october.analyst.act("remove", [number])
    october.colleague.act("restore", [number])
    assert october.analyst.bell()["items"] == []


@pytest.mark.parametrize("ids", [list(range(1, 102)), [0], [-1], [2 ** 63], ["abc"], None])
def test_bad_numbers_are_refused(october, ids):
    for action in ("seen", "remove", "restore"):
        assert october.analyst.post(f"/api/notifications/{action}", json={"ids": ids}).status_code == 422


def test_a_hundred_numbers_are_taken(october):
    number = row(october.analyst)
    assert october.analyst.act("seen", [number, *range(10 ** 6, 10 ** 6 + 99)])["count"] == 0


def test_a_request_from_another_site_is_refused(october):
    number = row(october.analyst)
    response = october.analyst.post("/api/notifications/remove", json={"ids": [number]},
                                    headers={"Sec-Fetch-Site": "cross-site"})
    assert response.status_code == 403
    assert october.analyst.bell()["count"] == 1


def test_the_answer_is_not_cached(october):
    number = row(october.analyst)
    assert october.analyst.get("/api/notifications").headers["cache-control"] == "no-store"
    assert october.analyst.post("/api/notifications/seen", json={"ids": [number]}).headers["cache-control"] == "no-store"


def test_an_open_tab_is_not_counted_as_a_visit(october):
    """Открытая вкладка спрашивает список раз в минуту. Временем последнего обращения человека это не считается, нажатие
    считается."""
    def last_visit():
        return sql("SELECT last_seen_at FROM user_sessions WHERE user_id = %s", (october.analyst.id,))[0][0]

    sql("UPDATE user_sessions SET last_seen_at = '2026-10-01' WHERE user_id = %s", (october.analyst.id,))
    before = last_visit()
    october.analyst.bell()
    assert last_visit() == before
    october.analyst.act("seen", [])
    assert last_visit() > before


def test_rows_go_away_with_the_account(october):
    row(october.analyst)
    sql("DELETE FROM users WHERE id = %s", (october.analyst.id,))
    assert sql("SELECT count(*) FROM notifications") == [(0,)]
