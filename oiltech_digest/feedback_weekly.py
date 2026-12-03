"""Недельное сведение (ОС v2, недельный список правил агентов): агент ОС сводит разметки сигналов в один список
предложений правил по агентам.

Вид задачи feedback_weekly на внешнем воркере (контракт 17), полоса пересчётов, одна на недельный срез; модель и
уровень рассуждения из настроек контура ОС. Ядро собирает вход при выдаче: разметки сигналов за 30 дней до конца окна
среза (новые: записанные с прошлого среза; ошибки «только этой карточки» не идут), тексты отметок, на которых они
стоят, без имён авторов, действующие правила агентов, отклонённые смыслы («не предлагать»), предложения прошлого списка
без решения, темы поиска. Воркер без базы зовёт модель один раз и возвращает ответ как есть. Ядро проверяет его кодом
(feedback_weekly_check) и пишет прошедшее предложениями правил в журнал ОС; набор каждого агента списка (действующий
и все его предложения) сразу получает одну проверку (rule_check.check_list). Новый список заменяет прошлый: предложения прошлого списка без решения получают «перенесено в список среза №N».
Отклонённые кандидаты (агентом ОС и кодом) с причиной лежат в итоге среза. Расход: своей стадией.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any, Callable

from oiltech_digest import expert_rules, feedback_rules, feedback_settings, feedback_weekly_check
from oiltech_digest.db import (connection, expert_rules_store, feedback_markup_store, feedback_store,
                               rejected_meanings_store, rule_check_store)
from oiltech_digest.db.feedback_store import PENDING, RULE_PROPOSAL, STALE
from oiltech_digest.feedback_weekly_prompt import OUTPUT_TOKENS, answer_schema, instructions, model_input

logger = logging.getLogger(__name__)

KIND = "feedback_weekly"
STAGE = KIND
PROMPT_VERSION = "2026-11-30.1"
AUTHOR = "Недельное сведение"
_MARKS_LIMIT = 400
_TEXT_CHARS = 600


# --- Постановка (ядро) ---------------------------------------------------------------------------


def enqueue(slice_id: int, *, window_from: datetime, window_to: datetime) -> dict[str, Any]:
    from oiltech_digest import network_policy
    from oiltech_digest.db import repository

    settings = feedback_settings.current()
    route = network_policy.route_ai_bulk()
    return repository.create_background_job(
        KIND, {"slice_id": int(slice_id), "window_from": window_from.isoformat(), "window_to": window_to.isoformat(),
               "model": settings["review_model"], "reasoning": settings["review_reasoning"]},
        queue_name=route.queue_name, execution_region=route.execution_region, capability=route.capability)


# --- Пакет (ядро, при выдаче) --------------------------------------------------------------------


def build_payload(job_payload: dict[str, Any]) -> dict[str, Any]:
    return {"kind": KIND, "model": job_payload.get("model"), "reasoning": job_payload.get("reasoning"),
            "prompt_version": PROMPT_VERSION, "item": build(job_payload)}


def build(job_payload: dict[str, Any]) -> dict[str, Any]:
    """Вход сведения по окну среза задачи."""
    window_from, until = _moment(job_payload["window_from"]), _moment(job_payload["window_to"])
    settings = feedback_settings.current()
    days = int(settings["similar_window_days"])
    rows = [(row, [{key: error.get(key) for key in ("agent", "step", "category", "what", "how", "event_ids", "quote")}
                   for error in row["errors"] or [] if not error.get("only_this_card")])
            for row in feedback_markup_store.marked_between(until - timedelta(days=days), until)]
    cited = sorted({int(n) for _row, errors in rows for error in errors for n in error["event_ids"] or []})
    marks = _marks(cited[-_MARKS_LIMIT:], window_from)
    fresh = {mark["id"] for mark in marks if mark["new"]}
    markups = []
    for row, errors in rows:
        for error in errors:
            # Ошибка новая, если на ней стоит отметка с прошлого среза: новая отметка на карточке переписывает
            # разметку целиком, и время разметки старую ошибку новой не делает.
            error["new"] = any(int(n) in fresh for n in error["event_ids"] or [])
        if errors:
            markups.append({"signal_id": int(row["signal_id"]), "title": row["card_title"],
                            "category": expert_rules.CATEGORIES.get(row["signal_category"] or "", ""),
                            "new": any(error["new"] for error in errors), "errors": errors})
    current = expert_rules_store.current_sets()
    return {
        "prompt_version": PROMPT_VERSION, "limit": expert_rules.LIMIT, "topics": feedback_rules.topics(),
        "threshold": int(settings["rule_threshold_cards"]), "terms_threshold": int(settings["rule_threshold_terms"]),
        "agents": [{"agent": agent, "label": spec.label, "steps": spec.steps,
                    "rules": [{key: rule[key] for key in ("id", "step", "category", "topic", "text")}
                              for rule in (current.get(agent) or {}).get("rules") or []]}
                   for agent, spec in expert_rules.AGENTS.items()],
        "rejected": [{"id": int(one["id"]), "agent": one["agent"], "step": one["step"], "text": one["text"],
                      "kind": one["rule_kind"] or "new"} for one in rejected_meanings_store.active()],
        "pending": [_pending(row) for row in _pending_proposals()],
        "markups": markups, "marks": marks,
    }


def _pending(row: dict[str, Any]) -> dict[str, Any]:
    details = row["details"] or {}
    rule = details.get("rule") or {}
    return {"id": int(row["id"]), "agent": rule.get("agent"), "step": rule.get("step"), "text": rule.get("text"),
            "kind": details.get("rule_kind") or "new", "replaces": details.get("replaces") or []}


def _pending_proposals() -> list[dict[str, Any]]:
    with connection.get_connection() as conn:
        from psycopg.rows import dict_row

        return conn.cursor(row_factory=dict_row).execute(
            f"SELECT * FROM feedback_actions WHERE kind = '{RULE_PROPOSAL}' AND status = '{PENDING}' ORDER BY id"
        ).fetchall()


def _marks(event_ids: list[int], window_from: datetime) -> list[dict[str, Any]]:
    """Отметки разметок без имён авторов: роль, день, тексты (из них цитата), новая ли (с прошлого среза)."""
    from oiltech_digest import feedback_describe
    from oiltech_digest.feedback_review_rules import VERDICT_RU

    rows = feedback_store.marks_by_id(event_ids)
    found = []
    for event_id in event_ids:
        mark = rows.get(event_id)
        if mark is None:
            continue
        undone = mark.get("correction_undone_at") is not None
        found.append({"id": event_id, "signal_id": int(mark["signal_id"]),
                      "role": feedback_describe.role_label(mark.get("role"), without="автор материала"),
                      "day": feedback_describe.day(mark["created_at"]), "new": mark["created_at"] > window_from,
                      "verdict": VERDICT_RU.get(mark.get("verdict") or "", ""), "reason": _cut(mark.get("reason")),
                      "comment": _cut(mark.get("comment")),
                      "title": "" if undone else _cut(mark.get("corrected_title")),
                      "summary": "" if undone else _cut(mark.get("corrected_thesis"))})
    return found


def _cut(value: Any) -> str:
    return " ".join(str(value or "").split())[:_TEXT_CHARS]


def _moment(value: Any) -> datetime:
    return value if isinstance(value, datetime) else datetime.fromisoformat(str(value))


# --- Вызов модели (воркер, без базы) -------------------------------------------------------------


def process_payload(payload: dict[str, Any], heartbeat: Callable[..., None] | None = None) -> dict[str, Any]:
    """Сторона воркера: один вызов модели; ответ как есть, сбой вызова: причиной в итоге."""
    from oiltech_digest.processing.openai_client import output_budget
    from oiltech_digest.processing.pipeline import make_client

    model = str(payload.get("model") or "").strip()
    if not model:
        raise ValueError("feedback_weekly: в задаче нет модели (настройка контура ОС на ядре)")
    item = payload.get("item") or {}
    if heartbeat:
        heartbeat({})
    result: dict[str, Any] = {"feedback_weekly": True, "kind": KIND, "prompt_version": payload.get("prompt_version")}
    try:
        response = make_client().complete_json(
            instructions(item), model_input(item), answer_schema(),
            max_output_tokens=output_budget(OUTPUT_TOKENS, payload.get("reasoning")), model=model,
            reasoning_effort=payload.get("reasoning"))
    except Exception as exc:  # noqa: BLE001 - сбой вызова: срез не выполнен, его окно возьмёт следующий
        return {**result, "error": str(exc)[:300]}
    return {**result, "answer": response.data, "model": response.model, "input_tokens": response.input_tokens,
            "output_tokens": response.output_tokens}


# --- Применение (ядро) ---------------------------------------------------------------------------


def apply_result(result: dict[str, Any], *, job_id: int | None, job_payload: dict[str, Any]) -> dict[str, Any]:
    """Проверить ответ кодом, записать список и закрыть срез; расход своей стадией. Сбой модели или ответ не по схеме:
    срез не выполнен (прошлый список остаётся, окно возьмёт следующий срез)."""
    slice_id = int(job_payload["slice_id"])
    _usage(result, job_id)
    if result.get("error"):
        feedback_store.finish_slice(slice_id, status="failed", note=f"модель: {str(result['error'])[:300]}")
        return {"proposals": 0, "error": result["error"]}
    item = build(job_payload)
    try:
        proposals, candidates = feedback_weekly_check.checked(result.get("answer"), item)
    except ValueError as exc:
        feedback_store.finish_slice(slice_id, status="failed", note=str(exc))
        return {"proposals": 0, "error": str(exc)}
    written = _write(slice_id, proposals, model=str(result.get("model") or "")[:100] or None)
    details = {"rejected": candidates, "markups": len(item["markups"]),
               "new_markups": sum(1 for one in item["markups"] if one["new"]), "carried": written["carried"]}
    feedback_store.finish_slice(slice_id, status="done", details=details,
                                note=f"предложений {len(written['ids'])}, отклонено кандидатов {len(candidates)}")
    by_agent: dict[str, list[int]] = {}
    for action_id, proposal in zip(written["ids"], proposals):
        by_agent.setdefault(proposal["rule"]["agent"], []).append(action_id)
    for agent, ids in by_agent.items():
        # Набор агента целиком проверяется один раз, при сборке списка; дальше только решения администратора.
        try:
            from oiltech_digest import rule_check

            rule_check.check_list(agent, ids, slice_id=slice_id)
        except Exception:  # noqa: BLE001 - один агент не держит проверку остальных
            logger.exception("rule_check_enqueue_failed agent=%s slice=%s", agent, slice_id)
    return {"proposals": len(written["ids"]), "rejected": len(candidates), "carried": written["carried"]}


def _write(slice_id: int, proposals: list[dict[str, Any]], *, model: str | None) -> dict[str, Any]:
    """Новый список одной транзакцией: предложения прошлого списка без решения: «перенесено», затем новые."""
    with connection.get_connection() as conn:
        old = conn.execute(f"SELECT id FROM feedback_actions WHERE kind = '{RULE_PROPOSAL}' AND status = '{PENDING}'"
                           " FOR UPDATE").fetchall()
        for (action_id,) in old:
            feedback_store.set_status(int(action_id), STALE, conn=conn, details={
                "stale_reason": f"перенесено в список среза №{slice_id}", "carried_to_slice": slice_id})
        ids = [feedback_rules.create_proposal(
            proposal["rule"], rule_kind=proposal["kind"], replaces=proposal["replaces"],
            event_ids=proposal["marks"], quote=proposal["quote"], slice_id=slice_id, author=AUTHOR, conn=conn,
            details={"model": model, "prompt_version": PROMPT_VERSION, "signals": proposal["signals"],
                     "against": proposal["against"], "quotes": proposal["quotes"], "carries": proposal["carries"]})
            for proposal in proposals]
        conn.commit()
    return {"ids": ids, "carried": len(old)}


def _usage(result: dict[str, Any], job_id: int | None) -> None:
    from oiltech_digest import config

    try:
        tokens_in, tokens_out = max(0, int(result.get("input_tokens") or 0)), max(0, int(result.get("output_tokens") or 0))
    except (TypeError, ValueError):
        return
    if not tokens_in + tokens_out:
        return
    model = str(result.get("model") or "")[:100] or None
    price_in, price_out = config.price_for_model(model)
    rule_check_store.record_usage(job_id, [{"signal_id": None, "model": model, "input_tokens": tokens_in,
                                            "output_tokens": tokens_out, "cost_usd": round(
                                                (tokens_in * price_in + tokens_out * price_out) / 1_000_000, 6)}],
                                  stage=STAGE, recipe={"prompt_version": PROMPT_VERSION})
