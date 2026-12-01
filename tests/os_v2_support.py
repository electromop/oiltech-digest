"""Общее для тестов ОС v2: отметка администратора сразу меняет карточку. Подставная модель на три
вызова по отметке (подгонка текста «Сутью и переводом», второй вызов «Карточки» с оценкой человека, агент ОС с
атрибутами из рекомендаций) и воркер NL полосы пересчётов против тестового ядра. Сами тесты: test_os_v2_marks.py (шов 1:
HTTP API на тестовой базе) и test_os_v2_tasks.py (шов 2: задачи через внешний воркер с подставной моделью).
"""

from __future__ import annotations

import pytest

from oiltech_digest import api, external_worker, signal_scores
from oiltech_digest.db import connection
from oiltech_digest.processing import pipeline
from oiltech_digest.processing.openai_client import AIResponse
from oiltech_digest.processing.seed import seed_default_scoring_criteria
from tests.os_journal_support import business, card, journal, mark  # noqa: F401: общие помощники
from tests.signal_card_support import run_worker

SCORES_MODEL = "gpt-6.1-sol"
BULK = "external-ai-bulk"


@pytest.fixture()
def marks_contour(monkeypatch, contour):
    """Прод-маршрут ОС v2: ИИ на внешнем воркере, полоса пересчётов включена, второй вызов «Карточки» настроен,
    критерии скоринга заведены."""
    monkeypatch.setattr(api.config, "AI_BULK_LANE_ENABLED", True)
    monkeypatch.setattr(api.config, "SIGNAL_SCORES_MODEL", SCORES_MODEL)
    seed_default_scoring_criteria()


class Models:
    """Подставная модель всех вызовов по отметке: ответ по виду вызова (имя схемы) и номеру карточки или заголовку;
    вызовы запоминает (с схемой ответа). fit: поле → ответ подгонки (или функция от входа); agent: номер карточки →
    атрибуты; scores: заголовок публикации → ответ второго вызова."""

    def __init__(self, *, fit=None, agent=None, scores=None, weekly=None):
        self.fit, self.agent, self.scores, self.weekly = dict(fit or {}), dict(agent or {}), scores, weekly
        self.calls: list[dict] = []

    def complete_json(self, instructions, user_input, schema, max_output_tokens=900, model=None,
                      reasoning_effort=None):
        name = schema["name"]
        self.calls.append({"name": name, "instructions": instructions, "input": user_input, "model": model,
                           "reasoning": reasoning_effort, "schema": schema})
        if name == "text_fit":
            field = "title" if "Заголовок эксперта:" in user_input else "summary"
            reply = self.fit[field]
        elif name == "feedback_weekly":
            # Недельное сведение: заготовка (или функция от входа: номера отметок в нём заранее не известны).
            reply = self.weekly if self.weekly is not None else {"proposals": [], "rejected": []}
        elif name == "feedback_mark":
            # Агент ОС: атрибуты из рекомендаций и разметка сигнала; заготовка списком: только атрибуты.
            number = int(user_input.splitlines()[0].split("№", 1)[1])
            found = self.agent.get(number, [])
            reply = ({"attributes": found, "errors": []} if isinstance(found, list) else found if callable(found)
                     or isinstance(found, Exception) else {"attributes": [], "errors": [], **found})
        else:
            title = next(line.split(":", 1)[1].strip() for line in user_input.splitlines()
                         if line.startswith("Заголовок:"))
            reply = (self.scores or {})[title]
        if isinstance(reply, Exception):
            raise reply
        if callable(reply):
            reply = reply(user_input)
        return AIResponse(data=reply, model=f"{model}-2026-11-01", input_tokens=1200, output_tokens=150)


def run_marks(monkeypatch, models: Models) -> list[dict]:
    """Воркер NL полосы пересчётов с подставной моделью: задачи по отметкам."""
    monkeypatch.setattr(pipeline, "make_client", lambda offline=False: models)
    monkeypatch.setattr(signal_scores, "make_client", lambda offline=False: models)
    return run_worker(BULK)


def finish(monkeypatch, models: Models, client, job) -> None:
    """Доделать задачу, которую воркер уже взял (выдача раньше, итог позже), с подставной моделью."""
    monkeypatch.setattr(pipeline, "make_client", lambda offline=False: models)
    monkeypatch.setattr(signal_scores, "make_client", lambda offline=False: models)
    external_worker._run_job(client, job, lambda done=None: None)


def fitted(text: str) -> dict:
    return {"about_publication": True, "text": text, "reason": ""}


def attribute(field: str, value: str, mark_id: int, quote: str) -> dict:
    return {"field": field, "value": value, "mark": mark_id, "quote": quote}


def error(agent: str, step: str, what: str, how: str, marks: list[int], quote: str, *, category: str = "",
          only: bool = False, reactions: list[int] | None = None) -> dict:
    """Ошибка агента в разметке сигнала, как её отвечает агент ОС."""
    return {"agent": agent, "step": step, "category": category, "what": what, "how": how, "only_this_card": only,
            "marks": marks, "reactions": list(reactions or []), "quote": quote}


def jobs(kind: str) -> list[dict]:
    """Задачи вида в очереди: payload и статус."""
    with connection.get_connection() as conn:
        rows = conn.execute("SELECT queue_name, status, payload_json FROM background_jobs WHERE kind = %s ORDER BY id",
                            (kind,)).fetchall()
    return [{"queue": row[0], "status": row[1], "payload": row[2]} for row in rows]


def signal_row(signal_id: int, *columns: str) -> dict:
    with connection.get_connection() as conn:
        row = conn.execute(f"SELECT {', '.join(columns)} FROM signals WHERE id = %s", (signal_id,)).fetchone()
    return dict(zip(columns, row))


def applied_entry(person, signal_id: int) -> dict:
    """Строка вкладки «Применено автоматически» по карточке (последняя)."""
    rows = [row for row in journal(person, tab="applied", week="all") if row.get("signal_id") == signal_id]
    assert rows, "в «Применено автоматически» строки по карточке нет"
    return rows[0]
