"""Проверка кодом ответа недельного сведения (feedback_weekly): какие предложения правил идут в список.

Предложение проходит, если: вид из списка (добавить, уточнить, свести, снять) и номера правил сходятся с видом
(уточнить: одно действующее правило этого агента, свести: два и больше, снять: одно, добавить: без номеров); агент, шаг,
категория и тема поиска из списков (правило поиска только подсказками по теме); оно стоит на разметках не меньше
порога разных карточек (у перевода термина порог свой) с ошибкой того же агента и шага, хотя бы одна разметка новая (с
прошлого среза). Карточки порога: названные в ответе с этой ошибкой и карточки названных отметок; названный номер
отметки без такой ошибки отбрасывается (их число в предложении; не осталось ни одного: кандидат отклонён). Основание
правила покрывает каждую засчитанную карточку: у карточки без названной отметки берутся отметки её ошибки. У «снять»:
номера отметок, которые правилу противоречат. Цитата дословно из текста названных отметок; текст не тот же, что у
действующего правила или отклонённого смысла этого агента; у агента не станет больше LIMIT правил. Не прошедшее
ложится в отклонённых кандидатов с причиной словами.
"""

from __future__ import annotations

from typing import Any

from oiltech_digest import expert_rules, feedback_markup
from oiltech_digest.feedback_describe import plain
from oiltech_digest.feedback_weekly_prompt import KINDS, REJECT_REASONS

TERMS = ("summary", "terms")
_QUOTES = 5


def checked(answer: Any, item: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(предложения, отклонённые кандидаты). Ответ не по схеме: ValueError."""
    if not isinstance(answer, dict) or not isinstance(answer.get("proposals"), list):
        raise ValueError("ответ недельного сведения не по схеме")
    current = {agent["agent"]: {int(rule["id"]): rule for rule in agent.get("rules") or []}
               for agent in item.get("agents") or []}
    counts = {agent: len(rules) for agent, rules in current.items()}
    # Отклонённое «снять правило» запоминает текст снимаемого правила: оно блокирует только снятие, остальные: остальное.
    rejected_texts = {(one["agent"], plain(one["text"]), one.get("kind") == "remove") for one in item.get("rejected") or []}
    pending = {int(one["id"]) for one in item.get("pending") or []}
    proposals, candidates, seen = [], [], set()
    for one in answer["proposals"]:
        if not isinstance(one, dict):
            continue
        try:
            proposal = _proposal(one, item, current, pending)
            key = (proposal["rule"]["agent"], plain(proposal["rule"]["text"]))
            if (*key, proposal["kind"] == "remove") in rejected_texts:
                raise expert_rules.RuleProblem("этот смысл администратор уже отклонил")
            if key in seen:
                raise expert_rules.RuleProblem("то же предложение в списке дважды")
            if proposal["kind"] != "remove" and key[1] in {plain(rule["text"]) for rule in
                                                           current.get(key[0], {}).values()}:
                raise expert_rules.RuleProblem("тот же текст, что у действующего правила")
            agent = proposal["rule"]["agent"]
            after = counts.get(agent, 0) + {"new": 1, "refine": 0, "merge": 1 - len(proposal["replaces"]),
                                            "remove": -1}[proposal["kind"]]
            if after > expert_rules.LIMIT:
                raise expert_rules.RuleProblem(f"у агента стало бы больше {expert_rules.LIMIT} правил: нужно свести похожие")
        except expert_rules.RuleProblem as exc:
            candidates.append(_candidate(one, str(exc), source="code"))
            continue
        counts[agent] = after
        seen.add(key)
        proposals.append(proposal)
    for one in answer.get("rejected") or []:
        if isinstance(one, dict) and one.get("agent") in expert_rules.AGENTS:
            reason = REJECT_REASONS.get(str(one.get("reason") or ""), "мало оснований")
            candidates.append(_candidate(one, reason, source="agent"))
    return proposals, candidates


def _proposal(one: dict[str, Any], item: dict[str, Any], current: dict[str, dict[int, Any]],
              pending: set[int]) -> dict[str, Any]:
    kind = str(one.get("kind") or "")
    if kind not in KINDS:
        raise expert_rules.RuleProblem(f"вид предложения «{kind[:20]}» не из списка")
    agent = str(one.get("agent") or "")
    replaces = sorted({int(n) for n in one.get("replaces") or [] if isinstance(n, int)})
    agent_rules = current.get(agent) or {}
    if any(n not in agent_rules for n in replaces):
        raise expert_rules.RuleProblem("уточнять, сводить и снимать можно только действующие правила этого агента")
    wanted = {"new": len(replaces) == 0, "refine": len(replaces) == 1, "merge": len(replaces) >= 2,
              "remove": len(replaces) == 1}[kind]
    if not wanted:
        raise expert_rules.RuleProblem("вид не сходится с номерами правил: добавить без номеров, уточнить и снять одно, "
                                       "свести несколько")
    if kind == "remove":
        old = agent_rules[replaces[0]]
        rule = {"agent": agent, "step": old["step"], "category": old.get("category"), "topic": old.get("topic"),
                "text": old["text"]}
    else:
        rule = expert_rules.checked_rule(agent, one.get("step"), one.get("category"), one.get("topic"),
                                         one.get("text"), topics=item.get("topics") or [])
    marks = {int(mark["id"]): mark for mark in item.get("marks") or []}
    # Ошибки того же агента и шага во входе сведения по карточкам и карточка каждой их отметки.
    same = _same_errors(item.get("markups") or [], rule)
    owner = {int(e): n for n, found in same.items() for error in found for e in error.get("event_ids") or []}
    if kind == "remove":
        # Противоречат правилу отметки, на которых стоит ошибка того же агента и шага.
        against = sorted({int(n) for n in one.get("against") or [] if isinstance(n, int)})
        if not against or any(n not in owner or n not in marks for n in against):
            raise expert_rules.RuleProblem("снять можно только с номерами отметок, которые правилу противоречат")
        signals = sorted({int(marks[n]["signal_id"]) for n in against})
        cited, quoted_from, dropped = against, against, 0
        errors = [error for found in same.values() for error in found
                  if set(error.get("event_ids") or []) & set(against)]
    else:
        against = []
        named = {int(n) for n in one.get("marks") or [] if isinstance(n, int)}
        # Номер отметки без ошибки этого агента и шага отбрасывается: один лишний номер не топит правило, которое
        # стоит на остальных.
        quoted_from = sorted(named & set(owner))
        dropped = len(named) - len(quoted_from)
        if not quoted_from:
            raise expert_rules.RuleProblem("номера отметок не из разметок с этой ошибкой")
        # Порог: карточки из ответа с этой ошибкой и карточки названных отметок.
        listed = {int(n) for n in one.get("signals") or [] if isinstance(n, int)}
        named_cards = {owner[n] for n in quoted_from}
        signals = sorted((listed & set(same)) | named_cards)
        errors = [error for n in signals for error in same[n]]
        # Основание покрывает каждую засчитанную карточку: у карточки без названной отметки отметки её ошибки.
        cited = sorted({*quoted_from, *(int(e) for n in signals if n not in named_cards for error in same[n]
                                        for e in error.get("event_ids") or [])})
    threshold = int(item.get("terms_threshold") or 1) if (rule["agent"], rule["step"]) == TERMS else int(
        item.get("threshold") or 3)
    if len(signals) < threshold:
        raise expert_rules.RuleProblem(f"разных карточек {len(signals)}, нужно не меньше {threshold}")
    if not any(error.get("new") for error in errors):
        raise expert_rules.RuleProblem("ни одной новой отметки с этой ошибкой с прошлого среза")
    quote = " ".join(str(one.get("quote") or "").split())[:500]
    if not feedback_markup.quoted(quote, [_text(marks[n]) for n in quoted_from if n in marks]):
        raise expert_rules.RuleProblem("цитаты нет в тексте отметок")
    rule["name"] = expert_rules.rule_name(one.get("name"))
    quotes = list(dict.fromkeys([quote, *(error.get("quote") for error in errors if error.get("quote"))]))[:_QUOTES]
    return {"rule": rule, "kind": kind, "replaces": replaces, "signals": signals, "marks": cited, "against": against,
            "dropped_marks": dropped, "quote": quote, "quotes": quotes,
            "carries": sorted({int(n) for n in one.get("carries") or [] if isinstance(n, int) and n in pending})}


def _same_errors(markups: list[dict[str, Any]], rule: dict[str, Any]) -> dict[int, list[dict[str, Any]]]:
    """Карточка → её ошибки того же агента и шага, что у правила; карточки без таких ошибок не входят."""
    found = {int(markup["signal_id"]): [error for error in markup.get("errors") or []
                                        if error["agent"] == rule["agent"] and error["step"] == rule["step"]]
             for markup in markups}
    return {signal_id: errors for signal_id, errors in found.items() if errors}


def _text(mark: dict[str, Any]) -> str:
    return "\n".join(str(mark.get(key) or "") for key in ("verdict", "reason", "comment", "title", "summary"))


def _candidate(one: dict[str, Any], reason: str, *, source: str) -> dict[str, Any]:
    agent, step = str(one.get("agent") or ""), str(one.get("step") or "")
    return {"agent": agent, "agent_label": expert_rules.agent_label(agent), "step": step,
            "step_label": expert_rules.step_label(agent, step),
            "text": " ".join(str(one.get("text") or "").split())[:400], "reason": reason, "source": source,
            "signals": sorted({int(n) for n in one.get("signals") or [] if isinstance(n, int)})}
