"""Списки ОС v2 на экране и на сервере одними словами: виды правки вкладки «Применено автоматически», поля «Атрибуты
сигнала» формы ОС, статусы правки участника и виды отрицательного отклика потребителя. Экран держит свою копию (подписи
без запроса к серверу), тест не даёт им разойтись."""

from __future__ import annotations

import re
from pathlib import Path

from oiltech_digest import exchange_reactions, feedback_attributes, feedback_changes, feedback_journal_applied
from oiltech_digest import participant_edits

FRONTEND = Path(__file__).resolve().parents[1] / "frontend/src/features"


def _block(path: str, start: str) -> str:
    return (FRONTEND / path).read_text(encoding="utf-8").split(start, 1)[1].split("\n};", 1)[0].split("\n];", 1)[0]


def test_edit_kinds_of_the_applied_tab_are_the_server_ones():
    block = _block("feedbackJournal/FeedbackJournalPage.tsx", "const EDIT_LABELS")

    assert dict(re.findall(r'(\w+): "([^"]+)"', block)) == feedback_journal_applied.EDIT_LABELS
    assert set(feedback_journal_applied.EDIT_LABELS) == set(feedback_journal_applied.EDIT_KINDS)


def test_signal_attribute_fields_of_the_form_are_the_server_ones_in_the_same_order():
    block = _block("signals/SignalFeedbackForm.tsx", "export const ATTRIBUTE_FIELDS")

    assert re.findall(r'field: "(\w+)", label: "([^"]+)"', block) == [
        (field, feedback_changes.FIELDS[field].label) for field in feedback_attributes.ATTRIBUTES]


def test_participant_edit_statuses_and_negative_reactions_of_the_journal_are_the_server_ones():
    statuses = _block("feedbackJournal/FeedbackJournalPage.tsx", "const EDIT_STATUS_LABELS")
    reactions = _block("feedbackJournal/FeedbackJournalPage.tsx", "const REACTION_LABELS")

    assert dict(re.findall(r'(\w+): "([^"]+)"', statuses)) == participant_edits.STATUS_LABELS
    assert dict(re.findall(r'(\w+): "([^"]+)"', reactions)) == {
        kind: exchange_reactions.LABELS[kind] for kind in exchange_reactions.NEGATIVE}


def test_rule_proposal_kinds_of_the_weekly_list_are_the_server_ones():
    from oiltech_digest import feedback_journal, feedback_weekly_prompt

    block = _block("feedbackJournal/RuleListPanels.tsx", "export const RULE_KIND_LABELS")

    shown = {key: label.lower() for key, label in re.findall(r'(\w+): "([^"]+)"', block)}
    assert shown == feedback_weekly_prompt.KINDS
    assert tuple(shown) == feedback_journal.RULE_KIND_FILTER
