"""Общее для тестов журнала ОС: отметки людей, карточки обеих витрин, разделы экрана «Обратная связь», настройки контура
и прежнее предложение по карточке. Сами тесты: test_os_journal_api.py (HTTP API на тестовой базе) и test_os_journal_slice.py
(срез командой feedback-slice и прежние предложения).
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


def waiting(person) -> dict:
    """Раздел «Ждут решения»: всё, что ждёт, и решённое с последнего списка правил."""
    response = person.get("/api/feedback-journal/waiting")
    assert response.status_code == 200, response.text
    return response.json()


def decision(person, key: str) -> dict:
    """Решение раздела «Ждут решения» по ключу: «rule:12», «alarm:3», «edit:7»."""
    [found] = [one for one in waiting(person)["decisions"] if one["key"] == key]
    return found


def outcomes(person) -> dict[str, str | None]:
    """Чем кончилось каждое решение раздела; ещё ждёт: None."""
    return {one["key"]: one["outcome"] and one["outcome"]["id"] for one in waiting(person)["decisions"]}


def applied(person, **params) -> list[dict]:
    """Строки раздела «Уже применено»: последняя неделя с изменениями или поиск (q)."""
    response = person.get("/api/feedback-journal/applied", params=params)
    assert response.status_code == 200, response.text
    return response.json()["rows"]


def applied_to(person, signal_id: int) -> dict:
    """Последняя строка «Уже применено» по карточке."""
    rows = applied(person, q=f"№{signal_id}")
    assert rows, f"в «Уже применено» нет строки по карточке №{signal_id}"
    return rows[0]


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


def old_proposal(signal_id: int, field: str, value: dict, event_ids: list[int], quote: str, *, slice_id=None,
                 status: str = "applied", refused: str | None = None, author: str = "admin@example.test") -> int:
    """Прежнее предложение по карточке, записанное так, как его оставили недельный разбор ОС и решение
    администратора; номер. status: applied (согласовано и легло на карточку), approved (согласовано, но не применено:
    refused, причина), stale (решения не было, срок вышел) или pending (решения так и нет). value: колонки поля
    карточки."""
    from oiltech_digest import feedback_changes, feedback_describe
    from oiltech_digest.db import connection, feedback_store

    spec = feedback_changes.FIELDS[field]
    card = feedback_store.review_cards([signal_id])[signal_id]
    changes = [{"field": field, "label": spec.label, "value": value,
                "shown": feedback_describe.display_value(field, value),
                "previous": feedback_describe.display_value(field, {one: card.get(one) for one in spec.columns}),
                "quote": quote, "event_ids": event_ids, "reaction_ids": []}]
    done = ([feedback_changes.apply_card_field(signal_id, field, value, step="Улучшение карточки из журнала ОС")]
            if status == "applied" else [])
    refusals = [{"field": field, "label": spec.label, "reason": refused}] if refused else []
    reason = {"stale_reason": "без решения дольше 30 дней"} if status == "stale" else {}
    with connection.get_connection() as conn:
        action_id = feedback_store.create_action(
            feedback_store.PROPOSAL, status, signal_id=signal_id, slice_id=slice_id, event_ids=event_ids, quote=quote,
            agents=[spec.agent], author="Разбор ОС", conn=conn,
            details={"changes": changes, "model": "gpt-6-sol", **({"refused": refusals} if refusals else {}), **reason})
        if status not in ("stale", "pending"):
            feedback_store.create_action(feedback_store.DECISION, feedback_store.APPROVED, signal_id=signal_id,
                                         parent_id=action_id, author=author, conn=conn)
            feedback_store.create_action(feedback_store.APPLIED, status, signal_id=signal_id, parent_id=action_id,
                                         details={"changes": done, "refused": refusals}, author=author, conn=conn)
        conn.commit()
    return action_id
