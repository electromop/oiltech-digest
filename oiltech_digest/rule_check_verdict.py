"""Итог проверки набора правил агента на эталоне ОС: точный тест Макнемара по сдвигам.

У строки эталона два ответа агента: без новых правил и с ними. Строки, где ответ не поменялся, о наборе ничего не
говорят; смотрим только сдвиги: к эталону (было неверно, стало верно) и от эталона (наоборот). Если набор бесполезен,
сдвиги выпадают как монета, и число сдвигов к эталону подчиняется биномиальному закону с вероятностью 1/2. Отсюда:
«лучше», если столько сдвигов к эталону случайно получается не чаще чем в 10% случаев (односторонний тест); «хуже»,
если так же маловероятно столько сдвигов от эталона; иначе «эффект не виден». Меньше четырёх сдвигов вывода не дают
никогда (даже 3 к 0 случайно выходит в 12,5% случаев), поэтому сразу «эффект не виден».
"""

from __future__ import annotations

from fractions import Fraction
from math import comb
from typing import Any

LEVEL = Fraction(1, 10)
MIN_SHIFTS = 4
BETTER, WORSE, UNSEEN = "better", "worse", "unseen"
LABELS = {BETTER: "лучше", WORSE: "хуже", UNSEEN: "эффект не виден"}
# Ответ администратора на расхождение выборки потока: верно новое решение (к эталону), верно прежнее (от эталона),
# оба неверны (не сдвиг: в тест не идёт).
ANSWERS = ("new", "old", "neither")


def _tail(hits: int, shifts: int) -> Fraction:
    """Вероятность получить случайно не меньше hits сдвигов в одну сторону из shifts (монета)."""
    return Fraction(sum(comb(shifts, count) for count in range(hits, shifts + 1)), 2 ** shifts)


def labeled(check: dict[str, Any]) -> dict[str, int]:
    """Разметка расхождений потока по ответам: сколько «верно новое», «верно прежнее», «оба неверны»."""
    marked = [one.get("answer") for one in ((check.get("details") or {}).get("labels") or {}).values()]
    return {answer: marked.count(answer) for answer in ANSWERS}


def of_check(check: dict[str, Any], *, labels: bool = True) -> dict[str, Any] | None:
    """Итог готовой проверки по её сдвигам и разметке расхождений потока администратором: «верно новое» к эталону,
    «верно прежнее» от него, «оба неверны» не сдвиг; labels=False: только по прогонам. У «Сути и перевода» числа нет:
    «эффект не виден». Проверка не готова: None."""
    if check.get("status") != "done":
        return None
    if (check.get("details") or {}).get("no_count"):
        return {"verdict": UNSEEN, "p": None, "side": None, "toward": 0, "away": 0}
    marked = labeled(check) if labels else {answer: 0 for answer in ANSWERS}
    return mcnemar(int(check.get("toward") or 0) + marked["new"], int(check.get("away") or 0) + marked["old"])


def labels_needed(check: dict[str, Any], *, shift_pct: float) -> int:
    """Сколько расхождений потока ещё ждут разметки: нужна, только если по прогонам «эффект не виден», а сдвиг потока
    больше порога; размечаются все показанные (до 20)."""
    details = check.get("details") or {}
    flow = details.get("flow") or {}
    if (of_check(check, labels=False) or {}).get("verdict") != UNSEEN or float(flow.get("pct") or 0) <= shift_pct:
        return 0
    marked = details.get("labels") or details.get("labels_draft") or {}
    return sum(1 for one in flow.get("discrepancies") or [] if one.get("key") not in marked)


def admission(check: dict[str, Any] | None, *, shift_pct: float) -> dict[str, Any]:
    """Можно ли согласовать предложение по итогу проверки набора его агента: «лучше» можно; «хуже» нельзя; «эффект не
    виден» с причиной словами, а при сдвиге потока больше порога сначала разметка расхождений. Нет готовой проверки:
    нельзя, причина словами."""
    if check is None:
        return _shut(None, "Проверки набора нет: предложение пойдёт во вход следующего недельного сведения; "
                           "согласовать можно, если сведение его повторит")
    if check.get("status") != "done":
        return _shut(None, {
            "queued": "Проверка набора агента ещё идёт: решение после её итога",
            "postponed": "Проверка набора отложена потолком расходов контура: ждёт следующего месяца",
        }.get(check.get("status"),
              "Проверка набора не выполнена: предложение пойдёт во вход следующего недельного сведения; "
              "повторённое сведением проверится заново"))
    verdict = (of_check(check) or {}).get("verdict")
    if verdict == BETTER:
        return {"verdict": BETTER, "allowed": True, "needs_reason": False, "labels_needed": 0, "hint": None}
    if verdict == WORSE:
        return _shut(WORSE, "Набор правил агента на эталоне хуже: отклоните лишнее, через неделю набор проверится "
                            "заново")
    waiting = labels_needed(check, shift_pct=shift_pct)
    if waiting:
        flow = (check.get("details") or {}).get("flow") or {}
        return {**_shut(UNSEEN, f"Сдвиг потока {percent(flow.get('pct'))}% больше {percent(shift_pct)}%: сначала "
                                f"разметьте расхождения, осталось {waiting} из {len(flow.get('discrepancies') or [])}"),
                "labels_needed": waiting}
    return {"verdict": UNSEEN, "allowed": True, "needs_reason": True, "labels_needed": 0,
            "hint": "Эффект не виден: согласовать можно, написав причину словами"}


def _shut(verdict: str | None, hint: str) -> dict[str, Any]:
    return {"verdict": verdict, "allowed": False, "needs_reason": False, "labels_needed": 0, "hint": hint}


def percent(value: Any) -> str:
    """Доля в процентах словами: 6, 16,7."""
    return f"{float(value or 0):g}".replace(".", ",")


def mcnemar(toward: int, away: int) -> dict[str, Any]:
    """Итог по сдвигам к эталону и от него: вердикт (better, worse, unseen), сторона большего перевеса (toward, away)
    и вероятность получить его случайно (меньше четырёх сдвигов: вывода нет, вероятности тоже)."""
    toward, away = max(0, int(toward)), max(0, int(away))
    shifts = toward + away
    if shifts < MIN_SHIFTS:
        return {"verdict": UNSEEN, "p": None, "side": None, "toward": toward, "away": away}
    better, worse = _tail(toward, shifts), _tail(away, shifts)
    side, p = ("toward", better) if better <= worse else ("away", worse)
    verdict = UNSEEN if p > LEVEL else BETTER if side == "toward" else WORSE
    return {"verdict": verdict, "p": round(float(p), 4), "side": side, "toward": toward, "away": away}
