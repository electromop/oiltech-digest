"""Родство правил эксперта: какие правила об одном и том же и что вернётся вместо уходящего.

Уточнение и сведение заводят новое правило и называют прежние (replaces), недельный список продолжает нерешённое
предложение другими словами (carries). Два правила об одном, если одно выросло из другого или у обоих есть общее
прежнее: в наборе агента они вместе не действуют. То же правило, согласованное заново, это одно правило, хотя номера у
него разные. Когда прежнее возвращают вместо нового, вместе с новым не должен пропасть смысл соседних прежних, которые
в него свели: возвращаются и они.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from oiltech_digest.feedback_describe import plain

Same = tuple[Any, ...]


def same(rule: Mapping[str, Any]) -> Same:
    """Одно и то же правило: агент, шаг, категория, тема поиска и текст."""
    return (rule["agent"], rule["step"], rule.get("category") or None, rule.get("topic") or None, plain(rule["text"]))


class Kin:
    """Родство среди правил rules (номер, поля правила, replaces, action_id). carries: номер предложения → номера
    прошлых предложений, которые оно продолжает."""

    def __init__(self, rules: Iterable[Mapping[str, Any]], carries: Mapping[int, Sequence[int]]) -> None:
        self._rules = {int(rule["id"]): rule for rule in rules}
        self._keys = {number: same(rule) for number, rule in self._rules.items()}
        self._carries = carries
        self._issued: dict[int, list[int]] = {}
        self._numbers: dict[Same, list[int]] = {}
        for number, rule in self._rules.items():
            self._numbers.setdefault(self._keys[number], []).append(number)
            if rule.get("action_id") is not None:
                self._issued.setdefault(int(rule["action_id"]), []).append(number)
        self._found: dict[Same, set[Same]] = {}

    def is_same(self, one: int, other: int) -> bool:
        return self._keys[one] == self._keys[other]

    def grew_from(self, one: int, other: int) -> bool:
        """Правило one выросло из other: уточнило его, свело с другими или продолжило другими словами, хоть через
        несколько шагов."""
        return self._keys[other] in self._older(self._keys[one])

    def clash(self, one: int, other: int) -> bool:
        """Правила об одном: вместе они не действуют."""
        first, second = self._keys[one], self._keys[other]
        older, others = self._older(first), self._older(second)
        return first == second or first in others or second in older or bool(older & others)

    def swap(self, number: int, acting: Sequence[int]) -> tuple[list[int], list[int]]:
        """Что сделает возврат правила: какие действующие уйдут и какие вернутся (само правило первым)."""
        leave = [one for one in acting if self.clash(number, one)]
        back = [number]
        for one in leave:
            back += [old for old in self._rest(one, number) if old not in back]
        return leave, back

    def _rest(self, leaving: int, number: int) -> list[int]:
        """Прежние правила, смысл которых ушёл бы вместе с leaving, хотя возвращается number."""
        if self.is_same(leaving, number) or self.grew_from(number, leaving):
            return []
        if not self.clash(leaving, number):
            return [leaving]
        return [one for old in self._rules[leaving].get("replaces") or [] if int(old) in self._rules
                for one in self._rest(int(old), number)]

    def _older(self, rule: Same) -> set[Same]:
        """Все правила, из которых выросло это."""
        if rule not in self._found:
            found: set[Same] = set()
            waiting = [rule]
            while waiting:
                for number in self._numbers.get(waiting.pop(), []):
                    for old in self._steps(number):
                        key = self._keys[old]
                        if key not in found:
                            found.add(key)
                            waiting.append(key)
            self._found[rule] = found
        return self._found[rule]

    def _steps(self, number: int) -> set[int]:
        """Правила в одном шаге назад: которые это заменило и которые выпустили продолженные им предложения."""
        rule = self._rules[number]
        found = {int(old) for old in rule.get("replaces") or [] if int(old) in self._rules}
        seen: set[int] = set()
        waiting = [int(rule["action_id"])] if rule.get("action_id") is not None else []
        while waiting:
            for old in self._carries.get(waiting.pop(), ()):
                if int(old) not in seen:
                    seen.add(int(old))
                    waiting.append(int(old))
                    found.update(self._issued.get(int(old), ()))
        return found
