"""Родство правил эксперта (expert_rule_kin): правила об одном вместе не действуют, а возврат прежнего правила не теряет
смысл соседних. Без базы: правила это номера, тексты и «кого заменило».
"""

from __future__ import annotations

import random

from oiltech_digest.expert_rule_kin import Kin


def rule(number: int, text: str, replaces: tuple[int, ...] = (), action_id: int | None = None) -> dict:
    return {"id": number, "agent": "card", "step": "theme", "category": None, "topic": None, "text": text,
            "replaces": list(replaces), "action_id": action_id}


def kin(*rules: dict, carries: dict[int, list[int]] | None = None) -> Kin:
    return Kin(rules, carries or {})


def test_two_refinements_of_one_rule_are_about_the_same_thing():
    family = kin(rule(1, "r"), rule(2, "a", (1,)), rule(3, "b", (1,)), rule(4, "другое"))

    assert family.clash(2, 3) and family.clash(1, 3) and not family.clash(4, 3)
    assert family.swap(2, [3, 4]) == ([3], [2])


def test_the_neighbour_merged_later_returns_with_the_old_rule():
    """r уточнили до a, потом a и b свели в m: вместо m возвращаются r и b."""
    family = kin(rule(1, "r"), rule(2, "a", (1,)), rule(3, "b"), rule(4, "m", (2, 3)))

    assert family.swap(1, [4]) == ([4], [1, 3])
    assert family.swap(2, [4]) == ([4], [2, 3])


def test_the_neighbour_returns_when_the_merged_rule_was_refined_again():
    family = kin(rule(1, "r1"), rule(2, "r2"), rule(3, "m", (1, 2)), rule(4, "m уточнено", (3,)))

    assert family.swap(1, [4]) == ([4], [1, 2])
    assert family.swap(3, [4]) == ([4], [3])


def test_a_merged_rule_returns_instead_of_its_parts_and_keeps_the_third_one():
    """m1 свело r1 и r2, m2 потом свело r1 и r3. m1 возвращается вместо m2 и r2, r3 остаётся без пары и действует сам."""
    family = kin(rule(1, "r1"), rule(2, "r2"), rule(3, "r3"), rule(4, "m1", (1, 2)), rule(5, "m2", (1, 3)))

    leave, back = family.swap(4, [2, 5])

    assert (sorted(leave), sorted(back)) == ([2, 5], [3, 4])


def test_the_rule_of_a_carried_proposal_is_about_the_same_thing():
    """Предложение 11 согласовали и взяли назад, список продолжил его предложением 12, а то предложением 13."""
    family = kin(rule(1, "a", action_id=11), rule(2, "b", action_id=13), carries={13: [12], 12: [11]})

    assert family.clash(1, 2) and family.swap(1, [2]) == ([2], [1])


def test_the_same_rule_approved_again_is_one_rule():
    """Правило согласовали, сняли и согласовали снова: номера разные, правило одно. Выросшее из второго спорит и с первым."""
    family = kin(rule(1, "PoC не внедрение."), rule(2, "«PoC» не внедрение."), rule(3, "poc не  внедрение."),
                 rule(4, "Пилот не внедрение.", (3,)))

    assert family.is_same(1, 3) and not family.is_same(1, 2)
    assert family.clash(1, 4) and family.grew_from(4, 1)


def meanings(numbers, rules: dict[int, dict]) -> set[int]:
    """Исходные правила, из которых выросли эти."""
    found: set[int] = set()
    waiting = list(numbers)
    while waiting:
        one = rules[waiting.pop()]
        if one["replaces"]:
            waiting += one["replaces"]
        else:
            found.add(one["id"])
    return found


def test_no_sequence_of_steps_leaves_two_rules_about_one_thing_or_loses_a_meaning():
    """Случайные согласования, уточнения, сведения, «Убрать» и «Вернуть»: вместе действуют только правила о разном, а
    «Вернуть» не теряет ни одного смысла из тех, что действовали."""
    for seed in range(60):
        dice = random.Random(seed)
        rules: dict[int, dict] = {}
        acting: list[int] = []
        for _ in range(60):
            step = dice.choice(["new", "refine", "merge", "remove", "restore", "restore"])
            family = Kin(rules.values(), {})
            asleep = [one for one in rules if one not in acting]
            if step == "restore" and asleep:
                number = dice.choice(asleep)
                before = meanings(acting, rules)
                leave, back = family.swap(number, acting)
                assert set(leave) <= set(acting) and back[0] == number
                acting = [one for one in acting if one not in leave] + [one for one in back if one not in acting]
                assert number in acting and before <= meanings(acting, rules), f"смысл пропал, набор {seed}"
            elif step == "remove" and acting:
                acting.remove(dice.choice(acting))
            elif step in ("new", "refine", "merge"):
                size = {"new": 0, "refine": 1, "merge": 2}[step]
                if len(acting) < size or len(acting) > 12:
                    continue
                replaced = dice.sample(acting, size)
                number = len(rules) + 1
                rules[number] = rule(number, f"правило {number}", tuple(replaced))
                acting = [one for one in acting if one not in replaced] + [number]
            family = Kin(rules.values(), {})
            clashes = [(one, other) for one in acting for other in acting if one < other and family.clash(one, other)]
            assert not clashes, f"об одном действуют {clashes}, набор {seed}"
