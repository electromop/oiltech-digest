"""Проверка уровня рассуждения агента ОС на эталоне (ОС v2, недельный список правил агентов).

Эталон: предложения правил названных прежних срезов с известными пересказами и отметки администратора с даты. Два шага,
как у прежних проверок: база на ядре, ключ модели там, где идёт прогон.
1. pack (ядро, только чтение): отметки по карточкам без имён авторов (роль), карточка и публикация, как их видит агент
   ОС; эталонные предложения (агент, шаг, текст, отметки основания, смысл: группа пересказов из файла владельца или
   своя у каждого).
2. run (где есть модель): по умолчанию сухой прогон: вызовы и цена до запуска; с run: вызовы теми же функциями, что у
   воркера, и те же проверки кодом, что у ядра. Как на проде, у разметки и сведения свои модели и свои уровни
   рассуждения (настройки агента ОС и сведения): разметка всех карточек идёт на каждом своём уровне один раз, сведение
   на каждом своём уровне поверх этих разметок. Счёт на каждую пару уровней: сколько смыслов эталона нашлось
   (предложение относится к смыслу по общим отметкам основания), сколько пересказов (второе предложение того же смысла),
   сколько предложений без эталона; цена разметки и сведения отдельно. Совет: пара с наибольшим «смыслы минус
   пересказы», при равенстве дешевле (ниже уровень разметки, затем сведения), названная настройками.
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


def plan(pack: dict[str, Any], *, markup_model: str, weekly_model: str, markup_levels: tuple[str, ...],
         weekly_levels: tuple[str, ...]) -> dict[str, Any]:
    """Сухой прогон: вызовы и цена разметки по её уровням и сведения по парам уровней (оценка по длине входа и уровню
    рассуждения; вход сведения взят сверху: все отметки эталона, как будто каждая стоит на ошибке)."""
    from oiltech_digest import feedback_agent, feedback_weekly_prompt

    _check(pack, (markup_model, weekly_model), markup_levels + weekly_levels)
    markup_in = -(-sum(len(feedback_agent.instructions(pack["choices"])) + len(feedback_agent.model_input(item))
                       for item in pack["items"]) // _CHARS_PER_TOKEN)
    fullest = _weekly_item(pack, {int(item["signal_id"]): [{
        "agent": "otbor", "step": "decision", "what": "", "how": "", "quote": "",
        "event_ids": [int(one["id"]) for one in item["marks"]]}] for item in pack["items"]})
    weekly_in = -(-(len(feedback_weekly_prompt.instructions(fullest)) + len(feedback_weekly_prompt.model_input(fullest)))
                  // _CHARS_PER_TOKEN)
    markup = [{"level": level, "calls": len(pack["items"]), "cost_usd": round(_cost(
        markup_model, markup_in, _OUTPUT["markup"] * len(pack["items"]) * _REASONING_FACTOR[level]), 4)}
        for level in markup_levels]
    weekly = [{"markup_level": ml, "weekly_level": wl, "calls": 1, "cost_usd": round(_cost(
        weekly_model, weekly_in, _OUTPUT["weekly"] * _REASONING_FACTOR[wl]), 4)}
        for ml in markup_levels for wl in weekly_levels]
    return {"markup_model": markup_model, "weekly_model": weekly_model, "markup": markup, "weekly": weekly,
            "cost_usd": round(sum(one["cost_usd"] for one in markup + weekly), 4), "cards": len(pack["items"]),
            "reference": len(pack["reference"]), "meanings": len({one["meaning"] for one in pack["reference"]})}


def run(pack: dict[str, Any], *, markup_model: str, weekly_model: str, markup_levels: tuple[str, ...],
        weekly_levels: tuple[str, ...], client: Any = None) -> dict[str, Any]:
    """Прогон: разметка карточек на каждом своём уровне, сведение на каждом своём уровне поверх неё, счёт по смыслам
    эталона на пару уровней, цена по факту отдельно."""
    from oiltech_digest import feedback_agent, feedback_markup, feedback_weekly_check, feedback_weekly_prompt
    from oiltech_digest.processing.openai_client import output_budget
    from oiltech_digest.processing.pipeline import make_client

    _check(pack, (markup_model, weekly_model), markup_levels + weekly_levels)
    client = client or make_client()
    marks = {int(key): value for key, value in pack["marks"].items()}
    markup_report, report = [], []
    for markup_level in markup_levels:
        cost, failed = 0.0, 0
        markups: dict[int, list[dict[str, Any]]] = {}
        for item in pack["items"]:
            try:
                response = client.complete_json(
                    feedback_agent.instructions(pack["choices"]), feedback_agent.model_input(item),
                    feedback_agent.answer_schema(), max_output_tokens=output_budget(2500, markup_level),
                    model=markup_model, reasoning_effort=markup_level)
            except Exception:  # noqa: BLE001 - сбой карточки: её разметки нет
                failed += 1
                continue
            cost += _cost(markup_model, int(response.input_tokens or 0), int(response.output_tokens or 0))
            own = [marks[int(one["id"])] for one in item["marks"] if int(one["id"]) in marks]
            answer = response.data if isinstance(response.data, dict) else {}
            errors, _refused = feedback_markup.checked(answer.get("errors"), own, [])
            markups[int(item["signal_id"])] = [one for one in errors if not one["only_this_card"]]
        markup_report.append({"level": markup_level, "cards": len(markups), "failed": failed,
                              "errors": sum(len(one) for one in markups.values()), "cost_usd": round(cost, 4),
                              "markups": {str(signal_id): errors for signal_id, errors in markups.items() if errors}})
        weekly = _weekly_item(pack, markups)
        for weekly_level in weekly_levels:
            row = {"markup_level": markup_level, "weekly_level": weekly_level}
            try:
                response = client.complete_json(
                    feedback_weekly_prompt.instructions(weekly), feedback_weekly_prompt.model_input(weekly),
                    feedback_weekly_prompt.answer_schema(),
                    max_output_tokens=output_budget(feedback_weekly_prompt.OUTPUT_TOKENS, weekly_level),
                    model=weekly_model, reasoning_effort=weekly_level)
                proposals, candidates = feedback_weekly_check.checked(response.data, weekly)
            except Exception as exc:  # noqa: BLE001 - сбой сведения: пара без предложений
                report.append({**row, "error": str(exc)[:300]})
                continue
            report.append({**row, **score(proposals, pack["reference"]), "cost_usd": round(_cost(
                weekly_model, int(response.input_tokens or 0), int(response.output_tokens or 0)), 4),
                "list": [_listed(one, pack["reference"]) for one in proposals], "candidates": candidates})
    return {"markup_model": markup_model, "weekly_model": weekly_model, "markup": markup_report, "pairs": report,
            "advice": advice(report)}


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
        meaning = _meaning(proposal, reference)
        if meaning is None:
            unmatched += 1
            continue
        hit[meaning] = hit.get(meaning, 0) + 1
    return {"proposals": len(proposals), "meanings_found": len(hit), "meanings_total": len(meanings),
            "retellings": sum(count - 1 for count in hit.values()), "unmatched": unmatched}


def advice(pairs: list[dict[str, Any]]) -> dict[str, str] | None:
    """Совет настройками контура: пара уровней с наибольшим «смыслы минус пересказы», при равенстве дешевле."""
    scored = [one for one in pairs if "meanings_found" in one]
    if not scored:
        return None
    best = min(scored, key=lambda one: (one["retellings"] - one["meanings_found"], LEVELS.index(one["markup_level"]),
                                        LEVELS.index(one["weekly_level"])))
    return {"agent_reasoning": best["markup_level"], "review_reasoning": best["weekly_level"]}


def _meaning(proposal: dict[str, Any], reference: list[dict[str, Any]]) -> str | None:
    """Смысл эталона с наибольшим числом общих отметок основания; общих нет: None."""
    cited = set(proposal["marks"])
    best = max(reference, key=lambda one: len(cited & set(one["event_ids"])), default=None)
    return best["meaning"] if best is not None and cited & set(best["event_ids"]) else None


def _listed(proposal: dict[str, Any], reference: list[dict[str, Any]]) -> dict[str, Any]:
    """Предложение в отчёте: текст, вид, основание и смысл эталона, чтобы сверять по существу, а не только счётом."""
    rule = proposal["rule"]
    return {"agent": rule.get("agent"), "step": rule.get("step"), "category": rule.get("category") or "",
            "topic": rule.get("topic") or "", "kind": proposal["kind"], "text": rule.get("text"),
            "replaces": proposal["replaces"], "signals": proposal["signals"], "marks": proposal["marks"],
            "quote": proposal["quote"], "meaning": _meaning(proposal, reference)}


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
