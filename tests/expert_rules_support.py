"""Общее для тестов правил эксперта и автопроверки (#190, спека #187): предложение правила в журнале ОС, готовый итог
его автопроверки, решения администратора и набор правил агентов через HTTP API. Сами тесты: test_expert_rules_api.py
(шов 1: HTTP API на тестовой базе), test_expert_rules_agents.py и test_rule_check.py (шов 2: задачи агентов и
автопроверки через внешний воркер с подставной моделью).
"""

from __future__ import annotations

from oiltech_digest import expert_rules, feedback_rules, feedback_weekly
from oiltech_digest.db import connection, expert_rules_store, feedback_store, rule_check_store


def proposal(agent: str, step: str, text: str, *, category: str | None = None, topic: str | None = None,
             kind: str = "new", replaces: tuple[int, ...] = (), event_ids: tuple[int, ...] = (),
             quote: str | None = None) -> int:
    """Предложение правила в журнале ОС, как его пишет недельное сведение; номер."""
    rule = expert_rules.checked_rule(agent, step, category, topic, text, topics=[topic] if topic else [])
    with connection.get_connection() as conn:
        action_id = feedback_rules.create_proposal(rule, rule_kind=kind, replaces=list(replaces),
                                                   event_ids=list(event_ids), quote=quote, slice_id=None,
                                                   author=feedback_weekly.AUTHOR, conn=conn)
        conn.commit()
    return action_id


def checked(action_id: int, agent: str = "card", *, rows: int = 40, toward: int = 6, away: int = 1,
            flow: dict | None = None, status: str = "done", also: tuple[int, ...] = ()) -> int:
    """Готовая проверка набора агента, которая мерила предложение (и also: прочие предложения агента того же
    недельного списка), как её пишет сборка списка: счёт к эталону и от него (по умолчанию 6 к 1: «лучше») и выборка
    потока; номер проверки."""
    list_check = feedback_store.create_action("list_check", "done", agents=[agent], author="Автопроверка",
                                              details={"agent": agent, "proposals": [action_id, *also], "version": 0})
    check_id = rule_check_store.create(action_id=list_check, mode="list", agent=agent, status="queued")
    if status == "done":
        rule_check_store.finish(check_id, status="done", row_count=rows, toward=toward, away=away,
                                unchanged=rows - toward - away, details={"flow": flow} if flow else {})
    return check_id


def alarm(agent: str, *, since_version: int | None = None) -> int:
    """Тревога сторожа о действующей версии набора агента, как её пишет суточный шаг; since_version: с какой версии он
    сравнивал вместе. Номер."""
    found = expert_rules_store.current_set(agent)
    return feedback_store.create_action(
        "watch_alarm", "pending", agents=[agent], author="Сторож решений",
        details={"agent": agent, "set_id": int(found["id"]), "version": int(found["version"]), "days": 14,
                 "windows": {"before": 400, "after": 380}, **({"since_version": since_version} if since_version else {}),
                 "shifts": [{"key": "technology", "label": "принято «технология»", "before": 25.0, "after": 5.0,
                             "before_count": 100, "after_count": 19, "unit": "%"}]})


def decide(person, action_id: int, decision: str = "approve", **body):
    return person.post(f"/api/feedback-journal/proposals/{action_id}/decision", json={"decision": decision, **body})


def approve(person, action_id: int, **body) -> dict:
    response = decide(person, action_id, "approve", **body)
    assert response.status_code == 200, response.text
    return response.json()


def take_back(person, action_id: int):
    """Взять назад решение по предложению правила или правке участника."""
    return person.post(f"/api/feedback-journal/proposals/{action_id}/undo")


def agent_rules(agent: str) -> dict:
    """Набор правил, который агент получает со следующей задачей: версия и правила."""
    return expert_rules_store.payload_block(agent)


def acting(agent: str) -> list[str]:
    """Тексты действующих правил агента."""
    return [rule["text"] for rule in agent_rules(agent)["rules"]]


def approved(agent: str, step: str, text: str, *, category: str | None = None, topic: str | None = None) -> int:
    """Действующее правило: предложение с готовой проверкой, согласованное администратором; номер версии набора."""
    action_id = proposal(agent, step, text, category=category, topic=topic)
    checked(action_id, agent)
    return int(feedback_rules.decide(action_id, "approve", author="admin@example.test", user_id=None)["version"])


class RecordingModel:
    """Подставная модель одного вызова: ответ по имени схемы (или функцией от входа), вызовы запоминает."""

    def __init__(self, replies, *, model="gpt-6-test"):
        self.replies = replies
        self.model = model
        self.calls = []

    def complete_json(self, instructions, user_input, schema, max_output_tokens=900, model=None,
                      reasoning_effort=None):
        from oiltech_digest.processing.openai_client import AIResponse

        self.calls.append({"instructions": instructions, "input": user_input, "schema": schema["name"],
                           "model": model})
        reply = self.replies[schema["name"]]
        if callable(reply):
            reply = reply(user_input)
        if isinstance(reply, Exception):
            raise reply
        return AIResponse(data=reply, model=model or self.model, input_tokens=1000, output_tokens=100)

    def instructions(self, schema: str) -> list[str]:
        return [call["instructions"] for call in self.calls if call["schema"] == schema]
