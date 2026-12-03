"""Итог проверки набора правил агента: точный тест Макнемара по сдвигам к эталону и от него (односторонний, уровень
10%). Пороги и вероятности: известные примеры на границах уровня 10% и биномиальные хвосты, посчитанные отдельно."""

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


@pytest.mark.parametrize("toward, away, p, side", [(0, 12, 0.0002, "away"), (0, 5, 0.031, "away"),
                                                   (25, 8, 0.002, "toward"), (19, 11, 0.1002, "toward"),
                                                   (3, 6, 0.2539, "away"), (1, 5, 0.1094, "away")])
def test_the_probability_of_the_bigger_side_by_chance_is_shown(toward, away, p, side):
    found = rule_check_verdict.mcnemar(toward, away)
    assert (found["p"], found["side"]) == (pytest.approx(p, abs=0.0005), side)


def test_the_verdict_is_named_in_words():
    assert rule_check_verdict.LABELS == {"better": "лучше", "worse": "хуже", "unseen": "эффект не виден"}
