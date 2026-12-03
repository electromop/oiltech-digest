"""Счёт проверки набора правил агента (ядро): ответы прогонов воркера против эталона ОС и выборки потока.

Эталон ОС: у строки ответ без новых правил и с ними; к эталону (было неверно, стало верно), от эталона (наоборот), без
изменений. Ответ «без» берётся из принятого решения, если версия набора та же, иначе из прогона. Итог по сдвигам
считает тест Макнемара (rule_check_verdict). У «Сути и перевода» числа нет: «было / стало» рядом с текстом эксперта.
Поиск: повторный поиск по теме с подсказками и без против ТОП-списка темы.

Выборка потока: ответ «без» это записанное решение агента, «с» из прогона; итог: сколько решений поменяется, доля,
куда (было → стало словами), расхождения для разметки администратором (первые 20) и из них примеры.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from oiltech_digest import rule_check_agents

# Образцов сдвинутых строк эталона в итоге; расхождений выборки потока для разметки администратором.
SAMPLES = 20
DISCREPANCIES = 20


def reference(check: dict[str, Any], rows: list[dict[str, Any]], answers: list[dict[str, Any]],
              identity: dict[str, int | None]) -> dict[str, Any]:
    """Строки эталона: к эталону, от него, без изменений, образцы и откуда взят ответ «без». identity: версия набора
    каждой стороны, чей принятый ответ годится вместо прогона (None: не годится никакой)."""
    details = check["details"] or {}
    by_key = _by_key(answers)
    judge = rule_check_agents.adapter(check["agent"])
    judge.prepare(rows)
    toward = away = unchanged = errors = 0
    samples, baseline = [], {"accepted": 0, "computed": 0}
    for row in rows:
        answer = by_key.get(row["key"]) or {}
        values = {}
        for side in ("with", "without"):
            if side in answer:
                values[side] = _value(judge, row, answer[side])
            elif row.get("accepted") is not None and identity[side] is not None \
                    and row.get("accepted_version") == identity[side]:
                values[side] = judge.accepted(row)
            else:
                values[side] = None
        if "without" not in answer and values["without"] is not None:
            baseline["accepted"] += 1
        elif "without" in answer:
            baseline["computed"] += 1
        before, after = values["without"], values["with"]
        if details.get("no_count"):
            if before is not None or after is not None:
                samples.append({"signal_id": row["signal_id"], "label": row.get("label"), "field": row.get("field"),
                                "expert": row["expected"], "before": before, "after": after})
            else:
                errors += 1
            continue
        if before is None or after is None:
            errors += 1
            continue
        expected = judge.expected(row)
        good_before, good_after = before == expected, after == expected
        direction = "toward" if good_after and not good_before else "away" if good_before and not good_after else None
        toward += direction == "toward"
        away += direction == "away"
        unchanged += direction is None
        if (direction or before != after) and len(samples) < SAMPLES:
            samples.append({"signal_id": row["signal_id"], "label": row.get("label"), "field": row.get("field"),
                            "kind": row.get("kind"), "expected": expected, "before": before, "after": after,
                            "direction": direction})
    if details.get("no_count"):
        return {"rows": len(samples), "toward": 0, "away": 0, "unchanged": 0, "samples": samples, "errors": errors,
                "baseline": baseline}
    return {"rows": toward + away + unchanged, "toward": toward, "away": away, "unchanged": unchanged,
            "samples": samples, "errors": errors, "baseline": baseline}


def flow(agent: str, rows: list[dict[str, Any]], answers: list[dict[str, Any]], *, no_count: bool) -> dict[str, Any]:
    """Выборка потока: ответ «без» это записанное решение, «с» из прогона. У «Сути и перевода» числа нет: тексты
    «было / стало»."""
    by_key = _by_key(answers)
    judge = rule_check_agents.adapter(agent)
    judge.prepare(rows)
    total = changed = errors = 0
    moves: Counter[tuple[str, str]] = Counter()
    discrepancies, texts = [], []
    for row in rows:
        before = judge.accepted(row)
        after = _value(judge, row, (by_key.get(row["key"]) or {}).get("with"))
        if before is None or after is None:
            errors += 1
            continue
        if no_count:
            texts.append({"signal_id": row["signal_id"], "label": row.get("label"), "field": row.get("field"),
                          "before": before, "after": after})
            continue
        total += 1
        if after == before:
            continue
        changed += 1
        was, now = judge.label(before), judge.label(after)
        moves[(was, now)] += 1
        if len(discrepancies) < DISCREPANCIES:
            discrepancies.append({"key": row["key"], "signal_id": row["signal_id"], "label": row.get("label") or "",
                                  "before": was, "after": now})
    if no_count:
        return {"no_count": True, "texts": texts, "errors": errors}
    return {"total": total, "changed": changed, "pct": round(100 * changed / total, 1) if total else 0.0,
            "errors": errors, "moves": [{"before": was, "after": now, "count": count}
                                        for (was, now), count in moves.most_common()],
            "discrepancies": discrepancies}


def search(rows: list[dict[str, Any]], found: dict[str, Any]) -> dict[str, Any]:
    """Сверка повторного поиска с ТОП-списком темы: элемент ТОП найден, если ссылка совпала (ключ адреса) или
    заголовок одного события (основы слов). Тема, у которой упал хоть один из двух поисков, в счёт не идёт: «не
    найдено» там не ответ, а сбой."""
    by_topic = {topic: {side: (runs.get(side) if isinstance(runs.get(side), dict) else {})
                        for side in ("with", "without")}
                for topic, runs in found.items() if isinstance(runs, dict)}
    failed = {topic for topic, runs in by_topic.items()
              if any(one.get("error") or one.get("status") == "error" or not one for one in runs.values())}
    toward = away = unchanged = errors = 0
    samples = []
    for row in rows:
        if row.get("topic") in failed or row.get("topic") not in by_topic:
            errors += 1
            continue
        hit = {side: hits(row, one.get("items") if isinstance(one.get("items"), list) else [])
               for side, one in by_topic[row["topic"]].items()}
        direction = ("toward" if hit["with"] and not hit["without"] else "away" if hit["without"] and not hit["with"]
                     else None)
        toward += direction == "toward"
        away += direction == "away"
        unchanged += direction is None
        samples.append({"signal_id": row["signal_id"], "label": row.get("label"), "with": hit["with"],
                        "without": hit["without"], "direction": direction})
    note = "; ".join(f"{topic}: поиск не ответил ({str(one.get('error') or 'ошибка')[:200]})"
                     for topic in sorted(failed) for one in by_topic[topic].values() if one.get("error") or not one)
    return {"rows": toward + away + unchanged, "toward": toward, "away": away, "unchanged": unchanged,
            "samples": samples[:SAMPLES], "errors": errors,
            "search": {f"{topic}: {side}": {"found": len(one.get("items") or []),
                                            "error": str(one.get("error") or "")[:200] or None}
                       for topic, runs in by_topic.items() for side, one in runs.items()},
            "note": note or None}


def hits(row: dict[str, Any], items: list[dict[str, Any]]) -> bool:
    from oiltech_digest import word_forms
    from oiltech_digest.ingestion.normalize import url_key

    keys = {url_key(url) for url in row.get("urls") or [] if url}
    stems = word_forms.title_stems(str(row.get("title") or row.get("label") or ""))
    for item in items:
        if item.get("url") and url_key(str(item["url"])) in keys:
            return True
        other = word_forms.title_stems(str(item.get("title") or ""))
        if stems and other and len(stems & other) / max(1, min(len(stems), len(other))) >= 0.6:
            return True
    return False


def _by_key(answers: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {str(one.get("key")): one for one in answers if isinstance(one, dict)}


def _value(judge: Any, row: dict[str, Any], given: Any) -> Any:
    return judge.value(row, given) if isinstance(given, dict) and not given.get("error") else None
