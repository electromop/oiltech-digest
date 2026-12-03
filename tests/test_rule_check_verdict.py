"""Итог проверки набора правил агента: точный тест Макнемара по сдвигам к эталону и от него (односторонний, уровень
10%). Пороги и вероятности: примеры из разбора метода проверки (правила 25.11 и ориентир «что ещё проходит»)."""

from __future__ import annotations

import pytest

from oiltech_digest import rule_check_verdict


@pytest.mark.parametrize("toward, away", [(4, 0), (6, 1), (8, 2), (9, 3), (14, 6), (20, 10), (25, 8)])
def test_a_rare_by_chance_majority_toward_the_reference_is_better(toward, away):
    assert rule_check_verdict.mcnemar(toward, away)["verdict"] == "better"


@pytest.mark.parametrize("toward, away", [(5, 1), (6, 2), (19, 11), (3, 2), (3, 6)])
def test_a_majority_that_chance_explains_is_no_visible_effect(toward, away):
    assert rule_check_verdict.mcnemar(toward, away)["verdict"] == "unseen"


@pytest.mark.parametrize("toward, away", [(0, 12), (0, 5)])
def test_a_rare_by_chance_majority_away_from_the_reference_is_worse(toward, away):
    assert rule_check_verdict.mcnemar(toward, away)["verdict"] == "worse"


@pytest.mark.parametrize("toward, away", [(3, 0), (0, 3), (2, 1), (0, 0)])
def test_fewer_than_four_shifts_never_give_a_verdict(toward, away):
    found = rule_check_verdict.mcnemar(toward, away)
    assert (found["verdict"], found["p"]) == ("unseen", None)


@pytest.mark.parametrize("toward, away, p", [(0, 12, 0.0002), (0, 5, 0.031), (25, 8, 0.002), (19, 11, 0.1002)])
def test_the_probability_of_the_majority_by_chance_is_shown(toward, away, p):
    assert rule_check_verdict.mcnemar(toward, away)["p"] == pytest.approx(p, abs=0.0005)


def test_the_verdict_is_named_in_words():
    assert rule_check_verdict.LABELS == {"better": "лучше", "worse": "хуже", "unseen": "эффект не виден"}
