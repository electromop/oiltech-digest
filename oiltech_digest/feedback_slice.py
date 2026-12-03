"""Недельный срез ОС: раз в неделю по настройке (понедельник, 09:00 МСК) недельное сведение
(feedback_weekly) сводит разметки сигналов в один список предложений правил агентам. Кнопки «собрать сейчас» нет.

Окно среза: с конца окна прошлого выполненного среза (у первого: со строки seed) по сейчас; новые в нём
разметки сигналов, записанные агентом ОС по отметкам. Новых разметок нет: модель не зовём. Срез по расписанию не идёт
дважды за неделю, упавший или отложенный своё окно не закрывает: его разметки возьмёт следующий как новые. Перед
постановкой сведения сверяется потолок расходов контура в месяц: расход стадий контура с начала месяца не меньше
потолка, и срез откладывает сведение до следующего месяца, а администратор видит предупреждение. В первый день среза в
месяце (первый понедельник) в журнале появляется задача: случайные отклонённые «Отбором» публикации по темам на
просмотр эксперту. Каждый шаг заодно переводит в «устарело» предложения без решения дольше срока жизни, ставит снова
проверки списков, отложенные потолком в прошлом месяце, и раз в сутки зовёт сторожа решений агента (agent_watch).
"""

from __future__ import annotations

import logging
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from oiltech_digest import (agent_watch, feedback_agent, feedback_journal, feedback_review, feedback_settings,
                            feedback_weekly, rule_check, text_fit)
from oiltech_digest.db import feedback_markup_store, feedback_store, repository
from oiltech_digest.db.feedback_store import PENDING, SAMPLE_TASK
from oiltech_digest.feed_window import MSK

logger = logging.getLogger(__name__)

# Стадии расхода контура ОС под потолком: недельное сведение (и прежний разбор ОС), автопроверка правил эксперта, агент
# ОС по отметке и подгонка текста (задачи по отметкам потолок не держит: их держит предохранитель за сутки).
STAGES = (feedback_weekly.STAGE, feedback_review.STAGE, rule_check.STAGE, feedback_agent.STAGE, text_fit.STAGE)
SLICE_AUTHOR = "Недельный срез"
_SAMPLE_POOL_DAYS = 31


def _now() -> datetime:
    return datetime.now(timezone.utc)


def scheduler_step(now: datetime | None = None) -> dict[str, Any]:
    """Шаг планировщика: «устарело» у предложений без решения; в день и после часа среза по настройке: срез этой
    недели, если его ещё не было; в первый такой день месяца: задача выборки отклонённого."""
    now = now or _now()
    settings = feedback_settings.current()
    result: dict[str, Any] = {"expired": feedback_journal.expire_stale()}
    local = now.astimezone(MSK)
    due = _due(local, settings)
    if due:
        week = local.date() - timedelta(days=local.isoweekday() - 1)
        if not feedback_store.scheduled_this_week(week):
            result["slice"] = run(trigger="schedule", author=None, now=now, week_start=week, settings=settings)
        if local.day <= 7:
            result["sample"] = sample_task(now, settings)
    # Автопроверки правил эксперта: каждый цикл: проверки списков, отложенные потолком; в первый срез месяца:
    # проверка всего набора правил каждого агента против голой инструкции.
    result["checks"] = rule_check.scheduler_step(now, monthly=due and local.day <= 7)
    # Сторож решений агента: раз в сутки с утра, только код; его сбой срез и проверки не держит.
    try:
        result["watch"] = agent_watch.scheduler_step(now)
    except Exception as exc:  # noqa: BLE001
        logger.exception("agent_watch_step_failed")
        result["watch"] = {"error": str(exc)[:300]}
    return result


def run(*, trigger: str, author: str | None, now: datetime, settings: dict[str, Any],
        week_start: date | None = None) -> dict[str, Any]:
    """Срез: окно с прошлого выполненного среза по часам базы, новые разметки сигналов, потолок расходов, задача
    недельного сведения. now: часы расписания (день недели, месяц потолка)."""
    running = feedback_store.running_slice()
    if running is not None:
        return {"skipped": f"срез №{running['id']} ещё идёт"}
    days = int(settings["similar_window_days"])
    window_to = feedback_store.db_now()
    window_from = feedback_store.last_done_window_end() or window_to - timedelta(days=days)
    # Новые разметки с ошибками агентов (не только этой карточки); отклики потребителя входят в разметку сигнала.
    markups = len([row for row in feedback_markup_store.marked_between(window_from, window_to)
                   if any(not error.get("only_this_card") for error in row["errors"] or [])])
    common = {"trigger": trigger, "window_from": window_from, "window_to": window_to, "week_start": week_start,
              "author": author}
    if not markups:
        slice_id = feedback_store.create_slice(status="done", note="новых разметок нет", **common)
        return {"slice_id": slice_id, "status": "done", "signals": 0}
    spent, ceiling = month_spend(now), float(settings["monthly_ceiling_usd"])
    if spent >= ceiling:
        note = (f"потолок расходов контура: ${spent:.2f} из ${ceiling:.2f} в этом месяце; разбор отложен до "
                "следующего месяца")
        slice_id = feedback_store.create_slice(status="postponed", signals=markups, note=note, **common)
        return {"slice_id": slice_id, "status": "postponed", "signals": markups, "note": note}
    slice_id = feedback_store.create_slice(status="running", signals=markups, **common)
    if slice_id is None:
        return {"skipped": "срез этой недели уже есть"}
    try:
        job = feedback_weekly.enqueue(slice_id, window_from=window_from, window_to=window_to)
    except Exception as exc:
        # Срез без задачи не держит следующие: не выполнен, его окно возьмёт следующий.
        feedback_store.finish_slice(slice_id, status="failed", note=f"задача недельного сведения не поставлена: {exc}"[:500])
        raise
    feedback_store.attach_job(slice_id, int(job["id"]))
    return {"slice_id": slice_id, "status": "running", "signals": markups, "job_id": int(job["id"])}


def overview(*, is_admin: bool, now: datetime | None = None) -> dict[str, Any]:
    """Состояние контура для вкладки: последние срезы, следующий по расписанию, расход и потолок, предупреждение."""
    now = now or _now()
    settings = feedback_settings.current()
    slices = feedback_store.slices(limit=5)
    spent, ceiling = month_spend(now), float(settings["monthly_ceiling_usd"])
    last = slices[0] if slices else None
    warning = None
    if spent >= ceiling or (last is not None and last["status"] == "postponed"):
        warning = (f"Потолок расходов контура ОС: ${spent:.2f} из ${ceiling:.2f} в этом месяце. Недельное сведение и "
                   "автопроверка ждут следующего месяца.")
    return {
        "slices": [_slice(row) for row in slices],
        "running": any(row["status"] == "running" for row in slices),
        "next_slice_at": next_slice_at(now, settings).isoformat(),
        "month_spend_usd": round(spent, 2), "ceiling_usd": ceiling,
        "warning": warning if is_admin else None,
        "marks_warning": _marks_warning() if is_admin else None,
        # Недельный список правил: последний сведённый срез с отклонёнными кандидатами; разметок к следующему срезу.
        "rule_list": _rule_list(),
        "markups_waiting": feedback_markup_store.count_marked_after(feedback_store.last_done_window_end()),
    }


def _rule_list() -> dict[str, Any] | None:
    found = feedback_store.last_list_slice()
    if found is None:
        return None
    details = found["details"] or {}
    return {"slice_id": int(found["id"]), "at": found["finished_at"].isoformat() if found["finished_at"] else None,
            "rejected": details.get("rejected") or [], "markups": details.get("markups", 0),
            "new_markups": details.get("new_markups", 0), "carried": details.get("carried", 0)}


def _marks_warning() -> str | None:
    from oiltech_digest import feedback_marks

    return feedback_marks.cap_warning()


def month_spend(now: datetime) -> float:
    local = now.astimezone(MSK)
    return feedback_store.month_spend(STAGES, datetime.combine(local.date().replace(day=1), time(), MSK))


def next_slice_at(now: datetime, settings: dict[str, Any]) -> datetime:
    """Ближайший срез по расписанию (МСК): день и время из настроек. Час этой недели прошёл: через неделю, если срез
    этой недели уже был или его день кончился; иначе он пойдёт на ближайшем цикле планировщика."""
    local = now.astimezone(MSK)
    hour, minute = (int(part) for part in str(settings["slice_time"]).split(":"))
    week = local.date() - timedelta(days=local.isoweekday() - 1)
    moment = datetime.combine(week + timedelta(days=int(settings["slice_weekday"]) - 1), time(hour, minute), MSK)
    if moment > local:
        return moment
    if feedback_store.scheduled_this_week(week) or local.date() != moment.date():
        return moment + timedelta(days=7)
    return local


def sample_task(now: datetime, settings: dict[str, Any]) -> dict[str, Any] | None:
    """Задача выборки на просмотр эксперту: случайные отклонённые «Отбором» за месяц публикации, поровну по темам. Раз
    в месяц; у публикации ленты и материала темы нет (до «Карточки» они не дошли): тема по ключам."""
    from oiltech_digest import signal_themes
    from oiltech_digest.signal_card_pack import _round_robin

    size = int(settings["rejected_sample_size"])
    local = now.astimezone(MSK)
    month = local.strftime("%Y-%m")
    if size <= 0 or feedback_store.task_in_month(SAMPLE_TASK, month):
        return None
    pool = feedback_store.rejected_by_otbor(now - timedelta(days=_SAMPLE_POOL_DAYS), seed=month)
    tags = repository.list_enabled_tags()
    themes = set(signal_themes.names(tags))
    items = []
    for row in pool:
        theme = row["theme"] if row["theme"] in themes else next(iter(signal_themes.candidates(
            f"{row['original_title'] or ''} {row['summary'] or ''}", tags)), "без темы")
        items.append({**row, "theme": theme})
    chosen = _round_robin(items, size, int(local.strftime("%Y%m")))
    publications = [{"signal_id": int(row["id"]), "title": row["title"], "url": row["url"], "theme": row["theme"],
                     "reason": row["verdict_reason"] or row["reject_reason"], "origin": row["origin"]}
                    for row in chosen]
    if not publications:
        return None
    action_id = feedback_store.create_action(
        SAMPLE_TASK, PENDING, agents=["otbor"], author=SLICE_AUTHOR,
        details={"publications": publications, "month": month, "pool": len(pool)})
    return {"action_id": action_id, "publications": len(publications), "pool": len(pool)}


def _due(local: datetime, settings: dict[str, Any]) -> bool:
    hour, minute = (int(part) for part in str(settings["slice_time"]).split(":"))
    return local.isoweekday() == int(settings["slice_weekday"]) and (local.hour, local.minute) >= (hour, minute)


def _slice(row: dict[str, Any]) -> dict[str, Any]:
    return {key: (value.isoformat() if hasattr(value, "isoformat") else value) for key, value in row.items()
            if key in ("id", "trigger", "status", "window_from", "window_to", "signals", "proposals", "note",
                       "author", "created_at", "finished_at", "details")}
