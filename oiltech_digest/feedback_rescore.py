"""Пересчёт баллов по отметке ОС администратора (ОС v2).

«Оценка завышена»: второй вызов «Карточки» (signal_scores) по полосе пересчётов NL, одна задача на карточку, пока
прежняя не выполнена; во входе оценка и обоснование человека и прежний итог (signal_scores_prompt.human_lines). Ядро
пишет новые баллы, только если ступень не выше прежней (той, что была при отметке); иначе баллы прежние, в журнале «агент
не согласился», а отметка идёт в разметку для правил. Новые баллы отменяются из журнала: прежние вернутся.

Смена стадии или даты события (поле «Атрибуты сигнала» или перенос агентом ОС): баллы «пересчитываются», второй вызов
ставится потоком дня, как у «Не того блока»: стадия держит «Зрелость», дата события даёт «Свежесть».
"""

from __future__ import annotations

import logging
from typing import Any

from psycopg.types.json import Json

from oiltech_digest import config, signal_scoring
from oiltech_digest.db import connection, feedback_marks_store, repository
from oiltech_digest.db.feedback_marks_store import SCORES, TRIGGER

logger = logging.getLogger(__name__)

KIND = "signal_scores"


def enqueue(signal_id: int) -> dict[str, Any] | None:
    """Задача пересчёта по «Оценка завышена»: полоса пересчётов, модель второго вызова."""
    from oiltech_digest import network_policy, signal_scores

    try:
        model = signal_scores.configured_model()
    except signal_scores.ScoresSetupError:
        logger.warning("feedback_rescore: второй вызов «Карточки» не настроен, пересчёт ждёт")
        return None
    route = network_policy.route_ai_bulk()
    return repository.create_background_job(
        KIND, {"signal_ids": [int(signal_id)], "model": model, "reasoning": config.SIGNAL_SCORES_REASONING,
               "trigger": TRIGGER},
        queue_name=route.queue_name, execution_region=route.execution_region, capability=route.capability)


def hints(job_payload: dict[str, Any], signal_ids: list[int]) -> dict[int, dict[str, Any]]:
    """Оценка человека во вход пересчёта: у задачи по отметке, по карточкам с ждущей «Оценка завышена»: обоснование
    последней отметки, прежние балл и ступень первой (новая ступень не выше её)."""
    if job_payload.get("trigger") != TRIGGER:
        return {}
    found: dict[int, dict[str, Any]] = {}
    for signal_id in signal_ids:
        actions = feedback_marks_store.pending_actions(int(signal_id), SCORES)
        if not actions:
            continue
        event_ids = sorted({int(one) for action in actions for one in action["event_ids"]})
        marks = feedback_marks_store.mark_rows(event_ids)
        latest = marks.get(event_ids[-1]) or {}
        first = feedback_marks_store.part_of(actions[0], SCORES) or {}
        band = first.get("band_before")
        found[int(signal_id)] = {
            "event_ids": event_ids, "reason": latest.get("reason") or latest.get("comment") or "",
            "score_before": first.get("score_before"), "band_label": signal_scoring.BAND_LABELS.get(band or ""),
        }
    return found


def echoed(row: dict[str, Any]) -> bool:
    """Ответ задачи по отметке: воркер вернул номера отметок, с оценкой которых считал."""
    return any(isinstance(one, int) for one in row.get("human_event_ids") or [])


def pending(signal_id: int, row: dict[str, Any]) -> dict[str, Any] | None:
    """Шёл ли этот ответ пересчётом по отметке: ждущие «Оценка завышена» карточки, которые вошли в задачу (номера
    отметок вернул воркер), и прежний балл по базе (воркеру не верим)."""
    echoed = {int(one) for one in row.get("human_event_ids") or [] if isinstance(one, int)}
    if not echoed:
        return None
    actions = [action for action in feedback_marks_store.pending_actions(int(signal_id), SCORES)
               if echoed & {int(one) for one in action["event_ids"]}]
    if not actions:
        return None
    first = feedback_marks_store.part_of(actions[0], SCORES) or {}
    return {"event_ids": sorted(echoed & {int(one) for action in actions for one in action["event_ids"]}),
            "score_before": first.get("score_before")}


def refusal(hinted: dict[str, Any], values: dict[str, Any]) -> str | None:
    """Новая ступень выше прежней: баллы не пишутся, «агент не согласился»."""
    order = signal_scoring.BAND_ORDER
    # Обе ступени по нынешним границам: пока отметка ждала, границы могли сменить.
    before, after = signal_scoring.band(hinted.get("score_before")), values.get("band")
    if before in order and after in order and order.index(after) < order.index(before):
        labels = signal_scoring.BAND_LABELS
        return (f"агент не согласился: новая ступень «{labels[after]}» выше прежней «{labels[before]}», баллы "
                "прежние")
    return None


def settle(signal_id: int, hinted: dict[str, Any], *, change: dict[str, Any] | None = None,
           refused: str | None = None) -> None:
    """Итог пересчёта у отметок, что в него вошли: изменение баллов (последней из них) или отказ (у всех)."""
    from oiltech_digest import feedback_marks

    event_ids = hinted["event_ids"]
    latest = event_ids[-1]
    reason = [{"field": "scores", "label": "Баллы", "reason": refused}] if refused else []
    feedback_marks.settle(signal_id, SCORES, event_ids,
                          changes={latest: [change]} if change else None,
                          refused={one: reason for one in event_ids} if refused else None)


def after_card_change(signal_id: int) -> bool:
    """Стадия или дата события сменились: баллы «пересчитываются», второй вызов ставится потоком дня. False: карточку
    второй вызов не оценивает или баллов у неё ещё нет (их поставит шаг дня)."""
    from oiltech_digest import signal_scores
    from oiltech_digest.db import signal_scores_store

    if not signal_scores_store.scorable_ids([signal_id]):
        return False
    with connection.get_connection() as conn:
        marked = conn.execute(
            "UPDATE signals SET scores_stale_since = now(), decision_log = COALESCE(decision_log, '[]'::jsonb) ||"
            " %s::jsonb, updated_at = now() WHERE id = %s AND scores_recipe IS NOT NULL RETURNING id",
            (Json([{"stage": "Человек", "text": "Стадия или дата события сменились: баллы пересчитываются"}]),
             int(signal_id))).fetchone()
        conn.commit()
    if marked is None:
        return False
    try:
        signal_scores.enqueue([int(signal_id)], trigger="attributes")
    except signal_scores.ScoresSetupError:
        return False
    return True
