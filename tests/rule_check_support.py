"""Общее для тестов автопроверки правил эксперта (задача проверки через настоящий клиент воркера NL с подставной
моделью): подставные модели агента и судьи «Дедупа», проверка набора, как её ставит сборка недельного
списка, её запись, решения старше недели и расход своей стадией. Сами тесты: test_rule_check.py
(эталон ОС, итог, потолок, месячная проверка), test_rule_check_flow.py (выборка потока) и test_rule_check_summary.py
(эталон «Сути и перевода»)."""

from __future__ import annotations

from pathlib import Path

from oiltech_digest import rule_check, rule_check_verdict
from oiltech_digest.db import connection, rule_check_store
from oiltech_digest.processing.openai_client import AIResponse
from tests.otbor_support import api_send
from tests.signal_card_support import run_worker

RULE = "Корпоративный пресс-релиз с объёмом работ брать."
SEED = Path(__file__).resolve().parents[1] / "scripts" / "signals" / "expert-rules-before-deploy.sql"


class CheckModel:
    """Подставная модель агента в автопроверке: ответ по заголовку публикации или паре, с правилом (текст правила
    в инструкции) и без. Вызовы запоминает."""

    def __init__(self, answers, *, key="Заголовок:", rule=RULE):
        self.answers = answers
        self.key = key
        self.rule = rule
        self.calls = []

    def complete_json(self, instructions, user_input, schema, max_output_tokens=900, model=None,
                      reasoning_effort=None):
        with_rule = self.rule in instructions
        self.calls.append({"instructions": instructions, "input": user_input, "with": with_rule})
        name = next(line.split(":", 1)[1].strip() for line in user_input.splitlines() if line.startswith(self.key))
        without, with_ = self.answers[name]
        return AIResponse(data=with_ if with_rule else without, model=f"{model or 'gpt-6-test'}-2026",
                          input_tokens=3000, output_tokens=200)


def signal_of(article_id: int) -> int:
    with connection.get_connection() as conn:
        return int(conn.execute("SELECT id FROM signals WHERE origin = 'feed' AND origin_article_id = %s",
                                (article_id,)).fetchone()[0])


def mark(admin, signal_id: int, **fields) -> dict:
    return api_send("POST", "/api/signals/feedback", admin, {"signal_id": signal_id, "comment": "", **fields})


def settings(admin, **values) -> None:
    """Настройки контура ОС: с экрана сняты, меняет их команда на сервере."""
    from oiltech_digest import feedback_settings

    feedback_settings.save(values, author="test")


def list_check(monkeypatch, model, agent: str, *proposal_ids: int) -> None:
    """Проверка набора агента, как её ставит сборка недельного списка, и воркер NL с подставной моделью."""
    rule_check.check_list(agent, list(proposal_ids), slice_id=None)
    monkeypatch.setattr(rule_check, "make_client", lambda: model)
    run_worker("external-ai")


def decided_long_ago() -> None:
    """Решения агентов старше недели: в выборку потока они не идут, проверка мерит только эталон."""
    old = "to_char(now() - interval '10 days', 'YYYY-MM-DD\"T\"HH24:MI:SS')"
    with connection.get_connection() as conn:
        conn.execute("UPDATE background_jobs SET finished_at = now() - interval '10 days' WHERE kind = 'otbor'")
        conn.execute(f"UPDATE signals SET card_recipe = card_recipe || jsonb_build_object('filled_at', {old})"
                     " WHERE card_recipe ? 'filled_at'")
        conn.execute(f"UPDATE signals SET scores_recipe = scores_recipe || jsonb_build_object('filled_at', {old})"
                     " WHERE scores_recipe ? 'filled_at'")
        conn.commit()


def set_check(action_id: int) -> dict:
    """Проверка набора, которая мерила предложение (последняя): что записано и итог по её сдвигам."""
    return _recorded(rule_check_store.for_proposals([action_id])[action_id])


def monthly_checks() -> list[dict]:
    """Ежемесячные проверки наборов агентов против голой инструкции."""
    rows = connection.select_rows("SELECT id FROM rule_checks WHERE mode = 'set' ORDER BY id", {})
    return [_recorded(rule_check_store.get(row["id"])) for row in rows]


def _recorded(check: dict) -> dict:
    return {**check["details"], **{key: check[key] for key in ("status", "note", "mode", "agent", "toward", "away", "unchanged")},
            "rows": check["row_count"], "verdict": None, **(rule_check_verdict.of_check(check) or {})}


def rule_decision(admin, action_id: int) -> dict:
    """Предложение правила в «Ждут решения»."""
    rows = api_send("GET", "/api/feedback-journal/waiting", admin, None)["decisions"]
    return next(row for row in rows if row["key"] == f"rule:{action_id}")


def usage(stage: str) -> list[tuple]:
    with connection.get_connection() as conn:
        return conn.execute("SELECT signal_id, cost_usd, recipe FROM ai_processing_runs WHERE stage = %s ORDER BY id",
                            (stage,)).fetchall()


class DedupJudge:
    """Подставной судья «Дедупа» в автопроверке: одно ли событие у пары (по заголовку карточки A), с правилом и
    без."""

    def __init__(self, answers, rule):
        self.answers, self.rule, self.calls, self.inputs = answers, rule, [], []

    def complete_json(self, instructions, user_input, schema, **kwargs):
        title = next(line.split(":", 1)[1].strip() for line in user_input.splitlines() if line.startswith("заголовок:"))
        with_rule = self.rule in instructions
        self.calls.append(with_rule)
        self.inputs.append(user_input)
        return AIResponse(data={"same_event": self.answers[title][with_rule], "reason": "так"}, model="test-dedup",
                          input_tokens=500, output_tokens=40)
