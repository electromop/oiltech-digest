"""Сторож решений агента: после согласования набора правил смотрит, не сдвинулись ли решения агента резко.

Шаг планировщика раз в сутки (с 08:00 по Москве, после ночного радара), только код, моделей не зовёт. У каждого агента
с действующей версией набора правил доли его решений на этой версии сравниваются с долями за 14 дней до её выпуска; это
окно считается один раз, в первый день на версии (у баллов каждый раз: ступени меняет и сдвиг границ). «Отбор»: доли
принятых бизнеса, технологий и «другого» среди всех решений; баллы: доли ступеней; «Карточка»: доли тем и типов
события; «Дедуп»: доля «одно событие» среди решённых пар обоих судей (доля, а не число: прогоны разного размера); поиск
радара: новых находок на тему за прогон. Меньше 20 решений в любом окне: сторож молчит. Доля изменилась больше чем в
1,5 раза (в том числе была и пропала или появилась): строка «Тревога сторожа» во вкладке «Изменение правил агентов» с
версией, долями до и после и кнопкой «Откатить» (подтверждение как у отката версии). По той же версии строка не
повторяется; версия больше не действует: тревога «устарело». Пороги: настройки контура ОС.
"""

from __future__ import annotations

import logging
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, NamedTuple

from oiltech_digest import feedback_rules, feedback_settings
from oiltech_digest.db import agent_watch_store, connection, expert_rules_store, feedback_store
from oiltech_digest.db.feedback_store import DONE, PENDING, STALE, WATCH_ALARM
from oiltech_digest.feed_window import MSK
from oiltech_digest.feedback_describe import CATEGORY_RU
from oiltech_digest.feedback_journal_base import STATUS_RU, JournalNotFound, JournalRefused
from oiltech_digest.signal_scoring import BAND_LABELS

logger = logging.getLogger(__name__)

WATCH_HOUR = 8
AUTHOR = "Сторож решений"
_CARD_FIELDS = {"theme": "тема", "event_type": "тип события"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


# --- Метрики агентов: решений в окне и доли по ключам ---------------------------------------------


class Share(NamedTuple):
    """Доля решений окна: подпись, значение (процент; у поиска: среднее на прогон) и решений за ним."""
    label: str
    value: float
    count: int


def _shares(total: int, counts: Counter, labels: dict[str, str]) -> tuple[int, dict[str, Share]]:
    """Доли в процентах от всех решений окна по ключам labels."""
    return total, {key: Share(label, round(100 * counts.get(key, 0) / total, 1) if total else 0.0, counts.get(key, 0))
                   for key, label in labels.items()}


def _otbor(**window: Any):
    counts = agent_watch_store.otbor(**window)
    return _shares(sum(counts.values()), counts, {key: f"принято «{label}»" for key, label in CATEGORY_RU.items()})


def _scores(**window: Any):
    counts = agent_watch_store.scores(**window)
    return _shares(sum(counts.values()), counts, {key: f"ступень «{label}»" for key, label in BAND_LABELS.items()})


def _card(**window: Any):
    total, counts = agent_watch_store.card(**window)
    keys = {(field, value): f"{field}:{value}" for field, value in counts}
    return _shares(total, Counter({keys[pair]: count for pair, count in counts.items()}),
                   {key: f"{_CARD_FIELDS[field]} «{value or 'не определено'}»" for (field, value), key in keys.items()})


def _dedup(**window: Any):
    counts = agent_watch_store.dedup(**window)
    return _shares(sum(counts.values()), counts, {"same": "«одно событие» среди пар"})


def _search(**window: Any):
    findings, runs = agent_watch_store.search(**window)
    return findings, {"mean": Share("новых находок на тему за прогон", round(findings / runs, 1) if runs else 0.0,
                                    findings)}


METRICS: dict[str, Callable[..., tuple[int, dict[str, Share]]]] = {
    "otbor": _otbor, "scores": _scores, "card": _card, "dedup": _dedup, "search": _search}


def shifted(before: float, after: float, ratio: float) -> bool:
    """Доля изменилась больше чем в ratio раз (была и пропала или появилась: тоже)."""
    if before == after:
        return False
    if before == 0 or after == 0:
        return True
    return max(after / before, before / after) > ratio


# --- Шаг планировщика ----------------------------------------------------------------------------


def scheduler_step(now: datetime | None = None) -> dict[str, Any]:
    """Раз в сутки с WATCH_HOUR по Москве: доли решений каждого агента с действующей версией набора; тревоги."""
    now = now or _now()
    local = now.astimezone(MSK)
    if local.hour < WATCH_HOUR:
        return {"skipped": f"сторож смотрит раз в сутки с {WATCH_HOUR:02d}:00 МСК"}
    if agent_watch_store.ran_on(local.date()):
        return {"skipped": "сегодня сторож уже смотрел"}
    settings = feedback_settings.current()
    current = expert_rules_store.current_sets()
    agents: dict[str, Any] = {}
    for agent, found in current.items():
        if agent not in METRICS:
            continue
        try:
            agents[agent] = watch(agent, found, settings)
        except Exception as exc:  # noqa: BLE001 - один агент не держит остальных
            logger.exception("agent_watch_failed agent=%s", agent)
            agents[agent] = {"error": str(exc)[:300]}
    result = {"agents": agents, "stale": _settle(current)}
    agent_watch_store.record(local.date(), result)
    return result


def watch(agent: str, found: dict[str, Any], settings: dict[str, Any]) -> dict[str, Any]:
    """Доли решений агента на действующей версии против окна до неё; сдвиг: тревога (одна на версию)."""
    version, start = int(found["version"]), found["created_at"]
    days, minimum = int(settings["watch_days"]), int(settings["watch_min_decisions"])
    after_total, after = METRICS[agent](version=version)
    seen: dict[str, Any] = {"version": version, "after": after_total}
    # Окно до версии закрыто её выпуском и считается один раз, в первый день. Время решений «Отбора», «Дедупа» и поиска
    # лежит в задачах, а задачи старше срока хранения удаляются: посчитанное снова, окно таяло бы с каждым днём.
    # Баллы: их время лежит в самой карточке, а ступени после сдвига границ пересчитаны, и посчитанные до него доли
    # сравнивали бы разные шкалы.
    kept = None if agent == "scores" else agent_watch_store.before_version(agent, version)
    if kept is not None:
        days, before_total, shares = kept
        before = {key: Share(*one) for key, one in shares.items()}
    else:
        before_total, before = METRICS[agent](since=start - timedelta(days=days), until=start)
        seen.update(days=days, before_shares=before)
    seen["before"] = before_total
    if before_total < minimum:
        return {**seen, "quiet": f"решений за {days} дней до версии {version}: {before_total}, нужно не меньше "
                                 f"{minimum}"}
    if after_total < minimum:
        return {**seen, "quiet": f"решений на версии {version}: {after_total}, нужно не меньше {minimum}"}
    unit = "" if agent == "search" else "%"
    shifts = []
    for key in sorted(set(before) | set(after)):
        # Доля, которой в одном из окон нет (новая тема или пропавшая): там 0.
        label = (after.get(key) or before[key]).label
        was, became = before.get(key, Share(label, 0.0, 0)), after.get(key, Share(label, 0.0, 0))
        if shifted(was.value, became.value, float(settings["watch_ratio"])):
            shifts.append({"key": key, "label": label, "before": was.value, "after": became.value,
                           "before_count": was.count, "after_count": became.count, "unit": unit})
    seen["shifts"] = shifts
    if shifts and not agent_watch_store.alarm_exists(int(found["id"])):
        seen["alarm_id"] = feedback_store.create_action(
            WATCH_ALARM, PENDING, agents=[agent], author=AUTHOR,
            details={"agent": agent, "set_id": int(found["id"]), "version": version,
                     "proposal_id": found["action_id"], "shifts": shifts, "days": days,
                     "windows": {"before": before_total, "after": after_total}})
    return seen


def _settle(current: dict[str, dict[str, Any]]) -> int:
    """Тревоги версий, которые больше не действуют (откат, новое согласование): «устарело»."""
    live = {int(found["id"]) for found in current.values()}
    gone = [alarm for alarm in agent_watch_store.pending_alarms()
            if int((alarm["details"] or {}).get("set_id") or 0) not in live]
    with connection.get_connection() as conn:
        for alarm in gone:
            feedback_store.set_status(int(alarm["id"]), STALE, conn=conn, details={
                "stale_reason": f"версия {(alarm['details'] or {}).get('version')} набора больше не действует"})
        conn.commit()
    return len(gone)


# --- Откат из тревоги ----------------------------------------------------------------------------


def rollback(alarm_id: int, *, author: str | None, user_id: int | None) -> dict[str, Any]:
    """«Откатить» из тревоги: сдвиг дал набор целиком, поэтому снимается всё согласованное подряд из того же недельного
    списка, что и эта версия; действующей снова становится версия до них."""
    alarm = feedback_store.get_action(alarm_id)
    if alarm is None or alarm["kind"] != WATCH_ALARM:
        raise JournalNotFound(f"тревоги сторожа №{int(alarm_id)} нет")
    if alarm["status"] != PENDING:
        raise JournalRefused(f"тревога уже не ждёт решения: {STATUS_RU.get(alarm['status'])}")
    done = feedback_rules.rollback_set(int((alarm["details"] or {}).get("set_id") or 0), author=author,
                                       user_id=user_id, whole_list=True)
    with connection.get_connection() as conn:
        feedback_store.set_status(int(alarm["id"]), DONE, conn=conn, details={"rolled_back": done, "by": author})
        conn.commit()
    return done
