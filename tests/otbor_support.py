"""Общее для тестов агента «Отбор» (#130, спека #128): подставная модель «Отбора», статьи сбора, вставленные
так, как их вставляет сбор (repository.insert_article: с 08.11 каждая новая статья идёт через «Отбор»), и
настоящий клиент воркера NL против тестового ядра (signal_card_support.worker). Сами тесты:
test_otbor_feed.py (шов 1: контур целиком, витрины и разделы), test_otbor_feed_machinery.py (шов 1: прежняя
механика ленты при «Отборе») и test_otbor_worker.py (шов 1: воркер, контракт, сбои).
"""

from datetime import datetime, timezone
import itertools
import json

from fastapi.testclient import TestClient
import pytest

from oiltech_digest import api, cli, feed_window, otbor
from oiltech_digest.db import repository
from oiltech_digest.processing.openai_client import AIResponse
from tests.signal_card_support import api_get, run_worker

MODEL = "gpt-5.4-mini"
JUSTIFICATION = "Программа бурения оператора меняет спрос на нефтесервис"
_NUMBERS = itertools.count(1)


class OtborModel:
    """Подставная модель «Отбора»: ответ: заготовка по заголовку публикации; список заготовок: ответы по
    очереди вызовов (повтор после конфликта шагов), последняя повторяется. Вызовы запоминает."""

    def __init__(self, answers):
        self.answers = {title: list(reply) if isinstance(reply, list) else [reply] for title, reply in answers.items()}
        self.calls = []

    def complete_json(self, instructions, user_input, schema, max_output_tokens=900, model=None,
                      reasoning_effort=None):
        self.calls.append({"instructions": instructions, "input": user_input, "schema": schema, "model": model})
        title = next(line.split(":", 1)[1].strip() for line in user_input.splitlines()
                     if line.startswith("Заголовок:"))
        replies = self.answers[title]
        reply = replies.pop(0) if len(replies) > 1 else replies[0]
        if isinstance(reply, Exception):
            raise reply
        return AIResponse(data=reply, model=f"{model}-2026-03-17", input_tokens=2000, output_tokens=300)


def answer(**overrides):
    """Ответ «Отбора» по схеме: нефтегаз, прямая связь, брать, бизнес; повод: по связи и причине (occasion_for),
    если его не задали."""
    reply = {
        "industry": "oil_gas", "oilfield_relevance": "direct", "oilfield_application": "",
        "decision": "accept", "reject_reason": "none", "justification": JUSTIFICATION, "category": "business",
        **overrides,
    }
    return {"occasion": occasion_for(reply), **reply}


# Повод отказа без связи: по причине; остальные отказы без связи: «Рынок и финансы».
_OCCASION_BY_REASON = {"other_industry_no_transfer": "other_event", "incident_war_politics": "incident_politics",
                       "corporate_promo": "corporate"}


def occasion_for(reply):
    """Повод публикации, связи которого допускают связь ответа: заготовка не даёт лишнего конфликта шагов."""
    relevance = reply.get("oilfield_relevance")
    if relevance == "direct":
        return "oilfield_work" if reply.get("industry") == "oilfield_services" else "investment"
    if relevance == "transferable":
        return "other_tech"
    return _OCCASION_BY_REASON.get(reply.get("reject_reason"), "market_finance")


def reject(reason, **overrides):
    """Отказ «Отбора» с причиной из справочника: по умолчанию нефтегаз без связи с нефтесервисом."""
    return answer(**{"oilfield_relevance": "none", "decision": "reject", "reject_reason": reason,
                     "justification": "Котировки нефти без связи с нефтесервисом", **overrides})


@pytest.fixture()
def contour(monkeypatch):
    """Прод-маршрут: ИИ на внешнем воркере, модель «Отбора» задана (флага у «Отбора» с 08.11 нет)."""
    monkeypatch.setattr(api.config, "EXTERNAL_WORKERS_ENABLED", True)
    monkeypatch.setattr(api.config, "AI_EXECUTION_REGION", "external")
    monkeypatch.setattr(api.config, "OTBOR_MODEL", MODEL)
    monkeypatch.setattr(api.config, "EXTERNAL_WORKER_TOKEN_HASH", api._sha256_hex("secret"))


# Статьи этих тестов датированы 20.10.2026, а лента показывает и даёт править только открытые месяцы (окно от
# сегодняшнего дня, в тестах прошлый месяц открыт до 5-го: conftest). С 05.11 октябрь стал архивом, и тесты, которые
# смотрят ленту статей и отметку «в дайджест», падали (08.11). Поэтому «сегодня» окна закреплено рядом с датой статей:
# 3 ноября, открыты октябрь и ноябрь. Одно место на все тесты «Отбора» (test_otbor_feed*, test_otbor_shadow,
# card_pipeline_support).
PUBLISHED = datetime(2026, 10, 20, 9, tzinfo=timezone.utc)
WINDOW_NOW = datetime(2026, 11, 3, 12, 0, tzinfo=feed_window.MSK)


@pytest.fixture()
def window_of_published(monkeypatch):
    """Окно ленты на день WINDOW_NOW: статьи с датой PUBLISHED видны и правятся, как в тот день.

    Часы базы при этом настоящие. Поэтому статья должна нести свою дату (октябрь или ноябрь 2026): у статьи без
    `published` месяц берётся по дате сбора, то есть по сегодняшнему дню, и с декабря она выйдет из окна ленты."""
    monkeypatch.setattr(feed_window, "_now", lambda: WINDOW_NOW)


def article(title, text, *, source="Нефтегаз", language="ru", published=PUBLISHED):
    """Статья сбора: как её вставляет сбор (insert_article); номер статьи."""
    number = next(_NUMBERS)
    with repository.get_connection() as conn:
        row = conn.execute("SELECT id FROM sources WHERE name = %s", (source,)).fetchone()
        if row is None:
            row = conn.execute(
                "INSERT INTO sources (name, source_type, url, enabled, parse_strategy) "
                "VALUES (%s, 'Media', %s, TRUE, 'rss') RETURNING id",
                (source, f"https://source-{number}.example"),
            ).fetchone()
        conn.commit()
    url = f"https://feed.example/otbor/{number}"
    assert repository.insert_article({"source_id": int(row[0]), "title": title, "url": url, "published_at": published,
                                      "raw_text": text, "text_truncated": False, "language": language,
                                      "content_hash": f"otbor-{number}"})
    with repository.get_connection() as conn:
        return int(conn.execute("SELECT id FROM articles WHERE url = %s", (url,)).fetchone()[0])


def decide(monkeypatch, answers, *args):
    """Шаг планировщика «Отбор» и воркер NL с подставной моделью; подставная модель."""
    model = OtborModel(answers)
    monkeypatch.setattr(otbor, "make_client", lambda: model)
    cli.main(["enqueue-otbor", *args])
    run_worker("external-ai")
    return model


def showcase(user, name="business", **params):
    return {card["title"]: card for card in api_get("/api/signals", user, showcase=name, **params)}


# Бот материалов рабочей группы на NL: токен воркера и сборка, как их шлёт бот.
BOT = {"Authorization": "Bearer secret", "X-Worker-Build": "abc1234", "X-Worker-Contract": "11"}


def colleague_material(monkeypatch, title):
    """Материал коллеги от бота рабочей группы прошёл «Отбор»: сигнал происхождения material в бизнес-ленте. Нужна
    фикстура contour (токен воркера)."""
    material = {"kind": "event", "title": title, "description": "Итог тендера: три года, объём вырос на 20 %.",
                "companies": ["Нефтяная компания"], "verdict": "strong_signal", "verdict_comment": "",
                "tg_chat_id": -100500, "tg_message_id": 77, "tg_user_id": 9001, "tg_username": "author",
                "tg_author": "Автор материала"}
    response = TestClient(api.app).post(
        "/api/external-worker/materials", headers=BOT,
        data={"material": json.dumps(material, ensure_ascii=False), "worker_id": "nl-tg-bot-1"})
    assert response.status_code == 200, response.text
    decide(monkeypatch, {title: answer()})


def api_request(method, path, user, body):
    """Запрос к API от имени пользователя; ответ как есть."""
    api.app.dependency_overrides[api.require_user] = lambda: user
    try:
        return TestClient(api.app).request(method, path, json=body)
    finally:
        api.app.dependency_overrides.pop(api.require_user, None)


def api_send(method, path, user, body):
    """Запрос к API от имени пользователя, который обязан пройти; тело ответа."""
    response = api_request(method, path, user, body)
    assert response.status_code == 200, response.text
    return response.json()
