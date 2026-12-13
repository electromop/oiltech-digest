"""Очередь сообщений бота: итог по материалу и выход выпуска лично связанным учёткам (с тихими часами по их часовому
поясу), сводка недели в группы раз в неделю после среза. Бот забирает очередь сам и отвечает итогом."""

from datetime import datetime, timedelta

import pytest

from oiltech_digest import bot_outbox
from oiltech_digest.feed_window import MSK
from tests.bot_support import ADMIN_TG, MEMBER_TG, bot, channel, post, ready, issue  # noqa: F401: фикстуры
from tests.test_admission import _sql


def at(monkeypatch, *moment):
    monkeypatch.setattr(bot_outbox, "_now", lambda: datetime(*moment, tzinfo=MSK))


def claim():
    response = post("/api/external-worker/bot/outbox/claim", limit=20)
    assert response.status_code == 200, response.text
    return response.json()["items"]


def done(item_id, status="sent", result=None):
    response = post(f"/api/external-worker/bot/outbox/{item_id}", {"status": status, "result": result or {}})
    assert response.status_code == 200, response.text


def material(bot_fixture, *, outcome="accept"):
    """Материал участника из кабинета, по которому «Отбор» уже решил."""
    from oiltech_digest import cabinet_materials
    from oiltech_digest.db import connection

    row, _created = cabinet_materials.submit(
        {"id": bot_fixture["colleague"].id, "display_name": "Мария"},
        {"kind": "event", "title": "Буровой подрядчик сменил владельца",
         "description": "Сделка закрыта в ноябре, новый владелец обещает расширить флот.", "companies": [],
         "verdict": "approved"})
    with connection.get_connection() as conn:
        signal = conn.execute("SELECT signal_id FROM colleague_materials WHERE id = %s", (row["id"],)).fetchone()[0]
    if outcome == "accept":
        _sql("UPDATE signals SET otbor_decision = 'accept', signal_category = 'business' WHERE id = %s", (signal,))
    return int(row["id"])


def test_material_outcome_goes_to_the_linked_author_once(bot, monkeypatch):
    at(monkeypatch, 2026, 9, 29, 12, 0)
    material_id = material(bot)

    [item] = claim()
    assert item["kind"] == "material_outcome" and item["tg_user_id"] == MEMBER_TG
    assert f"№{material_id}" in item["payload"]["text"] and "взят на платформу" in item["payload"]["text"]
    assert item["name"] == "Мария" and "@" not in str(item)

    assert claim() == []  # взят ботом: второй раз не выдаётся, пока не истёк срок
    done(item["id"])
    assert claim() == []


def test_quiet_hours_of_the_author_hold_the_message_till_morning(bot, monkeypatch):
    _sql("UPDATE users SET timezone = 'Asia/Vladivostok' WHERE id = %s", (bot["colleague"].id,))
    at(monkeypatch, 2026, 9, 29, 17, 0)  # во Владивостоке полночь
    material(bot)

    assert claim() == []
    at(monkeypatch, 2026, 9, 30, 1, 30)  # во Владивостоке 8:30
    assert [item["kind"] for item in claim()] == ["material_outcome"]


def test_failed_delivery_is_retried_and_undeliverable_is_closed(bot, monkeypatch):
    at(monkeypatch, 2026, 9, 29, 12, 0)
    material(bot)
    [item] = claim()
    done(item["id"], "failed")
    [again] = claim()
    assert again["id"] == item["id"]
    done(again["id"], "undeliverable")
    assert claim() == []


def test_weekly_summary_goes_to_groups_once_after_the_slice(channel, monkeypatch):
    first = ready(channel["a"]["hi"], score=88)
    ready(channel["a"]["mid"], band="useful", score=70)
    _sql("UPDATE signals SET first_seen_at = '2026-09-23 10:00+03' WHERE id IN (SELECT id FROM signals)")

    at(monkeypatch, 2026, 9, 28, 8, 0)  # понедельник до среза (09:00)
    assert [item for item in claim() if item["kind"] == "weekly_summary"] == []
    at(monkeypatch, 2026, 9, 28, 10, 0)
    [summary] = [item for item in claim() if item["kind"] == "weekly_summary"]
    assert summary["audience"] == "groups" and summary["tg_user_id"] is None
    payload = summary["payload"]
    assert payload["label"] == "21-27 сентября" and payload["strong"] == 1 and payload["useful"] == 1
    assert [card["id"] for card in payload["cards"]][0] == first
    assert set(payload["cards"][0]) == {"id", "title", "theme_code", "hashtag", "score", "band"}
    done(summary["id"], result={"posts": [{"chat_id": -100500, "message_id": 77}]})

    at(monkeypatch, 2026, 9, 29, 10, 0)
    assert [item for item in claim() if item["kind"] == "weekly_summary"] == []
    # Через неделю новая сводка знает, какую закреплённую открепить.
    _sql("UPDATE signals SET first_seen_at = '2026-09-30 10:00+03' WHERE id = %s", (first,))
    at(monkeypatch, 2026, 10, 5, 10, 0)
    [next_week] = [item for item in claim() if item["kind"] == "weekly_summary"]
    assert next_week["payload"]["unpin"] == [{"chat_id": -100500, "message_id": 77}]


@pytest.mark.parametrize("hour, expected", [(10, 1), (50, 0)])
def test_issue_release_is_announced_to_linked_people_right_after_the_month_closes(bot, monkeypatch, hour, expected):
    from oiltech_digest import downloads

    monkeypatch.setattr(downloads, "closed_issues", lambda: [{"month": "2026-08", "label": "Август 2026",
                                                              "materials": 3}])
    from oiltech_digest import config

    closes = datetime(2026, 9, config.FEED_ROLLOVER_DAY, tzinfo=MSK)  # август закрывается в день смены окна
    monkeypatch.setattr(bot_outbox, "_now", lambda: closes + timedelta(hours=hour))
    items = [item for item in claim() if item["kind"] == "issue_released"]
    assert len(items) == expected * 2  # участник и администратор
    if expected:
        assert {item["payload"]["month"] for item in items} == {"2026-08"}


def test_message_queued_by_day_and_taken_at_night_waits_for_the_morning(bot, monkeypatch):
    # Тихие часы проверяются и при выдаче: бот, забравший очередь ночью, не пишет человеку до утра.
    material(bot)
    bot_outbox.produce(datetime(2026, 9, 29, 21, 0, tzinfo=MSK))
    at(monkeypatch, 2026, 9, 29, 23, 0)
    assert claim() == []
    at(monkeypatch, 2026, 9, 30, 8, 5)
    assert [item["kind"] for item in claim()] == ["material_outcome"]


def test_retry_tells_the_bot_where_the_personal_message_already_went(bot, monkeypatch):
    at(monkeypatch, 2026, 9, 29, 12, 0)
    material(bot)
    [item] = claim()
    assert item["done_groups"] == []
    done(item["id"], "failed", {"private": "failed", "groups": [-100500]})
    [again] = claim()
    assert again["id"] == item["id"] and again["done_groups"] == [-100500]


def _kicks():
    return [item for item in claim() if item["kind"] == "channel_kick"]


def test_unlinking_telegram_removes_the_number_from_the_channel_once(bot, monkeypatch):
    from oiltech_digest.db import telegram_links_store

    at(monkeypatch, 2026, 9, 29, 12, 0)
    assert telegram_links_store.unlink(bot["colleague"].id) is True
    [kick] = _kicks()
    assert kick["audience"] == "channel" and kick["payload"] == {"tg_user_id": MEMBER_TG}
    done(kick["id"])
    assert _kicks() == []


def test_revoked_admission_and_own_password_change_remove_from_the_channel_unless_linked_again(bot, monkeypatch):
    from oiltech_digest import admission

    at(monkeypatch, 2026, 9, 29, 12, 0)
    admission.revoke(bot["admin"].id)
    _sql("INSERT INTO telegram_links (user_id, tg_user_id) VALUES (%s, %s)", (bot["admin"].id, ADMIN_TG))
    assert _kicks() == []  # номер снова связан до выдачи: исключать не нужно

    admission.after_own_password_change(bot["colleague"].id, None)
    assert [kick["payload"] for kick in _kicks()] == [{"tg_user_id": MEMBER_TG}]
