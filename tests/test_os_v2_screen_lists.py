"""Списки контура ОС на экране и на сервере не расходятся: экран держит свои слова (без запроса к серверу), а сервер свои
коды. Поля «Атрибуты сигнала» формы, агенты и шаги правил, виды предложений, что не применилось и чем кончилось решение."""

from __future__ import annotations

import re
from pathlib import Path

from oiltech_digest import expert_rules, feedback_attributes, feedback_changes, feedback_waiting, feedback_weekly_prompt
from oiltech_digest.db.feedback_marks_store import PART_LABELS

FRONTEND = Path(__file__).resolve().parents[1] / "frontend/src"


def _block(path: str, start: str) -> str:
    return (FRONTEND / path).read_text(encoding="utf-8").split(start, 1)[1].split("\n};", 1)[0].split("\n];", 1)[0]


def _keys(path: str, start: str) -> set[str]:
    """Ключи словаря TypeScript верхнего уровня: строки и вложенные скобки не в счёт."""
    block = re.sub(r'"[^"]*"', '""', _block(path, start))[1:]
    while "{" in block or "[" in block:
        block, count = re.subn(r"\{[^{}\[\]]*\}|\[[^{}\[\]]*\]", '""', block)
        if not count:
            break
    return set(re.findall(r"(\w+):", block))


def test_signal_attribute_fields_of_the_form_are_the_server_ones_in_the_same_order():
    block = _block("features/signals/SignalFeedbackForm.tsx", "export const ATTRIBUTE_FIELDS")

    assert re.findall(r'field: "(\w+)", label: "([^"]+)"', block) == [
        (field, feedback_changes.FIELDS[field].label) for field in feedback_attributes.ATTRIBUTES]


def test_every_agent_and_card_step_has_its_words_on_the_screen():
    lanes = "features/feedbackJournal/lanes.ts"

    assert _keys(lanes, "export const AGENTS: Record<string, { name: string; job: string; icon: IconName }> =") == set(expert_rules.AGENTS)
    assert _keys(lanes, "const CARD_FIELD: Record<string, string> =") == set(expert_rules.AGENTS["card"].steps)
    assert _keys(lanes, 'export const RULE_KIND: Record<RuleDecision["rule_kind"], string> =') == set(feedback_weekly_prompt.KINDS)


def test_every_outcome_of_a_decision_has_its_words_on_the_screen():
    outcomes = {code for found in feedback_waiting._OUTCOMES.values() for code in found.values()} | {"keep", "rollback"}

    assert _keys("features/feedbackJournal/lanes.ts", "export const OUTCOME: Record<OutcomeId, { done: string; short: string; undo: string }> =") == outcomes


def test_what_did_not_apply_is_named_by_known_fields_and_every_model_part_has_words():
    refused = _keys("features/feedbackJournal/AppliedTab.tsx", "const REFUSED: Record<string, [string, string]> =")

    assert set(PART_LABELS) <= refused <= set(PART_LABELS) | set(feedback_changes.FIELDS)
