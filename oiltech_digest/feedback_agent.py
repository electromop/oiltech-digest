"""Агент ОС по отметке (ОС v2): атрибуты, которые администратор написал словами в «Рекомендациях
AI-агенту», ложатся в эту карточку сразу, и разметка сигнала для правил агентам (feedback_markup).

Вид задачи feedback_mark на внешнем воркере (контракт 16; с разметкой сигнала: 17), полоса пересчётов, одна задача на
карточку, пока прежняя не выполнена; модель и уровень рассуждения из настроек контура ОС. Задачу ставит любая отметка
карточки (разметка), у отметки администратора с рекомендациями ещё и перенос атрибутов. Ядро собирает пакет при выдаче:
карточка (поля и кто их поставил), текст главной публикации, отметки карточки за 30 дней без имён авторов (роль),
отклики потребителя выпуска, что уже применено сразу, справочники атрибутов, агенты и шаги, действующие правила.
Воркер без базы зовёт модель на карточку и возвращает ответ как есть. Ядро проверяет атрибуты кодом: поле из
«Атрибутов сигнала», значение из справочника (feedback_attributes.parse), номер отметки администратора этой карточки
из задачи, цитата дословно из текста этой отметки; атрибут, заданный в поле формы той же отметки, не трогается (поле
формы главнее). Прошедшее ложится сразу записью изменения с отменой. Разметку проверяет и пишет feedback_markup.
Расход: стадия feedback_mark.
"""

from __future__ import annotations

import math
from datetime import timedelta
from typing import Any, Callable

from oiltech_digest import (config, feedback_attributes, feedback_changes, feedback_describe, feedback_markup,
                            feedback_settings)
from oiltech_digest.db import feedback_markup_store, feedback_marks_store, feedback_store, repository
from oiltech_digest.db.feedback_marks_store import AGENT, TRIGGER

KIND = "feedback_mark"
STAGE = KIND
PROMPT_VERSION = "2026-12-02.1"
_OUTPUT_TOKENS = 2500
_TEXT_CHARS = 4000
_MARK_CHARS = 2000
_QUOTE_MIN = 4
_TASK = """Ты агент ОС платформы мониторинга нефтесервиса. Эксперты оставляют на карточке сигнала отметки обратной связи.
В отметках администратора в «Рекомендациях AI-агенту» бывают правки атрибутов этой карточки, написанные словами:
«дата события март 2025», «регион: Ближний Восток», «участники: SLB; ADNOC», «это пилот, а не внедрение».

Первая задача: найди такие правки только в отметках, помеченных «перенести», и верни их списком attributes:
- field: поле из списка полей ниже; value: значение из списка значений этого поля (дата события: ГГГГ-ММ-ДД, ГГГГ-ММ
  или ГГГГ; страны события: до трёх коротких русских имён через «;»; компании-участники: имена через «;»);
- mark: номер отметки, где правка написана; quote: дословный фрагмент текста этой отметки, где она названа.
Бери только то, что администратор прямо называет для этой карточки. Пожелания на будущее, общие правила агентам,
оценку сигнала и правки заголовка и сути не бери. Поле, которое отметка уже задала в «Атрибутах сигнала», не бери.
Значения, которого нет в списке, не придумывай. Нет таких правок: пустой список."""


# --- Постановка (ядро) ---------------------------------------------------------------------------


def enqueue(signal_id: int) -> dict[str, Any] | None:
    """Задача агента ОС по ждущим отметкам карточки: полоса пересчётов, модель и уровень из настроек контура."""
    from oiltech_digest import network_policy

    settings = feedback_settings.current()
    route = network_policy.route_ai_bulk()
    return repository.create_background_job(
        KIND, {"signal_ids": [int(signal_id)], "trigger": TRIGGER, "model": settings["agent_model"],
               "reasoning": settings["agent_reasoning"]},
        queue_name=route.queue_name, execution_region=route.execution_region, capability=route.capability)


# --- Пакет (ядро, при выдаче) --------------------------------------------------------------------


def build_payload(job_payload: dict[str, Any]) -> dict[str, Any]:
    """Самодостаточный пакет для воркера без базы: карточки с ждущим агентом ОС, публикации, отметки без имён и
    справочники атрибутов."""
    ctx = feedback_attributes.context()
    items = [item for one in job_payload.get("signal_ids") or [] if (item := _item(int(one)))]
    rules = feedback_markup.rules_block() if any("markup_to" in item for item in items) else []
    return {"kind": KIND, "model": job_payload.get("model"), "reasoning": job_payload.get("reasoning"),
            "prompt_version": PROMPT_VERSION, "choices": _choices(ctx), "items": items, "rules": rules}


def _choices(ctx: dict[str, Any]) -> dict[str, list[str]]:
    from oiltech_digest.feedback_changes import FIELDS

    found = {field: list(ctx["choices"].get(field) or []) for field in feedback_attributes.ATTRIBUTES
             if FIELDS[field].kind in ("theme", "choice")}
    found["oilfield_relevance"] = [one["label"] for one in ctx.get("relevance") or []]
    return found


def _item(signal_id: int) -> dict[str, Any] | None:
    actions = feedback_marks_store.pending_actions(signal_id, AGENT)
    wanted = sorted({int(one) for action in actions for one in action["event_ids"]})
    if not wanted and feedback_markup_store.waiting(signal_id) is None:
        return None
    # Часы базы, а не приложения: свежая отметка записана по ним и иначе выпала бы из окна.
    now = feedback_store.db_now()
    marks = feedback_store.signal_marks([signal_id], now - timedelta(days=feedback_markup.window_days()), now).get(
        signal_id) or []
    applied = [change for action in actions for change in (action["details"] or {}).get("changes") or []]
    item = _card_item(signal_id, marks, wanted, applied)
    return None if item is None else {**item, **feedback_markup.item_part(signal_id, marks, now)}


def exam_item(signal_id: int, marks: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Карточка для проверки уровня рассуждения на эталоне (feedback_weekly_exam): вход разметки, как у воркера, без
    переноса атрибутов и откликов."""
    item = _card_item(signal_id, marks, [], [])
    return None if item is None or not marks else {**item, "markup_to": max(int(mark["id"]) for mark in marks),
                                                    "reactions": []}


def _card_item(signal_id: int, marks: list[dict[str, Any]], wanted: list[int],
               applied: list[dict[str, Any]]) -> dict[str, Any] | None:
    from oiltech_digest.db import signal_card_store
    from oiltech_digest.signal_card_pack import publication_text

    card = feedback_store.review_cards([signal_id]).get(signal_id)
    if card is None:
        return None
    rows = feedback_marks_store.mark_rows([int(mark["id"]) for mark in marks])
    publication = next(iter(signal_card_store.card_inputs([signal_id])), {})
    return {
        "signal_id": signal_id, "event_ids": wanted, "card": {**card_lines(card), **score_lines(card)},
        "set_by": {key: value for key, value in (card.get("card_set_by") or {}).items() if isinstance(value, str)},
        "publication": {"title": publication_text(publication.get("title"))[:500],
                        "text": publication_text(publication.get("text"))[:_TEXT_CHARS]},
        "marks": [_mark(mark, wanted, rows) for mark in marks],
        "applied": [feedback_describe.describe(change) for change in applied],
    }


# Подписи «Решения платформы», как на экране витрины (SignalRadarPage.MATURITY_LABELS).
PLATFORM_DECISION_RU = {"watch": "Наблюдать", "shortlist": "Кандидат", "proven": "Подтверждено", "reject": "Отклонено"}


def card_lines(card: dict[str, Any]) -> dict[str, str]:
    """Карточка, как её видят люди: подписи полей и значения."""
    columns = {key: card.get(key) for key in ("event_date", "event_date_precision", "event_countries",
                                               "participants_json")}
    values = {
        "Заголовок": card.get("title_ru") or card.get("title") or "",
        "Суть": card.get("summary") or "",
        "Категория": feedback_changes.CATEGORY_RU.get(card.get("signal_category"), card.get("signal_category") or ""),
    }
    for field in ("theme", "event_type", "technology_maturity", "event_date", "event_countries", "region",
                  "technology_class", "participants"):
        spec = feedback_changes.FIELDS[field]
        own = {column: card.get(column) for column in spec.columns}
        values[spec.label] = feedback_describe.display_value(field, {**columns, **own})
    return {key: str(value) for key, value in values.items()}


def score_lines(card: dict[str, Any]) -> dict[str, str]:
    """Балл, ступень и «Решение платформы», как их видят люди, и откуда балл: без них агент ОС не сравнит оценку
    человека с оценкой агента баллов. Строка говорит, чей это балл или почему его нет: расхождение с отклонённой
    «Отбором», «другим», ещё не оценённой или решённой до «Отбора» карточкой не ошибка агента баллов. Убранную людьми
    карточку «Отбор» мог брать: строка называет его прежнее решение, иначе её «не брать» выглядело бы решением «Отбора»
    и его ошибка терялась бы."""
    previous = _before_removal(card)
    if previous is not None:
        decision = PLATFORM_DECISION_RU.get(previous.get("maturity") or "")
        return {"Балл платформы": _removed_text(card, previous),
                "Решение платформы": f"убрано людьми (до этого: {decision})" if decision else "убрано людьми"}
    lines = {"Балл платформы": _score_text(card)}
    decision = PLATFORM_DECISION_RU.get(card.get("maturity") or "")
    if decision:
        lines["Решение платформы"] = decision
    return lines


def _before_removal(card: dict[str, Any]) -> dict[str, Any] | None:
    """Поля «Отбора» до уборки людьми; карточка не убрана людьми: None."""
    from oiltech_digest.feed_window import OTBOR_REJECT

    removal = card.get("human_removal")
    if card.get("otbor_decision") != OTBOR_REJECT or not isinstance(removal, dict):
        return None
    previous = removal.get("previous")
    return previous if isinstance(previous, dict) else {}


def _removed_text(card: dict[str, Any], previous: dict[str, Any]) -> str:
    from oiltech_digest.feed_window import OTBOR_ACCEPT, OTBOR_REJECT

    if previous.get("otbor_decision") == OTBOR_REJECT:
        return "без баллов: убрано людьми, «Отбор» тоже не брал"
    if previous.get("otbor_decision") != OTBOR_ACCEPT:
        return "убрано людьми, «Отбор» не решал"
    return "убрано людьми, «Отбор» брал; " + _accepted_score(card)


def _score_text(card: dict[str, Any]) -> str:
    from oiltech_digest.db.repository import CARD_SET_BY_HUMAN
    from oiltech_digest.feed_window import OTBOR_REJECT

    score = card.get("score")
    if card.get("otbor_decision") is None and card.get("otbor_failure") is None \
            and card.get("filter_stage") != "search":
        if score is None:
            return "без баллов"
        return f"{_rounded(score)}, балл прежней цепочки до «Отбора», агент баллов его не ставил"
    if card.get("otbor_decision") == OTBOR_REJECT:
        if (card.get("card_set_by") or {}).get("otbor_decision") == CARD_SET_BY_HUMAN:
            return "без баллов: «не брать» решил человек"
        return "без баллов: отклонено «Отбором»"
    return _accepted_score(card)


def _accepted_score(card: dict[str, Any]) -> str:
    """Балл карточки, которую «Отбор» брал: ступень второго вызова, пересчёт или почему баллов нет."""
    from oiltech_digest import signal_scoring

    score = card.get("score")
    if card.get("signal_category") == "other":
        return "без баллов: категория «другое»"
    if card.get("scores_stale_since") is not None:
        return "пересчитывается"
    if card.get("score_band") is None or score is None:
        return "без баллов: ещё не оценена"
    band = signal_scoring.label(float(score), card.get("score_band"))
    return f"{_rounded(score)} (ступень «{band.lower()}»)" if band else str(_rounded(score))


def _rounded(score: Any) -> int:
    """Целое, как на экране (Math.round): половина вверх, а не к чётному."""
    return int(math.floor(float(score) + 0.5))


def _mark(mark: dict[str, Any], wanted: list[int], rows: dict[int, dict[str, Any]]) -> dict[str, Any]:
    """Отметка без имени автора: роль, день, тексты; у переносимой: какие поля уже задала форма."""
    own = rows.get(int(mark["id"])) or {}
    undone = mark.get("correction_undone_at") is not None
    return {"id": int(mark["id"]), "role": feedback_describe.role_label(mark.get("role"), without="автор материала"),
            "day": feedback_describe.day(mark["created_at"]), "transfer": int(mark["id"]) in wanted,
            "verdict": feedback_describe.VERDICT_RU.get(mark.get("verdict") or "", mark.get("verdict") or ""),
            "reason": _cut(mark.get("reason")), "comment": _cut(mark.get("comment")),
            "title": "" if undone else _cut(mark.get("corrected_title")),
            "summary": "" if undone else _cut(mark.get("corrected_thesis")),
            "duplicate_of": mark.get("duplicate_of_signal_id"),
            "form_fields": sorted((own.get("attributes_json") or {}).keys())}


def _cut(value: Any) -> str:
    return " ".join(str(value or "").split())[:_MARK_CHARS]


# --- Вызов модели (воркер, без базы) -------------------------------------------------------------


def answer_schema() -> dict[str, Any]:
    return {"name": "feedback_mark", "schema": {
        "type": "object", "additionalProperties": False, "required": ["attributes", "errors"],
        "properties": {"attributes": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["field", "value", "mark", "quote"],
            "properties": {"field": {"type": "string", "enum": list(feedback_attributes.ATTRIBUTES)},
                           "value": {"type": "string"}, "mark": {"type": "integer"}, "quote": {"type": "string"}},
        }}, "errors": feedback_markup.errors_schema()},
    }}


def instructions(choices: dict[str, list[str]]) -> str:
    from oiltech_digest.feedback_changes import FIELDS

    lines = [_TASK, "", "Поля и значения:"]
    for field in feedback_attributes.ATTRIBUTES:
        listed = choices.get(field)
        values = "; ".join(listed) if listed else {"event_date": "дата ГГГГ-ММ-ДД, ГГГГ-ММ или ГГГГ",
                                                    "event_countries": "до трёх стран",
                                                    "participants": "компании через «;»"}.get(field, "")
        lines.append(f"- {field} ({FIELDS[field].label}): {values}")
    lines += ["", feedback_markup.TASK, "", feedback_markup.agents_text()]
    return "\n".join(lines)


def model_input(item: dict[str, Any], rules: list[dict[str, Any]] | None = None) -> str:
    lines = [f"Карточка №{item.get('signal_id')}"]
    lines += [f"{label}: {value}" for label, value in (item.get("card") or {}).items()]
    if item.get("applied"):
        lines.append("Уже применено сразу по отметкам: " + "; ".join(item["applied"]))
    publication = item.get("publication") or {}
    lines += ["", f"Публикация: {publication.get('title') or ''}", publication.get("text") or "", "", "Отметки:"]
    for mark in item.get("marks") or []:
        flag = ", перенести" if mark.get("transfer") else ""
        form = f"; в «Атрибутах сигнала» уже задано: {', '.join(mark['form_fields'])}" if mark.get("form_fields") else ""
        lines.append(f"Отметка №{mark['id']} ({mark['role']}, {mark['day']}{flag}{form}):")
        for label, key in (("Оценка", "verdict"), ("Обоснование оценки", "reason"),
                           ("Рекомендации AI-агенту", "comment"), ("Предложенный заголовок", "title"),
                           ("Предложенная суть", "summary"), ("Дубль карточки №", "duplicate_of")):
            if mark.get(key):
                lines.append(f"  {label}: {mark[key]}")
    if "markup_to" in item:
        lines += feedback_markup.input_lines(item, rules or [])
    return "\n".join(lines)


def process_payload(payload: dict[str, Any], heartbeat: Callable[..., None] | None = None) -> dict[str, Any]:
    """Сторона воркера: вызов модели на карточку; ответ модели как есть."""
    from oiltech_digest.processing.external_ai import StopRequested
    from oiltech_digest.processing.openai_client import output_budget
    from oiltech_digest.processing.pipeline import make_client

    model = str(payload.get("model") or "").strip()
    if not model:
        raise ValueError("feedback_mark: в задаче нет модели агента ОС (настройка контура ОС на ядре)")
    client = make_client()
    rows: list[dict[str, Any]] = []
    result = {"feedback_mark": True, "kind": KIND, "prompt_version": payload.get("prompt_version"), "marks": rows}
    for item in payload.get("items") or []:
        if heartbeat:
            try:
                heartbeat(result)
            except StopRequested:
                result["partial"] = True
                break
        row: dict[str, Any] = {"signal_id": item.get("signal_id"), "event_ids": item.get("event_ids") or [],
                               **({"markup_to": item["markup_to"]} if "markup_to" in item else {})}
        try:
            response = client.complete_json(
                instructions(payload.get("choices") or {}), model_input(item, payload.get("rules")), answer_schema(),
                max_output_tokens=output_budget(_OUTPUT_TOKENS, payload.get("reasoning")), model=model,
                reasoning_effort=payload.get("reasoning"))
        except Exception as exc:  # noqa: BLE001 - одна карточка не роняет пачку
            rows.append({**row, "error": str(exc)[:300]})
            continue
        rows.append({**row, "answer": response.data, "model": response.model, "input_tokens": response.input_tokens,
                     "output_tokens": response.output_tokens})
    return result


# --- Применение (ядро) ---------------------------------------------------------------------------


def apply_result(result: dict[str, Any], *, job_id: int | None, signal_ids: list[Any] | None) -> dict[str, Any]:
    """Сторона ядра: проверить ответ кодом и положить прошедшие атрибуты на карточку; закрыть часть агента ОС у
    отметок, что вошли в задачу; записать разметку сигнала. Сбой модели: часть и разметка ждут следующей попытки."""
    from oiltech_digest import feedback_marks

    expected = {str(one) for one in signal_ids or []}
    rows = [row for row in result.get("marks") or [] if isinstance(row, dict) and str(row.get("signal_id")) in expected]
    feedback_store.record_usage(job_id, [usage for row in rows if (usage := _usage(row))], stage=STAGE)
    applied: dict[str, Any] = {"written": 0, "refused": 0, "errors": []}
    for row in rows:
        signal_id = int(row["signal_id"])
        actions = feedback_marks_store.pending_actions(signal_id, AGENT)
        pending = {int(one) for action in actions for one in action["event_ids"]}
        taken = sorted(pending & {int(one) for one in row.get("event_ids") or [] if isinstance(one, int)})
        marked_up = isinstance(row.get("markup_to"), int) and not row.get("error")
        if marked_up:
            applied["markups"] = applied.get("markups", 0) + feedback_markup.record(
                signal_id, row, job_id=job_id, prompt_version=str(result.get("prompt_version") or "")[:40] or None)
        if row.get("error") or not taken:
            if row.get("error") or not marked_up:
                applied["errors"].append({"signal_id": signal_id,
                                          "error": str(row.get("error") or "отметки не из задачи")})
            _requeue(signal_id)
            continue
        changes, refused = checked_apply(signal_id, row.get("answer"), taken)
        applied["written"] += sum(len(one) for one in changes.values())
        applied["refused"] += sum(len(one) for one in refused.values())
        feedback_marks.settle(signal_id, AGENT, taken, changes=changes, refused=refused)
    return applied


def _requeue(signal_id: int) -> None:
    """Пока задача шла, по карточке пришла новая отметка: следующую задачу поставить сразу (иначе: шаг планировщика)."""
    import logging

    from oiltech_digest import feedback_marks

    try:
        feedback_marks.queue(signal_id)
    except Exception:  # noqa: BLE001 - следующую поставит шаг планировщика
        logging.getLogger(__name__).exception("feedback_mark_requeue_failed signal=%s", signal_id)


def checked_apply(signal_id: int, answer: Any, taken: list[int]) -> tuple[dict[int, list], dict[int, list]]:
    """Атрибуты ответа: проверка кодом и запись на карточку. По отметкам: что легло, что нет и почему. Поле дважды:
    берётся из более поздней отметки."""
    from oiltech_digest.feedback_changes import ChangeRefused

    changes: dict[int, list[dict[str, Any]]] = {}
    refused: dict[int, list[dict[str, Any]]] = {}
    marks = feedback_marks_store.mark_rows(taken)
    if not isinstance(answer, dict) or not isinstance(answer.get("attributes"), list):
        refused.setdefault(taken[-1], []).append(_refused("agent", "ответ агента ОС не по схеме"))
        return changes, refused
    found: dict[str, dict[str, Any]] = {}
    for one in answer["attributes"]:
        if not isinstance(one, dict):
            continue
        field, mark = str(one.get("field") or ""), one.get("mark")
        event_id = int(mark) if isinstance(mark, int) and mark in marks else None
        problem = _problem(field, event_id, marks, str(one.get("quote") or ""))
        if problem:
            refused.setdefault(event_id or taken[-1], []).append(_refused(field, problem))
            continue
        if field not in found or event_id > found[field]["mark"]:
            found[field] = {"mark": event_id, "value": str(one.get("value") or ""),
                            "quote": " ".join(str(one.get("quote") or "").split())[:500]}
    ctx = feedback_attributes.context()
    for field, one in found.items():
        card = feedback_store.review_cards([signal_id]).get(int(signal_id)) or {}
        value, problem = feedback_attributes.parse(field, one["value"], card, ctx)
        if problem == feedback_attributes.SAME:
            continue
        if problem is None:
            try:
                changes.setdefault(one["mark"], []).append(feedback_attributes.apply(
                    signal_id, field, value, author=marks[one["mark"]].get("author_name"), source="agent",
                    event_id=one["mark"], quote=one["quote"]))
                continue
            except ChangeRefused as exc:
                problem = str(exc)
        refused.setdefault(one["mark"], []).append(_refused(field, str(problem)))
    return changes, refused


def _problem(field: str, event_id: int | None, marks: dict[int, dict[str, Any]], quote: str) -> str | None:
    if field not in feedback_attributes.ATTRIBUTES:
        return f"поле «{field[:40]}» не из «Атрибутов сигнала»"
    if event_id is None:
        return "номер отметки не из этой карточки"
    mark = marks[event_id]
    if field in (mark.get("attributes_json") or {}):
        return "поле уже задано в «Атрибутах сигнала» этой отметки: оно главнее"
    if not _quoted(quote, mark):
        return "цитаты нет в тексте отметки"
    return None


def _quoted(quote: str, mark: dict[str, Any]) -> bool:
    plain = feedback_describe.plain
    wanted = plain(quote).strip(" .,;:!?\"'")
    if len(wanted) < _QUOTE_MIN:
        return False
    return any(wanted in plain(part) for part in (mark.get("comment"), mark.get("reason")) if part)


def _refused(field: str, reason: str) -> dict[str, Any]:
    from oiltech_digest.feedback_changes import FIELDS

    spec = FIELDS.get(field)
    label = spec.label if spec else "Агент ОС"
    # Причина разбора значения уже начинается с подписи поля: подпись стоит в записи отдельно.
    text = str(reason).removeprefix(f"{label}: ")
    return {"field": field, "label": label, "reason": text[:500], "source": "agent"}


def _usage(row: dict[str, Any]) -> dict[str, Any] | None:
    """Строка расхода по карточке из итога воркера: токены и цена по ставке модели; без токенов: None."""
    try:
        tokens_in = max(0, int(row.get("input_tokens") or 0))
        tokens_out = max(0, int(row.get("output_tokens") or 0))
        signal_id = int(row["signal_id"])
    except (TypeError, ValueError, KeyError):
        return None
    if not tokens_in + tokens_out:
        return None
    model = str(row.get("model") or "")[:100] or None
    price_in, price_out = config.price_for_model(model)
    return {"signal_id": signal_id, "model": model, "input_tokens": tokens_in, "output_tokens": tokens_out,
            "cost_usd": round((tokens_in * price_in + tokens_out * price_out) / 1_000_000, 6)}
