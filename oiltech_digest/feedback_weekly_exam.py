"""Проверка уровня рассуждения агента ОС на эталоне (ОС v2, недельный список правил агентов).

Эталон: предложения правил названных прежних срезов с известными пересказами и отметки администратора с даты. Два шага,
как у прежних проверок: база на ядре, ключ модели там, где идёт прогон.
1. pack (ядро, только чтение): отметки по карточкам без имён авторов (роль), карточка и публикация, как их видит агент
   ОС; эталонные предложения (агент, шаг, текст, отметки основания, смысл: группа пересказов из файла владельца или
   своя у каждого). Модели как на проде: разметка на модели агента ОС, сведение на модели недельного сведения; уровень
   рассуждения меряется у обоих вызовов вместе.
2. run (где есть модель): по умолчанию сухой прогон: вызовы и цена по уровням до запуска; с run: по каждому уровню
   разметка каждой карточки и одно недельное сведение теми же функциями, что у воркера, и те же проверки кодом, что у
   ядра. Счёт: сколько смыслов эталона нашлось (предложение относится к смыслу по общим отметкам основания), сколько
   пересказов (второе предложение того же смысла), сколько предложений без эталона, цена. Совет: самый низкий уровень с
   наибольшим «смыслы минус пересказы».
Действующие правила в прогоне пустые: эталонные предложения делались, пока их не было.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from oiltech_digest import config

LEVELS = ("low", "medium", "high")
_CHARS_PER_TOKEN = 3
_OUTPUT = {"markup": 400, "weekly": 2500}
_REASONING_FACTOR = {"low": 2, "medium": 4, "high": 8}


class ExamError(ValueError):
    """Проверку нельзя провести: пустой эталон, модель без цены или не из линейки gpt-6, не та выгрузка."""


# --- Эталон (ядро, только чтение) ----------------------------------------------------------------


def build_pack(since: datetime, *, slices: list[int], meanings: dict[str, str] | None = None) -> dict[str, Any]:
    """Отметки администратора с даты по карточкам и предложения правил названных срезов. meanings: номер предложения →
    смысл (группа пересказов); без него у каждого предложения свой смысл."""
    from psycopg.rows import dict_row

    from oiltech_digest import feedback_agent
    from oiltech_digest.db import connection, feedback_store

    with connection.get_connection() as conn:
        signals = [int(row[0]) for row in conn.execute(
            "SELECT DISTINCT sfe.signal_id FROM signal_feedback_events sfe JOIN users u ON u.id = sfe.user_id"
            " AND u.role = 'admin' WHERE sfe.signal_id IS NOT NULL AND sfe.created_at >= %s ORDER BY 1",
            (since,)).fetchall()]
        proposals = conn.cursor(row_factory=dict_row).execute(
            "SELECT id, event_ids, details FROM feedback_actions WHERE kind = 'rule_proposal' AND slice_id = ANY(%s)"
            " ORDER BY id", (list(slices),)).fetchall()
    until = feedback_store.db_now()
    items, marks = [], {}
    for signal_id in signals:
        found = feedback_store.signal_marks([signal_id], since - timedelta(days=1), until).get(signal_id) or []
        item = feedback_agent.exam_item(signal_id, found)
        if item is None:
            continue
        items.append(item)
        for mark in found:
            marks[str(mark["id"])] = {key: mark.get(key) for key in (
                "id", "signal_id", "verdict", "reason", "comment", "corrected_title", "corrected_thesis")} | {
                "correction_undone_at": None if mark.get("correction_undone_at") is None else "undone"}
    reference = []
    for row in proposals:
        rule = (row["details"] or {}).get("rule") or {}
        reference.append({"id": int(row["id"]), "agent": rule.get("agent"), "step": rule.get("step"),
                          "text": rule.get("text"), "event_ids": [int(one) for one in row["event_ids"] or []],
                          "meaning": (meanings or {}).get(str(row["id"])) or f"№{row['id']}"})
    return {"kind": "feedback_weekly_exam", "since": since.isoformat(), "slices": list(slices),
            "choices": feedback_agent.build_payload({"signal_ids": []})["choices"], "items": items, "marks": marks,
            "reference": reference}


# --- Прогон (где есть модель) --------------------------------------------------------------------


def plan(pack: dict[str, Any], *, markup_model: str, weekly_model: str, levels: tuple[str, ...]) -> dict[str, Any]:
    """Сухой прогон: вызовы и цена по уровням (оценка по длине входа и уровню рассуждения). Разметка и сведение на своих
    моделях, как на проде: модель агента ОС и модель недельного сведения."""
    from oiltech_digest import feedback_agent, feedback_weekly_prompt

    _check(pack, (markup_model, weekly_model), levels)
    markup_tokens = -(-sum(len(feedback_agent.instructions(pack["choices"])) + len(feedback_agent.model_input(item))
                           for item in pack["items"]) // _CHARS_PER_TOKEN)
    weekly_tokens = -(-len(feedback_weekly_prompt.model_input(_weekly_item(pack, {}))) * 2 // _CHARS_PER_TOKEN)
    found = []
    for level in levels:
        factor = _REASONING_FACTOR[level]
        markup_out, weekly_out = _OUTPUT["markup"] * len(pack["items"]) * factor, _OUTPUT["weekly"] * factor
        cost = _cost(markup_model, markup_tokens, markup_out) + _cost(weekly_model, weekly_tokens, weekly_out)
        found.append({"level": level, "calls": len(pack["items"]) + 1, "input_tokens": markup_tokens + weekly_tokens,
                      "output_tokens": markup_out + weekly_out, "cost_usd": round(cost, 4)})
    return {"markup_model": markup_model, "weekly_model": weekly_model, "levels": found,
            "cost_usd": round(sum(one["cost_usd"] for one in found), 4), "cards": len(pack["items"]),
            "reference": len(pack["reference"]), "meanings": len({one["meaning"] for one in pack["reference"]})}


def run(pack: dict[str, Any], *, markup_model: str, weekly_model: str, levels: tuple[str, ...],
        client: Any = None) -> dict[str, Any]:
    """Прогон по уровням: разметка карточек на модели агента ОС, сведение на модели сведения, счёт по смыслам
    эталона, цена по факту."""
    from oiltech_digest import feedback_agent, feedback_markup, feedback_weekly_check, feedback_weekly_prompt
    from oiltech_digest.processing.openai_client import output_budget
    from oiltech_digest.processing.pipeline import make_client

    _check(pack, (markup_model, weekly_model), levels)
    client = client or make_client()
    marks = {int(key): value for key, value in pack["marks"].items()}
    report = []
    for level in levels:
        cost = 0.0
        markups: dict[int, list[dict[str, Any]]] = {}
        for item in pack["items"]:
            try:
                response = client.complete_json(
                    feedback_agent.instructions(pack["choices"]), feedback_agent.model_input(item),
                    feedback_agent.answer_schema(), max_output_tokens=output_budget(2500, level), model=markup_model,
                    reasoning_effort=level)
            except Exception:  # noqa: BLE001 - сбой карточки: её разметки нет
                continue
            cost += _cost(markup_model, int(response.input_tokens or 0), int(response.output_tokens or 0))
            own = [marks[int(one["id"])] for one in item["marks"] if int(one["id"]) in marks]
            answer = response.data if isinstance(response.data, dict) else {}
            errors, _refused = feedback_markup.checked(answer.get("errors"), own, [])
            markups[int(item["signal_id"])] = [one for one in errors if not one["only_this_card"]]
        weekly = _weekly_item(pack, markups)
        proposals: list[dict[str, Any]] = []
        try:
            response = client.complete_json(
                feedback_weekly_prompt.instructions(weekly), feedback_weekly_prompt.model_input(weekly),
                feedback_weekly_prompt.answer_schema(),
                max_output_tokens=output_budget(feedback_weekly_prompt.OUTPUT_TOKENS, level), model=weekly_model,
                reasoning_effort=level)
            cost += _cost(weekly_model, int(response.input_tokens or 0), int(response.output_tokens or 0))
            proposals, _candidates = feedback_weekly_check.checked(response.data, weekly)
        except Exception as exc:  # noqa: BLE001 - сбой сведения: уровень без предложений
            report.append({"level": level, "error": str(exc)[:300], "cost_usd": round(cost, 4)})
            continue
        report.append({"level": level, **score(proposals, pack["reference"]), "cost_usd": round(cost, 4)})
    return {"markup_model": markup_model, "weekly_model": weekly_model, "levels": report, "advice": advice(report)}


def _cost(model: str, tokens_in: int, tokens_out: int) -> float:
    price_in, price_out = config.price_for_model(model)
    return (tokens_in * price_in + tokens_out * price_out) / 1_000_000


def score(proposals: list[dict[str, Any]], reference: list[dict[str, Any]]) -> dict[str, Any]:
    """Смыслы эталона, которые нашлись (по общим отметкам основания с эталонным предложением), пересказы (второе
    предложение того же смысла) и предложения без эталона."""
    meanings = {one["meaning"] for one in reference}
    hit: dict[str, int] = {}
    unmatched = 0
    for proposal in proposals:
        cited = set(proposal["marks"])
        best = max(reference, key=lambda one: len(cited & set(one["event_ids"])), default=None)
        if best is None or not cited & set(best["event_ids"]):
            unmatched += 1
            continue
        hit[best["meaning"]] = hit.get(best["meaning"], 0) + 1
    return {"proposals": len(proposals), "meanings_found": len(hit), "meanings_total": len(meanings),
            "retellings": sum(count - 1 for count in hit.values()), "unmatched": unmatched}


def advice(report: list[dict[str, Any]]) -> str | None:
    scored = [one for one in report if "meanings_found" in one]
    if not scored:
        return None
    best = max(one["meanings_found"] - one["retellings"] for one in scored)
    return next(one["level"] for one in scored if one["meanings_found"] - one["retellings"] == best)


def _weekly_item(pack: dict[str, Any], markups: dict[int, list[dict[str, Any]]]) -> dict[str, Any]:
    """Вход сведения, как его собирает ядро (feedback_weekly.build): все разметки новые, правил нет."""
    from oiltech_digest import expert_rules, feedback_describe
    from oiltech_digest.feedback_review_rules import VERDICT_RU

    cited = sorted({n for errors in markups.values() for error in errors for n in error["event_ids"]})
    marks = {int(key): value for key, value in pack["marks"].items()}
    return {
        "prompt_version": "exam", "limit": expert_rules.LIMIT, "topics": [], "threshold": 3, "terms_threshold": 1,
        "agents": [{"agent": agent, "label": spec.label, "steps": spec.steps, "rules": []}
                   for agent, spec in expert_rules.AGENTS.items()],
        "rejected": [], "pending": [],
        "markups": [{"signal_id": signal_id, "title": "", "category": "", "new": True,
                     "errors": [{**error, "new": True} for error in errors]}
                    for signal_id, errors in markups.items() if errors],
        "marks": [_mark(marks[n], VERDICT_RU, feedback_describe) for n in cited if n in marks],
    }


def _mark(mark: dict[str, Any], verdicts: dict[str, str], describe: Any) -> dict[str, Any]:
    """Отметка эталона во входе сведения, как у ядра: отменённая правка текста в цитату не идёт."""
    undone = mark.get("correction_undone_at") is not None
    return {"id": int(mark["id"]), "signal_id": int(mark["signal_id"]), "new": True,
            "role": describe.role_label("admin", without="автор материала"), "day": "",
            "verdict": verdicts.get(mark.get("verdict") or "", ""), "reason": mark.get("reason") or "",
            "comment": mark.get("comment") or "", "title": "" if undone else mark.get("corrected_title") or "",
            "summary": "" if undone else mark.get("corrected_thesis") or ""}


def _check(pack: dict[str, Any], models: tuple[str, ...], levels: tuple[str, ...]) -> None:
    if pack.get("kind") != "feedback_weekly_exam":
        raise ExamError("это не выгрузка feedback-weekly-exam-pack")
    if not pack.get("items") or not pack.get("reference"):
        raise ExamError("эталон пуст: нет отметок или предложений названных срезов")
    for model in models:
        if not model.startswith("gpt-6"):
            raise ExamError(f"модель {model} не из линейки gpt-6")
        if not any(model.startswith(prefix) for prefix in config.OPENAI_MODEL_PRICES):
            raise ExamError(f"у модели {model} нет цены в OPENAI_MODEL_PRICES")
    wrong = [level for level in levels if level not in LEVELS]
    if wrong or not levels:
        raise ExamError(f"уровни рассуждения: {', '.join(LEVELS)}")
