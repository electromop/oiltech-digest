"""Сторож решений агента: после согласования набора правил смотрит, не сдвинулись ли решения агента резко.

Шаг планировщика раз в сутки (с 08:00 по Москве, после ночного радара), только код, моделей не зовёт. У каждого агента
с действующей версией набора правил доли его решений за 14 дней после новой версии сравниваются с долями за 14 дней до
неё, один раз, когда эти дни прошли: первая ночь на версии это несколько десятков решений, а новости идут волнами, и
доли в ней другие и без новых правил. Согласование посреди этих дней счёт не обнуляет (списки правил выходят раз в
неделю): сравнивается всё, что решено после первой несравненной версии, и тревога называет все версии. Окно до версии
считается в первый день счёта (у баллов в день сравнения: ступени меняет и сдвиг границ).

«Отбор»: доли принятых бизнеса, технологий и «другого» среди всех решений; баллы: доли ступеней; «Карточка»: доли тем и
типов события; «Дедуп»: доля «одно событие» среди решённых пар обоих судей (доля, а не число: прогоны разного размера);
поиск радара: новых находок на тему за прогон. Меньше 20 решений (у поиска прогонов темы) в любом окне: сторож молчит.
Доля изменилась больше чем в 1,5 раза (в том числе была и пропала или появилась), и случайностью это не объяснить
(CHANCE): тревога в «Ждут решения» с версиями и долями до и после. Администратор оставляет правила (keep) или
откатывает к прежним (rollback, с подтверждением). Версия больше не действует: тревога «устарело». Пороги: настройки
контура ОС.
"""

from __future__ import annotations

import logging
from collections import Counter
from datetime import datetime, timedelta, timezone
import math
from typing import Any, Callable, NamedTuple

from oiltech_digest import feedback_rules, feedback_settings
from oiltech_digest.db import agent_watch_store, connection, expert_rules_store, feedback_store
from oiltech_digest.db.feedback_store import DECISION, DONE, PENDING, STALE, WATCH_ALARM
from oiltech_digest.feed_window import MSK
from oiltech_digest.feedback_describe import CATEGORY_RU
from oiltech_digest.feedback_journal_base import STATUS_RU, JournalNotFound, JournalRefused
from oiltech_digest.signal_scoring import BAND_LABELS

logger = logging.getLogger(__name__)

WATCH_HOUR = 8
AUTHOR = "Сторож решений"
_CARD_FIELDS = {"theme": "тема", "event_type": "тип события"}
# Тревога, если при неизменных решениях агента такая разница бывает реже: порог на все доли агента вместе. У «Карточки»
# их больше тридцати, и с порогом на каждую одна редкая тема тревожила бы почти каждую версию.
CHANCE = 0.01
# Окно, которое кончилось раньше, сторож пропускает: версия старше его самого или вернулась откатом. Запас на случай,
# когда планировщик несколько дней стоял.
LATE = timedelta(days=7)


def _now() -> datetime:
    return datetime.now(timezone.utc)


# --- Метрики агентов: решений в окне и доли по ключам ---------------------------------------------


class Share(NamedTuple):
    """Доля решений окна: подпись, значение (процент; у поиска: находок на прогон темы), решений за ним и из скольких
    (решений окна; у поиска: прогонов темы)."""
    label: str
    value: float
    count: int
    of: int


def _shares(total: int, counts: Counter, labels: dict[str, str]) -> tuple[int, dict[str, Share]]:
    """Доли в процентах от всех решений окна по ключам labels."""
    return total, {key: Share(label, round(100 * counts.get(key, 0) / total, 1) if total else 0.0, counts.get(key, 0),
                              total) for key, label in labels.items()}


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
    return runs, {"mean": Share("новых находок на тему за прогон", round(findings / runs, 1) if runs else 0.0,
                                    findings, runs)}


METRICS: dict[str, Callable[..., tuple[int, dict[str, Share]]]] = {
    "otbor": _otbor, "scores": _scores, "card": _card, "dedup": _dedup, "search": _search}


def shifted(before: float, after: float, ratio: float) -> bool:
    """Доля изменилась больше чем в ratio раз (была и пропала или появилась: тоже)."""
    if before == after:
        return False
    if before == 0 or after == 0:
        return True
    return max(after / before, before / after) > ratio


def _log_comb(n: int, k: int) -> float:
    return math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)


def chance(agent: str, was: Share, became: Share) -> float:
    """Как часто такая же или большая разница долей двух окон бывает сама, если агент решает по-прежнему. Точный счёт, а
    не приближение: у редкой темы решений единицы, и приближение объявило бы их сдвигом. Доли: точный тест Фишера; поиск
    (находок на прогон темы): как те же находки разошлись бы между окнами по числу прогонов."""
    hits, before, after = was.count + became.count, was.of, became.of
    if not (hits and before and after):
        return 1.0
    if agent == "search":
        share = math.log(before / (before + after)), math.log(after / (before + after))
        logs = [_log_comb(hits, k) + k * share[0] + (hits - k) * share[1] for k in range(hits + 1)]
        here = logs[was.count]
    else:
        first, last = max(0, hits - after), min(before, hits)
        logs = [_log_comb(before, k) + _log_comb(after, hits - k) - _log_comb(before + after, hits)
                for k in range(first, last + 1)]
        here = logs[was.count - first]
    return min(1.0, sum(math.exp(one) for one in logs if one <= here + 1e-9))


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
            agents[agent] = watch(agent, found, settings, now)
        except Exception as exc:  # noqa: BLE001 - один агент не держит остальных
            logger.exception("agent_watch_failed agent=%s", agent)
            agents[agent] = {"error": str(exc)[:300]}
    result = {"agents": agents, "stale": _settle(current)}
    agent_watch_store.record(local.date(), result)
    return result


def _first_version(agent: str, found: dict[str, Any], days: int, now: datetime) -> dict[str, Any] | None:
    """Версия, от которой идёт счёт дней: первая в цепочке действующего набора, решения после которой ещё не сравнены.
    None: таких нет."""
    done = agent_watch_store.compared_until(agent)
    for one in reversed(expert_rules_store.lineage(int(found["id"]))):
        if (done is None or one["created_at"] >= done) and one["created_at"] + timedelta(days=days) > now - LATE:
            return one
    return None


def watch(agent: str, found: dict[str, Any], settings: dict[str, Any], now: datetime) -> dict[str, Any]:
    """Доли решений агента за первые дни после новой версии набора против стольких же дней до неё; сдвиг: тревога."""
    seen: dict[str, Any] = {"version": int(found["version"])}
    first = _first_version(agent, found, int(settings["watch_days"]), now)
    if first is None:
        return {**seen, "quiet": "новых версий после последнего сравнения нет"}
    since, start = int(first["version"]), first["created_at"]
    looked = agent_watch_store.first_look(agent, since) or {}
    days, minimum = int(looked.get("days") or settings["watch_days"]), int(settings["watch_min_decisions"])
    end = start + timedelta(days=days)
    seen.update(since=since, days=days)
    # Окно до версии закрыто её выпуском и считается один раз, в первый день. Время решений «Отбора», «Дедупа» и поиска
    # лежит в задачах, а задачи старше срока хранения удаляются: посчитанное снова, окно таяло бы с каждым днём.
    # Баллы: их время лежит в самой карточке, а ступени после сдвига границ пересчитаны, и посчитанные до него доли
    # сравнивали бы разные шкалы, поэтому их окно считается в день сравнения.
    if "before_shares" in looked:
        before_total, before = int(looked["before"]), {key: Share(*one) for key, one in looked["before_shares"].items()}
    elif agent != "scores" or now >= end:
        before_total, before = METRICS[agent](since=start - timedelta(days=days), until=start)
        seen.update(before=before_total, before_shares=before)
    if now < end:
        return {**seen, "quiet": f"от версии {since} не прошло {days} дней, сравнение после "
                                 f"{end.astimezone(MSK):%d.%m.%Y}"}
    after_total, after = METRICS[agent](version=since, until=end)
    seen.update(compared=True, until=end.isoformat(), before=before_total, after=after_total)
    for total, side in ((before_total, "до версии"), (after_total, "после версии")):
        if total < minimum:
            return {**seen, "quiet": f"решений за {days} дней {side} {since}: {total}, нужно не меньше {minimum}"}
    unit = "" if agent == "search" else "%"
    shifts = []
    keys = sorted(set(before) | set(after))
    for key in keys:
        # Доля, которой в одном из окон нет (новая тема или пропавшая): там 0.
        label = (after.get(key) or before[key]).label
        was = before.get(key, Share(label, 0.0, 0, before_total))
        became = after.get(key, Share(label, 0.0, 0, after_total))
        if shifted(was.value, became.value, float(settings["watch_ratio"])) \
                and chance(agent, was, became) < CHANCE / len(keys):
            shifts.append({"key": key, "label": label, "before": was.value, "after": became.value,
                           "before_count": was.count, "after_count": became.count, "unit": unit})
    seen["shifts"] = shifts
    # Ждущая тревога по этому агенту стоит на прежнем сравнении: её место занимает нынешнее.
    _retire([one for one in agent_watch_store.pending_alarms() if (one["details"] or {}).get("agent") == agent],
            lambda _alarm: f"сторож сравнил {days} дней до и после версии {since}")
    if shifts:
        seen["alarm_id"] = feedback_store.create_action(
            WATCH_ALARM, PENDING, agents=[agent], author=AUTHOR,
            details={"agent": agent, "set_id": int(found["id"]), "version": int(found["version"]),
                     "since_version": since, "proposal_id": found["action_id"], "shifts": shifts, "days": days,
                     "windows": {"before": before_total, "after": after_total}})
    return seen


def _retire(alarms: list[dict[str, Any]], reason: Callable[[dict[str, Any]], str]) -> int:
    """Ждущие тревоги: «устарело» с причиной."""
    with connection.get_connection() as conn:
        for alarm in alarms:
            feedback_store.set_status(int(alarm["id"]), STALE, conn=conn, details={"stale_reason": reason(alarm)})
        conn.commit()
    return len(alarms)


def _settle(current: dict[str, dict[str, Any]]) -> int:
    """Тревоги версий, которые больше не действуют (откат, новое согласование): «устарело»."""
    live = {int(found["id"]) for found in current.values()}
    return _retire([alarm for alarm in agent_watch_store.pending_alarms()
                    if int((alarm["details"] or {}).get("set_id") or 0) not in live],
                   lambda alarm: f"версия {(alarm['details'] or {}).get('version')} набора больше не действует")


# --- Решение по тревоге --------------------------------------------------------------------------


def keep(alarm_id: int, *, author: str | None, user_id: int | None) -> dict[str, Any]:
    """«Оставить правила»: сдвиг ожидаемый, тревога закрывается, набор прежний. Эту версию сторож больше не
    сравнивает."""
    with connection.get_connection() as conn:
        alarm = feedback_store.get_action(alarm_id, for_update=True, conn=conn)
        _pending(alarm, alarm_id)
        feedback_store.set_status(int(alarm["id"]), DONE, conn=conn, details={"kept": True, "by": author})
        feedback_store.create_action(DECISION, DONE, parent_id=int(alarm["id"]), agents=alarm["agents"], author=author,
                                     user_id=user_id, details={"kept": True}, conn=conn)
        conn.commit()
    return {"status": DONE}


def _pending(alarm: dict[str, Any] | None, alarm_id: int) -> None:
    if alarm is None or alarm["kind"] != WATCH_ALARM:
        raise JournalNotFound(f"тревоги сторожа №{int(alarm_id)} нет")
    if alarm["status"] != PENDING:
        raise JournalRefused(f"тревога уже не ждёт решения: {STATUS_RU.get(alarm['status'])}")


def rollback(alarm_id: int, *, author: str | None, user_id: int | None) -> dict[str, Any]:
    """«Откатить» из тревоги: сдвиг дал набор целиком, поэтому снимаются все версии, которые сторож сравнивал вместе, и
    всё согласованное подряд из того же недельного списка; действующей снова становится версия до них."""
    with connection.get_connection() as conn:
        # Предупреждение под замком, пока набор откатывается: другой администратор не закроет его «Оставить правила».
        alarm = feedback_store.get_action(alarm_id, for_update=True, conn=conn)
        _pending(alarm, alarm_id)
        details = alarm["details"] or {}
        done = feedback_rules.rollback_set(int(details.get("set_id") or 0), author=author, user_id=user_id,
                                           whole_list=True, since=details.get("since_version"))
        feedback_store.set_status(int(alarm["id"]), DONE, conn=conn, details={"rolled_back": done, "by": author})
        feedback_store.create_action(DECISION, DONE, parent_id=int(alarm["id"]), agents=alarm["agents"], author=author,
                                     user_id=user_id, details={"rolled_back": True}, conn=conn)
        conn.commit()
    return done
