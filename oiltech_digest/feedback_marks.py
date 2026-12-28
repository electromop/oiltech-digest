"""ОС v2: что отметка администратора делает с карточкой, сразу.

Поле формы задаёт действие, и оно ложится на эту карточку сразу, с отменой из журнала ОС:
- «Не релевантно» и «Низкая ценность / шум»: уборка в «Убрано людьми» (вид причины и обоснование в записи уборки);
  выбранную «в дайджест» уборка не трогает, отказ с причиной;
- «Не тот блок»: категория и пересчёт баллов (signal_scores.wrong_block, как раньше);
- «Дубль» с номером: склейка с раньше поступившей из двух карточек; если одна выбрана «в дайджест», главная она; обе
  выбраны: отказ; для «Дедупа» пара «одно событие»;
- «Атрибуты сигнала»: значение кодом с отметкой «человек» (feedback_attributes); смена стадии или даты события ставит
  пересчёт баллов.
Что требует модели, ставится задачей сразу по отметке в полосу пересчётов NL: подгонка заголовка и сути «Сутью и
переводом» (text_fit), пересчёт баллов по «Оценка завышена» (feedback_rescore), перенос атрибутов из «Рекомендаций
AI-агенту» агентом ОС (feedback_agent). Одна задача на карточку, пока прежняя не выполнена: задача берёт все ждущие
части карточки при выдаче, её итог их закрывает, а пришедшее после выдачи ставит следующая (queue после итога и шаг
планировщика). Ядро моделей не вызывает. Карточку выпуска закрытого месяца не меняет ни один путь: отказ с причиной.
Предохранитель: задач по отметкам за сутки не больше настройки контура (500); сверх неё части ждут, администратор видит
предупреждение.
"""

from __future__ import annotations

import logging
from typing import Any

from psycopg.rows import dict_row

from oiltech_digest import contract, feedback_attributes, feedback_changes, feedback_settings
from oiltech_digest.db import connection, feedback_markup_store, feedback_marks_store, feedback_store, repository
from oiltech_digest.db.feedback_marks_store import AGENT, FIT, PART_LABELS, PARTS, SCORES
from oiltech_digest.db.feedback_store import DONE, IMMEDIATE
from oiltech_digest.signal_feedback import (DUPLICATE, NOISE, NOT_RECATEGORIZED, NOT_RELEVANT, OVERRATED,
                                            WRONG_BLOCK)

logger = logging.getLogger(__name__)

REMOVAL_CAUSES = {NOT_RELEVANT: "not_relevant", NOISE: "noise"}
# Части, которые идут агентам: чей шаг (фильтр журнала по агенту).
PART_AGENTS = {FIT: "summary", SCORES: "scores", AGENT: "card"}
# Попыток модели на часть: вторая на случай сбоя, дальше «модель не ответила».
MAX_ATTEMPTS = 2
# Часть, которая не понадобилась: в журнале остаётся, а в «Уже применено» отказом не считается.
NOT_NEEDED = "не нужно: карточку убрала или склеила эта же отметка"


def apply(event_id: int, signal_id: int, mark: dict[str, Any], *, author: str | None,
          user_id: int | None, parent_id: int | None = None, origin: dict[str, Any] | None = None) -> dict[str, Any]:
    """Отметка администратора: действия кодом сразу и задачи моделям; строка «сразу» журнала ОС с тем, что применено,
    что нет и почему, что ждёт модели. Итог для ответа формы: прежние ключи явных действий (recategorized, merged,
    removed и их отказы), attributes (сколько атрибутов легло), pending (что ждёт модели), refused. Принятая
    администратором правка участника идёт этим же путём: parent_id: правка, origin: чья она (в строке «сразу»)."""
    outcome: dict[str, Any] = {}
    changes: list[dict[str, Any]] = []
    refused: list[dict[str, Any]] = []
    pending: list[dict[str, Any]] = []
    closed = feedback_changes.closed_issue_problem(signal_id)
    verdict, reason = mark.get("verdict"), str(mark.get("reason") or "").strip()
    away = False  # карточку этой же отметкой убрали или склеили в другую: модели ей больше не нужны
    if verdict in REMOVAL_CAUSES:
        from oiltech_digest.db import removed_by_people

        refusal = closed or removed_by_people.remove(signal_id, author=author, reason=reason,
                                                     cause=REMOVAL_CAUSES[verdict])
        _record(outcome, changes, refused, "removed", feedback_changes.removal_change(REMOVAL_CAUSES[verdict]),
                refusal, done_key="removed", refused_key="remove_refused")
        away = refusal is None
    elif verdict == WRONG_BLOCK:
        from oiltech_digest import signal_scores

        before = feedback_changes.category_snapshot(signal_id)
        category = None if closed else signal_scores.wrong_block(signal_id, author)
        if category:
            outcome["recategorized"] = category
            changes.append(feedback_changes.category_change(before, category))
        else:
            outcome["recategorize_refused"] = closed or NOT_RECATEGORIZED
            refused.append(refused_entry("signal_category", outcome["recategorize_refused"]))
    elif verdict == DUPLICATE and mark.get("duplicate_of") is not None:
        change, refusal = merge(signal_id, int(mark["duplicate_of"]), author=author, reason=reason or mark.get("comment"))
        _record(outcome, changes, refused, "duplicate_of", change, refusal, done_key="merged", refused_key="merge_refused")
        if change is not None:
            outcome.update({"merged_into": change["root"], "merged_signal": change["merged"]})
            away = change["merged"] == int(signal_id)
    for field, raw in (mark.get("attributes") or {}).items():
        change, refusal = _attribute(signal_id, field, raw, closed, author=author, event_id=event_id)
        if change is not None:
            changes.append(change)
            outcome["attributes"] = outcome.get("attributes", 0) + 1
        elif refusal:
            refused.append(refused_entry(field, refusal))
    for part, wanted, extra in _parts(mark, verdict):
        if not wanted:
            continue
        problem = closed or (NOT_NEEDED if away else None)
        if part == SCORES and problem is None:
            extra, problem = _scores_before(signal_id)
        if problem:
            refused.append(refused_entry(part, problem))
        else:
            pending.append({"part": part, "attempts": 0, **extra})
    if refused:
        outcome["refused"] = refused
    if pending:
        outcome["pending"] = [one["part"] for one in pending]
    if not (changes or refused or pending):
        return outcome
    agents = {_agent_of(one.get("field")) for one in [*changes, *refused]} | {PART_AGENTS[one["part"]] for one in pending}
    details = {"changes": changes, "refused": refused, **({"pending": pending} if pending else {}),
               **({"origin": origin} if origin else {})}
    outcome["action_id"] = feedback_store.create_action(
        IMMEDIATE, DONE, signal_id=signal_id, parent_id=parent_id, event_ids=[event_id],
        agents=[one for one in agents if one], details=details, author=author, user_id=user_id)
    if pending:
        try:
            queue(signal_id)
        except Exception:  # noqa: BLE001 - части ждут, их поставит шаг планировщика
            logger.exception("feedback_marks_queue_failed signal=%s", signal_id)
    return outcome


def _parts(mark: dict[str, Any], verdict: str | None) -> list[tuple[str, bool, dict[str, Any]]]:
    texts = [field for field, key in (("title", "corrected_title"), ("summary", "corrected_thesis")) if mark.get(key)]
    return [(FIT, bool(texts), {"fields": texts}), (SCORES, verdict == OVERRATED, {}),
            (AGENT, bool(str(mark.get("comment") or "").strip()), {})]


def _record(outcome: dict[str, Any], changes: list, refused: list, field: str, change: dict[str, Any] | None,
            refusal: str | None, *, done_key: str, refused_key: str) -> None:
    if refusal is None and change is not None:
        outcome[done_key] = True
        changes.append(change)
        return
    outcome[done_key] = False
    outcome[refused_key] = refusal or "не записалось"
    refused.append(refused_entry(field, outcome[refused_key]))


def refused_entry(field: str, reason: str) -> dict[str, Any]:
    """Запись «не применено»: поле или часть отметки, подпись словами, причина."""
    spec = feedback_changes.FIELDS.get(field)
    label = spec.label if spec else PART_LABELS.get(field, field)
    return {"field": field, "label": label, "reason": str(reason)[:500]}


def _agent_of(field: Any) -> str | None:
    if field in PART_AGENTS:
        return PART_AGENTS[field]
    if field == "correction":
        return "summary"
    spec = feedback_changes.FIELDS.get(str(field))
    return spec.agent if spec else None


def _attribute(signal_id: int, field: str, raw: str, closed: str | None, *, author: str | None,
               event_id: int) -> tuple[dict[str, Any] | None, str | None]:
    """Атрибут из поля формы: значение по справочнику и на карточку; (изменение, None), (None, причина) или (None,
    None): уже такое."""
    if closed:
        return None, closed
    card = feedback_store.review_cards([signal_id]).get(int(signal_id))
    if card is None:
        return None, f"карточки №{int(signal_id)} нет"
    value, problem = feedback_attributes.parse(field, raw, card, feedback_attributes.context())
    if problem == feedback_attributes.SAME:
        return None, None
    if problem:
        return None, problem
    try:
        return feedback_attributes.apply(signal_id, field, value, author=author, source="form", event_id=event_id), None
    except feedback_changes.ChangeRefused as exc:
        return None, str(exc)


def _scores_before(signal_id: int) -> tuple[dict[str, Any], str | None]:
    """«Оценка завышена»: прежние балл и ступень (новая не выше их), или почему пересчитывать нечего."""
    from oiltech_digest.db import signal_scores_store

    if not signal_scores_store.scorable_ids([signal_id]):
        return {}, "у карточки нет баллов второго вызова: «другое», не принята «Отбором» или ещё без карточки"
    with connection.get_connection() as conn:
        row = conn.cursor(row_factory=dict_row).execute(
            "SELECT score, score_band, scores_recipe FROM signals WHERE id = %s", (int(signal_id),)).fetchone()
    if row is None or row["scores_recipe"] is None or row["score_band"] is None:
        return {}, "баллов ещё нет: их поставит «Карточка», пересчитывать нечего"
    return {"score_before": float(row["score"]), "band_before": row["score_band"]}, None


# --- Склейка «Дубль» -----------------------------------------------------------------------------


def merge(signal_id: int, named: int, *, author: str | None, reason: Any) -> tuple[dict[str, Any] | None, str | None]:
    """«Дубль» с номером: склеить две карточки, главной та, что поступила раньше (у группы её корень); если одна
    выбрана «в дайджест», главная она; обе выбраны: отказ. Карточку выпуска закрытого месяца склейка не трогает.
    (изменение для журнала, None) или (None, почему нет)."""
    from oiltech_digest.db.repository import signal_digest_sql

    root = repository.resolve_signal_merge_root(named)
    if root is None:
        return None, f"главной карточки №{int(named)} нет"
    if root == int(signal_id):
        return None, f"№{int(named)} уже склеена с этой карточкой: главная в группе она сама"
    with connection.get_connection() as conn:
        rows = {int(row["id"]): row for row in conn.cursor(row_factory=dict_row).execute(
            f"SELECT s.id, s.merged_into_signal_id, COALESCE(s.first_seen_at, s.created_at) AS arrived,"
            f" {signal_digest_sql('s')} AS chosen FROM signals s WHERE s.id = ANY(%s)",
            ([int(signal_id), root],)).fetchall()}
    this, other = rows.get(int(signal_id)), rows.get(root)
    if this is None or other is None:
        return None, f"карточки №{int(signal_id) if this is None else root} нет"
    if this["merged_into_signal_id"] is not None:
        return None, f"карточка уже склеена с №{int(this['merged_into_signal_id'])}"
    if this["chosen"] and other["chosen"]:
        return None, ("обе карточки выбраны «в дайджест»: склейка убрала бы одну из витрины, а в выпуске остались бы "
                      "обе; снимите одну из дайджеста")
    for one in (int(signal_id), root):
        problem = feedback_changes.closed_issue_problem(one)
        if problem:
            return None, problem
    if this["chosen"] != other["chosen"]:
        main = int(signal_id) if this["chosen"] else root
    else:
        main = min((this, other), key=lambda row: (row["arrived"], int(row["id"])))["id"]
    duplicate = root if int(main) == int(signal_id) else int(signal_id)
    children = feedback_changes.merge_children(duplicate)
    text = f"обратная связь: дубль #{int(named)}" + (f": {' '.join(str(reason).split())[:300]}" if reason else "")
    if not repository.mark_signal_merged(duplicate, int(main), reason=text, respect_review=False):
        return None, "карточка изменилась, пока сохранялась отметка: обновите витрину"
    with connection.get_connection() as conn:
        feedback_store.write_pair(duplicate, int(main), same_event=True, source="mark", action_id=None, author=author,
                                  conn=conn)
        conn.commit()
    return {"field": "duplicate_of", "merged": duplicate, "root": int(main), "children": children}, None


# --- Задачи моделей ------------------------------------------------------------------------------


def queue(signal_id: int) -> dict[str, Any]:
    """Поставить задачи моделей за ждущими частями отметок карточки: по задаче на вид, если такой ещё нет; часть,
    у которой кончились попытки, закрывается отказом; сверх предохранителя за сутки части ждут. Итог: что поставлено,
    что ждёт предохранителя."""
    from oiltech_digest import feedback_agent, feedback_rescore, text_fit

    enqueuers = {FIT: text_fit.enqueue, SCORES: feedback_rescore.enqueue, AGENT: feedback_agent.enqueue}
    kinds = {FIT: (text_fit.KIND, text_fit.MODE), SCORES: (feedback_rescore.KIND, None),
             AGENT: (feedback_agent.KIND, None)}
    result: dict[str, Any] = {"jobs": [], "capped": [], "held": []}
    closed = feedback_changes.closed_issue_problem(signal_id)
    for part in PARTS:
        actions = feedback_marks_store.pending_actions(signal_id, part)
        # Разметку сигнала для правил агентам делает агент ОС той же задачей: карточку она не меняет, поэтому идёт и у
        # карточки закрытого выпуска.
        markup = part == AGENT and feedback_markup_store.due(signal_id)
        if not actions and not markup:
            continue
        if closed and actions:
            # Месяц выпуска карточки закрылся, пока часть ждала: модель не зовём, часть закрыта отказом с причиной.
            _refuse_parts(actions, part, closed)
            actions = []
            if not markup:
                continue
        kind, mode = kinds[part]
        if feedback_marks_store.unfinished_job(kind, signal_id, mode=mode):
            continue
        error = feedback_marks_store.last_job_error(kind, signal_id, mode=mode)
        if error and contract.REFUSAL in error:
            # Задачу отклонила старая сборка NL (модель её не видела): ждём пересборки, попытки не сгорают.
            if not nl_ready():
                result["held"].append(part)
                continue
            with connection.get_connection() as conn:
                feedback_marks_store.count_attempt([one["id"] for one in actions], part, conn=conn, reset=True)
                if part == AGENT:
                    feedback_markup_store.count_attempt(signal_id, conn=conn, reset=True)
                conn.commit()
            markup = part == AGENT and feedback_markup_store.due(signal_id)
            actions = feedback_marks_store.pending_actions(signal_id, part)
            error = None
        spent = [one for one in actions if int((feedback_marks_store.part_of(one, part) or {}).get("attempts") or 0)
                 >= MAX_ATTEMPTS]
        if spent:
            _give_up(spent, part, error)
        live = [one for one in actions if one not in spent]
        if not live and not markup:
            continue
        if capped():
            result["capped"].append(part)
            continue
        job = enqueuers[part](signal_id)
        if job is None:
            continue
        with connection.get_connection() as conn:
            feedback_marks_store.count_attempt([one["id"] for one in live], part, conn=conn)
            if markup:
                feedback_markup_store.count_attempt(signal_id, conn=conn)
            conn.commit()
        result["jobs"].append(int(job["id"]))
    return result


def _give_up(actions: list[dict[str, Any]], part: str, error: str | None) -> None:
    _refuse_parts(actions, part, f"задача не выполнена за {MAX_ATTEMPTS} попытки" + (f": {error}" if error else "")
                  + "; оставьте отметку снова")


def _refuse_parts(actions: list[dict[str, Any]], part: str, reason: str) -> None:
    with connection.get_connection() as conn:
        for action in actions:
            feedback_marks_store.settle(action["id"], part, refused=[refused_entry(part, reason)], conn=conn)
        conn.commit()



def nl_ready() -> bool:
    """Есть живой воркер NL полосы пересчётов, которому задачи по отметкам по силам (контракт не старше нынешнего)."""
    from datetime import datetime, timedelta, timezone

    from oiltech_digest import lanes

    fresh = datetime.now(timezone.utc) - timedelta(hours=lanes.CONSUMER_ACTIVE_HOURS)
    return any((one.get("contract") or 0) >= contract.CONTRACT and one.get("last_seen_at") and one["last_seen_at"] >= fresh
               and set(one.get("queues") or []) & {lanes.AI_BULK, lanes.AI_LIVE}
               for one in repository.list_external_consumers())


def capped() -> bool:
    return feedback_marks_store.calls_last_day() >= int(feedback_settings.current()["mark_calls_per_day"])


def scheduler_step() -> dict[str, Any]:
    """Шаг планировщика каждого цикла: ждущие части отметок без идущей задачи ставятся снова (упала, вернулась,
    пришла после выдачи, ждала предохранителя). Итог: сколько задач, сколько ждёт предохранителя."""
    jobs, capped_signals, held = 0, 0, 0
    for signal_id in sorted(set(feedback_marks_store.signals_with_pending()) | set(feedback_markup_store.due_signals())):
        try:
            found = queue(signal_id)
        except Exception:  # noqa: BLE001 - одна карточка не держит остальные
            logger.exception("feedback_marks_step_failed signal=%s", signal_id)
            continue
        jobs += len(found["jobs"])
        capped_signals += bool(found["capped"])
        held += bool(found["held"])
    return {"jobs": jobs, "capped": capped_signals, "held": held,
            "calls_last_day": feedback_marks_store.calls_last_day(),
            "limit": int(feedback_settings.current()["mark_calls_per_day"])}


def cap_warning(settings: dict[str, Any]) -> str | None:
    """Предупреждение администратору: предохранитель сработал, части отметок ждут."""
    limit = int(settings["mark_calls_per_day"])
    used = feedback_marks_store.calls_last_day()
    if used < limit or not feedback_marks_store.signals_with_pending():
        return None
    return (f"Предохранитель задач по отметкам: за сутки {used} из {limit}. Подгонка текста, пересчёт баллов и перенос "
            "атрибутов по новым отметкам ждут и пойдут сами, когда сутки освободятся.")


def settle(signal_id: int, part: str, event_ids: list[int], *, changes: dict[int, list[dict[str, Any]]] | None = None,
           refused: dict[int, list[dict[str, Any]]] | None = None) -> int:
    """Итог задачи модели: закрыть часть у отметок, что в неё вошли (по номерам отметок), и поставить следующую
    задачу, если по карточке пришло что-то ещё. Сколько частей закрыто."""
    wanted = {int(one) for one in event_ids}
    closed = 0
    with connection.get_connection() as conn:
        for action in feedback_marks_store.pending_actions(signal_id, part, conn=conn):
            own = [int(one) for one in action["event_ids"] if int(one) in wanted]
            if not own:
                continue
            event = own[0]
            closed += feedback_marks_store.settle(action["id"], part, changes=(changes or {}).get(event) or [],
                                                  refused=(refused or {}).get(event) or [], conn=conn)
        conn.commit()
    try:
        queue(signal_id)
    except Exception:  # noqa: BLE001 - следующую поставит шаг планировщика
        logger.exception("feedback_marks_requeue_failed signal=%s", signal_id)
    return closed
