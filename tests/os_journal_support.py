"""Общее для тестов журнала ОС: отметки людей, карточки обеих витрин, журнал, настройки контура и прежнее предложение
по карточке, как его заводил прежний недельный разбор ОС. Сами тесты: test_os_journal_api.py (HTTP API на тестовой
базе) и test_os_journal_slice.py (срез командой feedback-slice и решения по прежним предложениям).
"""

from __future__ import annotations

from datetime import datetime

from oiltech_digest.feed_window import MSK
from tests.digest_user_path_support import feed_signal, set_card


def mark(person, signal_id: int, **fields) -> dict:
    """Отметка ОС с карточки, как её шлёт форма."""
    response = person.post("/api/signals/feedback", json={"signal_id": signal_id, "comment": "", **fields})
    assert response.status_code == 200, response.text
    return response.json()


def card(signal_id: int, *, category: str = "business", **fields) -> int:
    """Карточка после «Отбора»: принята, категория витрины, карточка и баллы есть."""
    set_card(signal_id, otbor_decision="accept", signal_category=category, card_recipe={"agent": "signal_card"},
             **fields)
    return signal_id


def business(article_id: int, **fields) -> int:
    """Сигнал ленты статьи в бизнес-ленте, принятый «Отбором»."""
    return card(feed_signal(article_id), **fields)


def journal(person, **params) -> list[dict]:
    response = person.get("/api/feedback-journal", params={"limit": 200, **params})
    assert response.status_code == 200, response.text
    return response.json()["entries"]


def entry(person, key: str) -> dict:
    [found] = [one for one in journal(person) if one["key"] == key]
    return found


def cards(person, showcase: str = "business") -> dict[int, dict]:
    response = person.get("/api/signals", params={"limit": 200, "showcase": showcase, "month": "all"})
    assert response.status_code == 200, response.text
    return {row["id"]: row for row in response.json()}


def settings(person, **values) -> dict:
    """Настройки контура ОС: с экрана сняты, меняет их команда на сервере (тот же путь, что cli feedback-settings).
    person: кто меняет (для истории настроек)."""
    from oiltech_digest import feedback_settings

    return feedback_settings.save(values, author="test")


def today_settings(person) -> dict:
    """Срез по расписанию сегодня с полуночи по Москве: шаг планировщика возьмёт его на этом же цикле."""
    return settings(person, slice_weekday=str(datetime.now(MSK).isoweekday()), slice_time="00:00")


def old_proposal(signal_id: int, field: str, value, event_ids: list[int], quote: str, *, slice_id=None) -> int:
    """Прежнее предложение по карточке, которое ещё ждёт решения (решается как раньше), записанное так, как его писал
    прежний недельный разбор ОС; номер."""
    from oiltech_digest import feedback_card_proposals, feedback_changes
    from oiltech_digest.db import connection, feedback_store

    card = feedback_store.review_cards([signal_id])[signal_id]
    change = feedback_card_proposals.change(field, value, card, quote=quote, event_ids=event_ids)
    with connection.get_connection() as conn:
        action_id = feedback_store.create_action(
            feedback_store.PROPOSAL, feedback_store.PENDING, signal_id=signal_id, slice_id=slice_id,
            event_ids=event_ids, quote=quote, agents=[feedback_changes.FIELDS[field].agent],
            author=feedback_card_proposals.AUTHOR, details={"changes": [change], "model": "gpt-6-sol"}, conn=conn)
        if slice_id is not None:
            feedback_store.add_proposals(int(slice_id), 1, conn=conn)
        conn.commit()
    return action_id
