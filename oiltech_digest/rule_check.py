"""Автопроверка правил эксперта: набор правил агента меряется на эталоне ОС и на выборке потока.

Вид задачи на внешнем воркере (rule_check, полоса пересчётов). Проверка списка (list): один раз при сборке недельного
списка, по набору агента целиком: действующий набор против набора со всеми предложениями агента (добавить ставит
правило, уточнить и свести заменяют прежние, снять убирает); после неё модели не зовутся, остаются решения
администратора. Ежемесячная проверка набора (set, первый срез месяца): весь действующий набор против голой инструкции.

Постановка (ядро): потолок расходов контура в месяц (при превышении проверка ждёт следующего месяца, администратор видит
предупреждение; со следующего месяца шаг планировщика ставит её снова, пока предложения ждут решения), строки эталона
ОС шагов предложений без карточек, на чьих отметках предложения стоят, и у проверки списка выборка потока: случайные
решения агента за неделю (rule_check_agents). Пакет при выдаче: два набора правил («с» и «без») и вход строк. Ответ
«без» у строки эталона берётся из принятых решений, если версия инструкции, справочников и набора та же, что у
прогона, иначе воркер считает оба прогона; у выборки потока ответ «без» это записанное решение, прогон только «с».

Счёт (ядро, rule_check_count): сдвиги к эталону и от него, итог по тесту Макнемара (rule_check_verdict); у «Сути и
перевода» числа нет: «было / стало»; у поиска: повторный поиск по теме с подсказками и без против ТОП-списка темы.
Выборка потока: сколько решений поменяется и куда. Расход: своей стадией в учёте расхода ИИ.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Callable

from oiltech_digest import config, expert_rules, feedback_settings, rule_check_agents, rule_check_count
from oiltech_digest.db import connection, expert_rules_store, feedback_store, repository, rule_check_store
from oiltech_digest.db.feedback_store import DONE, LIST_CHECK, PENDING, RULE_PROPOSAL, SET_CHECK
from oiltech_digest.db.rule_check_store import FAILED, LIST, POSTPONED, QUEUED, SET
from oiltech_digest.processing.external_ai import InvalidJobPayload, LeaseLost
from oiltech_digest.processing.pipeline import make_client

logger = logging.getLogger(__name__)

KIND = "rule_check"
STAGE = KIND
AUTHOR = "Автопроверка"


def _now() -> datetime:
    return datetime.now(timezone.utc)


# --- Постановка (ядро) ---------------------------------------------------------------------------


def check_list(agent: str, proposal_ids: list[int], *, slice_id: int | None,
               now: datetime | None = None) -> dict[str, Any]:
    """Проверка набора агента при сборке недельного списка: действующий набор против набора со всеми предложениями
    агента. Строка журнала «Проверка набора» называет предложения: по ней решения по ним знают свой итог."""
    proposals = _proposals(proposal_ids, agent)
    current = expert_rules_store.current_set(agent)
    action_id = feedback_store.create_action(
        LIST_CHECK, PENDING, slice_id=slice_id, agents=[agent], author=AUTHOR,
        details={"agent": agent, "proposals": [int(one["id"]) for one in proposals],
                 "version": int(current["version"]) if current else 0})
    return _enqueue(LIST, agent, action_id, _list_spec(proposals), now=now)


def check_lists(agents: dict[int, str], *, slice_id: int | None) -> None:
    """Сборка недельного списка (предложение → его агент): набор каждого агента списка, действующий и все его
    предложения, проверяется один раз; дальше только решения администратора. Сбой постановки у одного агента не
    держит проверку остальных."""
    by_agent: dict[str, list[int]] = {}
    for action_id, agent in agents.items():
        by_agent.setdefault(agent, []).append(int(action_id))
    for agent, ids in by_agent.items():
        try:
            check_list(agent, ids, slice_id=slice_id)
        except Exception:  # noqa: BLE001 - один агент не держит проверку остальных
            logger.exception("rule_check_enqueue_failed agent=%s slice=%s", agent, slice_id)


def requeue_list(action_id: int, *, now: datetime | None = None) -> dict[str, Any] | None:
    """Проверка списка, отложенная потолком расходов, заново: по предложениям, которые ещё ждут решения; все решены:
    проверять нечего."""
    action = feedback_store.get_action(action_id)
    details = (action or {}).get("details") or {}
    agent = details.get("agent")
    proposals = [one for one in _proposals(details.get("proposals") or [], agent) if one["status"] == PENDING]
    if not proposals:
        return None
    return _enqueue(LIST, agent, int(action_id), _list_spec(proposals), now=now)


def _proposals(proposal_ids: list[int], agent: Any) -> list[dict[str, Any]]:
    return [found for one in proposal_ids if (found := feedback_store.get_action(int(one))) is not None
            and found["kind"] == RULE_PROPOSAL and ((found["details"] or {}).get("rule") or {}).get("agent") == agent]


def _list_spec(proposals: list[dict[str, Any]]) -> dict[str, Any]:
    """Что меряет проверка списка: правила предложений (вид и какие правила заменяют) и их основание."""
    marks = [int(mark) for one in proposals
             for mark in [*(one["event_ids"] or []), *((one["details"] or {}).get("against") or [])]]
    cards = [int(card) for one in proposals for card in (one["details"] or {}).get("signals") or []]
    return {"proposals": [{"id": int(one["id"]), "rule": (one["details"] or {}).get("rule") or {},
                           "rule_kind": (one["details"] or {}).get("rule_kind") or "new",
                           "replaces": (one["details"] or {}).get("replaces") or []} for one in proposals],
            "basis": _basis(marks, cards)}


def _basis(event_ids: list[int], signal_ids: list[int]) -> dict[str, list[int]]:
    """Основание: отметки и карточки этих отметок. Строки эталона этих карточек в проверку не входят: иначе набор
    проверялся бы на своих же ответах и получал «к эталону» даром."""
    marks = feedback_store.marks_by_id(event_ids)
    cards = {int(one) for one in signal_ids} | {int(mark["signal_id"]) for mark in marks.values()}
    return {"event_ids": sorted({int(one) for one in event_ids}), "signal_ids": sorted(cards)}


def check_set(agent: str, *, month: str, now: datetime | None = None) -> dict[str, Any] | None:
    """Ежемесячная проверка всего действующего набора правил агента против голой инструкции; итог строкой журнала.
    Правил у агента нет: проверять нечего."""
    current = expert_rules_store.current_set(agent)
    if current is None or not current["rules"]:
        return None
    action_id = feedback_store.create_action(
        SET_CHECK, PENDING, agents=[agent], author=AUTHOR,
        details={"agent": agent, "version": int(current["version"]), "month": month})
    # Отметки, из которых выведены правила набора (и правила, которые они уточнили или свели), в его проверку не
    # входят.
    basis = _basis([event_id for _agent, event_id in expert_rules_store.acting_basis(agent=agent)], [])
    return _enqueue(SET, agent, action_id, {"version": int(current["version"]), "basis": basis}, now=now)


def _enqueue(mode: str, agent: Any, action_id: int, spec: dict[str, Any], *, now: datetime | None) -> dict[str, Any]:
    from oiltech_digest import feedback_slice

    settings = feedback_settings.current()
    if agent not in expert_rules.AGENTS:
        check_id = rule_check_store.create(action_id=action_id, mode=mode, agent=str(agent), status=FAILED,
                                           note=f"агент «{agent}» не из списка")
        return {"check_id": check_id, "status": FAILED}
    spent, ceiling = feedback_slice.month_spend(now or _now()), float(settings["monthly_ceiling_usd"])
    if spent >= ceiling:
        note = (f"потолок расходов контура: ${spent:.2f} из ${ceiling:.2f} в этом месяце; автопроверка ждёт "
                "следующего месяца")
        check_id = rule_check_store.create(action_id=action_id, mode=mode, agent=agent, status=POSTPONED, note=note)
        return {"check_id": check_id, "status": POSTPONED, "note": note}
    rules = [proposal.get("rule") or {} for proposal in spec.get("proposals") or []] if mode == LIST else []
    if agent == "search":
        # Повторный поиск: все темы правил списка (набор агента целиком); у месячной проверки набора: темы его правил,
        # не больше настройки (поиск платный).
        topics = ([rule.get("topic") for rule in rules] if mode != SET
                  else _rule_topics(int(settings["search_check_topics"])))
        spec = {**spec, "topics": list(dict.fromkeys(topic for topic in topics if topic)),
                "days": int(settings["search_check_days"])}
    steps = (list(dict.fromkeys(rule["step"] for rule in rules if rule.get("step"))) if mode != SET
             else list(expert_rules.AGENTS[agent].steps))
    categories = {rule.get("category") for rule in rules}
    category = next(iter(categories)) if len(categories) == 1 else None
    basis = spec.get("basis") or {}
    adapter = rule_check_agents.adapter(agent)
    rows = adapter.rows(steps, category, spec, settings)
    if mode == LIST:
        # Выборка потока: решения агента за неделю действующей версией набора, ответ «без» записан в сигнале.
        current = expert_rules_store.current_set(agent)
        rows += adapter.flow(steps, category, settings, seed=action_id,
                             version=int(current["version"]) if current else 0)
    # Карточки основания не меряются ни на эталоне, ни в выборке потока.
    rows = [row for row in rows if not _in_basis(row, basis)]
    # У «Сути и перевода» числа нет («было / стало»).
    details = {"spec": spec, "rows": rows, "no_count": agent == "summary"}
    check_id = rule_check_store.create(action_id=action_id, mode=mode, agent=agent, status=QUEUED, details=details)
    if not rows:
        # Сверять не с чем (у поиска: ТОП-список темы пуст): итог сразу, без оплаченных вызовов.
        rule_check_store.finish(check_id, status=DONE,
                                note="ТОП-список темы пуст" if agent == "search" else "строк эталона ОС нет")
        if mode in (SET, LIST):
            _close_check_row(action_id)
        return {"check_id": check_id, "status": DONE, "rows": 0}
    from oiltech_digest import network_policy

    route = network_policy.route_ai_bulk()
    try:
        job = repository.create_background_job(KIND, {"check_id": check_id}, queue_name=route.queue_name,
                                               execution_region=route.execution_region, capability=route.capability)
    except Exception as exc:
        rule_check_store.finish(check_id, status=FAILED, note=f"задача автопроверки не поставлена: {exc}"[:500])
        raise
    rule_check_store.attach_job(check_id, int(job["id"]))
    return {"check_id": check_id, "status": QUEUED, "rows": len(rows), "job_id": int(job["id"])}


def _in_basis(row: dict[str, Any], basis: dict[str, Any]) -> bool:
    """Строка эталона стоит на основании предложений: её отметка или карточка (у «Дедупа»: любая карточка пары)."""
    if row.get("event_id") is not None and int(row["event_id"]) in set(basis.get("event_ids") or []):
        return True
    cards = set(basis.get("signal_ids") or [])
    return any(int(one) in cards for one in row.get("pair") or [row["signal_id"]])


def _rule_topics(limit: int) -> list[str]:
    """Темы действующих правил поиска, начиная с последнего согласованного: проверке набора не больше limit тем."""
    found = expert_rules_store.current_set("search")
    topics = [rule["topic"] for rule in reversed((found or {}).get("rules") or []) if rule.get("topic")]
    return list(dict.fromkeys(topics))[:max(1, int(limit))]


# --- Пакет (ядро, при выдаче) --------------------------------------------------------------------


def blocks(mode: str, agent: str, spec: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Два набора правил агента: «с» и «без». Проверка списка: действующий набор без правил, которые предложения
    уточняют, сводят или снимают, и с правилами предложений (версия: следующая) против действующего. Проверка набора:
    действующий против голой инструкции (версия 0)."""
    current = expert_rules_store.payload_block(agent)
    if mode == SET:
        return {"with": current, "without": expert_rules.block(agent, 0, [], priority=current["priority"])}
    proposals = spec.get("proposals") or []
    dropped = {int(one) for proposal in proposals for one in proposal.get("replaces") or []}
    rules = [one for one in current["rules"] if int(one.get("id") or 0) not in dropped]
    added = [{"id": 0, **{key: (proposal.get("rule") or {}).get(key) for key in ("step", "category", "topic", "text")}}
             for proposal in proposals if proposal.get("rule_kind") != "remove"]
    return {"with": expert_rules.block(agent, current["version"] + 1, [*rules, *added], priority=current["priority"]),
            "without": current}


def _identity(mode: str, side: str, sets: dict[str, dict[str, Any]]) -> int | None:
    """Какой версии набора соответствует прогон: принятый ответ этой версии годится вместо прогона. Набор «с
    предложениями» ни одной принятой версии не соответствует."""
    if mode == LIST and side == "with":
        return None
    return expert_rules.version(sets[side])


def build_payload(job_payload: dict[str, Any]) -> dict[str, Any]:
    """Самодостаточный пакет для воркера без базы: два набора правил, общее агента и вход строк; у строки: какие
    прогоны нужны (принятого ответа нужной версии нет)."""
    check = rule_check_store.get(int(job_payload.get("check_id") or 0))
    if check is None or check["status"] != QUEUED:
        raise InvalidJobPayload("автопроверки нет или она уже не ждёт прогона")
    details = check["details"] or {}
    mode, agent, spec = check["mode"], check["agent"], details.get("spec") or {}
    if mode not in (LIST, SET):
        # Проверка одного предложения снята: её набор «с» был бы без правила предложения, и счёт вышел бы неверным.
        raise InvalidJobPayload(f"проверка в режиме «{mode}» больше не идёт: проверяются недельный список и набор")
    sets = blocks(mode, agent, spec)
    adapter = rule_check_agents.adapter(agent)
    try:
        common = adapter.shared(spec)
    except Exception as exc:
        raise InvalidJobPayload(str(exc)) from exc
    rows = details.get("rows") or []
    if agent == "search":
        return {"kind": KIND, "check_id": int(check["id"]), "mode": mode, "agent": agent, "blocks": sets,
                "shared": {**common, "topics": sorted({row["topic"] for row in rows})}, "rows": []}
    found = adapter.inputs(rows)
    items = []
    for row in rows:
        if row["key"] not in found:
            continue
        need = ["with"] if row.get("flow") else [
            side for side in ("with", "without")
            if row.get("accepted") is None or row.get("accepted_version") != _identity(mode, side, sets)]
        if need:
            items.append({"key": row["key"], "need": need, "input": found[row["key"]]})
    return {"kind": KIND, "check_id": int(check["id"]), "mode": mode, "agent": agent, "blocks": sets,
            "shared": common, "rows": items}


# --- Прогоны (воркер, без базы) ------------------------------------------------------------------


def process_payload(payload: dict[str, Any], heartbeat: Callable[..., None] | None = None) -> dict[str, Any]:
    """Сторона воркера: прогоны агента по строкам с нужными наборами правил; ответы: как есть."""
    agent, sets, common = str(payload.get("agent") or ""), payload.get("blocks") or {}, payload.get("shared") or {}
    adapter = rule_check_agents.adapter(agent)
    answers: list[dict[str, Any]] = []
    result: dict[str, Any] = {"rule_check": True, "kind": KIND, "check_id": payload.get("check_id"), "answers": answers,
                              "versions": {side: expert_rules.version(block) for side, block in sets.items()}}
    if agent == "search":
        beat = (lambda: heartbeat(result)) if heartbeat else None
        result["search"] = {topic: {side: _safe(lambda side=side, topic=topic: adapter.search(
            common, topic, sets.get(side), beat)) for side in ("with", "without")}
            for topic in common.get("topics") or []}
        return result
    client = make_client()
    for row in payload.get("rows") or []:
        if heartbeat:
            heartbeat(result)
        answer: dict[str, Any] = {"key": row.get("key")}
        for side in row.get("need") or []:
            answer[side] = _safe(lambda side=side: adapter.run(client, common, row.get("input") or {}, sets.get(side)))
        answers.append(answer)
    return result


def _safe(call: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    try:
        return call()
    except LeaseLost:
        # Аренду отозвали или воркер останавливается (признак продвижения внутри поиска): дальше платить нельзя.
        raise
    except Exception as exc:  # noqa: BLE001 - одна строка не роняет проверку
        return {"error": str(exc)[:300]}


# --- Счёт (ядро) ---------------------------------------------------------------------------------


def apply_result(result: dict[str, Any], *, job_id: int | None, job_payload: dict[str, Any]) -> dict[str, Any]:
    """Сторона ядра: ответы прогонов против эталона (к эталону, от эталона, без изменений) и выборки потока (что
    поменяется и куда); расход своей стадией. Итог чужой проверки не пишется."""
    check = rule_check_store.get(int(job_payload.get("check_id") or 0))
    if check is None or str(result.get("check_id")) != str(check["id"]):
        return {"error": "итог не этой проверки"}
    details = check["details"] or {}
    rows = details.get("rows") or []
    answers = result.get("answers") or []
    versions = result.get("versions") if isinstance(result.get("versions"), dict) else {}
    _record_usage(job_id, check, result)
    reference = [row for row in rows if not row.get("flow")]
    if check["agent"] == "search":
        summary = rule_check_count.search(reference, result.get("search") if isinstance(result.get("search"), dict)
                                          else {})
    else:
        identity = {"with": None if check["mode"] == LIST else _int(versions.get("with")),
                    "without": _int(versions.get("without"))}
        summary = rule_check_count.reference(check, reference, answers, identity)
    flow_rows = [row for row in rows if row.get("flow")]
    if flow_rows:
        summary["flow"] = rule_check_count.flow(check["agent"], flow_rows, answers,
                                                no_count=bool(details.get("no_count")))
    counts = ("rows", "toward", "away", "unchanged")
    broken = rule_check_count.failure(summary)
    rule_check_store.finish(int(check["id"]), status=FAILED if broken else DONE, row_count=summary["rows"],
                            toward=summary["toward"], away=summary["away"], unchanged=summary["unchanged"],
                            note="; ".join(one for one in (broken, summary.get("note")) if one) or None,
                            details={key: value for key, value in summary.items() if key not in (*counts, "note")})
    if check["mode"] in (SET, LIST) and check["action_id"]:
        _close_check_row(int(check["action_id"]))
    return {"check_id": int(check["id"]), "status": FAILED if broken else DONE,
            **{key: summary[key] for key in counts}}


def _close_check_row(action_id: int) -> None:
    """Строка журнала проверки набора (недельного списка или месячной): «сделано», итог в её прогоне."""
    with connection.get_connection() as conn:
        feedback_store.set_status(int(action_id), DONE, conn=conn)
        conn.commit()


def _record_usage(job_id: int | None, check: dict[str, Any], result: dict[str, Any]) -> None:
    """Расход прогонов: по сигналу строки (вызовы с правилом и без вместе); у поиска: строка на задачу с платой за
    вызовы поиска."""
    rows_by_key = {row["key"]: row for row in (check["details"] or {}).get("rows") or []}
    totals: dict[int | None, dict[str, Any]] = {}

    def add(signal_id: int | None, part: dict[str, Any], web_calls: int = 0) -> None:
        if not isinstance(part, dict):
            return
        try:
            tokens_in, tokens_out = max(0, int(part.get("input_tokens") or 0)), max(0, int(part.get("output_tokens") or 0))
        except (TypeError, ValueError):
            return
        if not tokens_in + tokens_out:
            return
        model = str(part.get("model") or "")[:100] or None
        price_in, price_out = config.price_for_model(model)
        row = totals.setdefault(signal_id, {"signal_id": signal_id, "model": model, "input_tokens": 0,
                                            "output_tokens": 0, "cost_usd": 0.0})
        row["input_tokens"] += tokens_in
        row["output_tokens"] += tokens_out
        row["cost_usd"] = round(row["cost_usd"] + (tokens_in * price_in + tokens_out * price_out) / 1_000_000
                                + web_calls * config.SIGNAL_WEB_SEARCH_USD_PER_CALL, 6)

    for answer in result.get("answers") or []:
        row = rows_by_key.get(str((answer or {}).get("key")))
        if row is None:
            continue
        for side in ("with", "without"):
            add(int(row["signal_id"]), answer.get(side) or {})
    for runs in (result.get("search") or {}).values():
        for one in (runs or {}).values() if isinstance(runs, dict) else []:
            add(None, one or {}, web_calls=_int((one or {}).get("web_search_calls")) or 0)
    rule_check_store.record_usage(job_id, list(totals.values()), stage=STAGE,
                                  recipe={"check_id": int(check["id"]), "mode": check["mode"], "agent": check["agent"]})


def _int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


# --- Шаг планировщика (ядро) ---------------------------------------------------------------------


def scheduler_step(now: datetime, *, monthly: bool) -> dict[str, Any]:
    """Каждый цикл: проверки, чья задача пропала, не выполнены; проверки списков, отложенные потолком в прошлом
    месяце, ставятся снова (пока их предложения ждут решения); monthly (первый срез месяца): проверка всего набора
    правил каждого агента против голой инструкции. Предложения вне недельного списка шаг не проверяет."""
    rule_check_store.settle_failed()
    month = now.astimezone(_msk()).strftime("%Y-%m")
    done: dict[str, Any] = {"lists": [], "sets": []}
    if _under_ceiling(now):
        for action_id in rule_check_store.lists_postponed():
            try:
                started = requeue_list(action_id, now=now)
            except Exception:  # noqa: BLE001 - одна проверка не держит остальные
                logger.exception("rule_check_requeue_failed action=%s", action_id)
                continue
            if started is not None:
                done["lists"].append(started)
    settings = feedback_settings.current()
    if monthly and settings["set_check_monthly"] and not feedback_store.task_in_month(SET_CHECK, month):
        for agent in expert_rules.AGENTS:
            try:
                started = check_set(agent, month=month, now=now)
            except Exception:  # noqa: BLE001
                logger.exception("rule_set_check_failed agent=%s", agent)
                continue
            if started is not None:
                done["sets"].append({"agent": agent, **started})
    return done


def _under_ceiling(now: datetime) -> bool:
    """Расход контура в месяце ниже потолка: отложенные потолком проверки ставятся снова (новый месяц или поднятый
    потолок)."""
    from oiltech_digest import feedback_slice

    return feedback_slice.month_spend(now) < float(feedback_settings.current()["monthly_ceiling_usd"])


def _msk():
    from oiltech_digest.feed_window import MSK

    return MSK

