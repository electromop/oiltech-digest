"""Агент ОС по отметке (ОС v2, #220, ADR 0010): атрибуты, которые администратор написал словами в «Рекомендациях
AI-агенту», ложатся в эту карточку сразу.

Вид задачи feedback_mark на внешнем воркере (контракт 16), полоса пересчётов, одна задача на карточку, пока прежняя не
выполнена; модель и уровень рассуждения из настроек контура ОС (gpt-6-sol с рассуждением). Ядро собирает пакет при
выдаче: карточка (поля и кто их поставил), текст главной публикации, отметки карточки за 30 дней без имён авторов
(роль), что уже применено сразу, справочники атрибутов. Воркер без базы зовёт модель на карточку и возвращает ответ как
есть. Ядро проверяет его кодом: поле из «Атрибутов сигнала», значение из справочника (feedback_attributes.parse), номер
отметки администратора этой карточки из задачи, цитата дословно из текста этой отметки; атрибут, заданный в поле формы
той же отметки, не трогается (поле формы главнее). Прошедшее ложится сразу записью изменения с отменой. Расход: стадия
feedback_mark. Разметку сигнала для правил агентам добавит недельный список правил (следующий шаг ОС v2).
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Callable

from oiltech_digest import feedback_attributes, feedback_settings
from oiltech_digest.db import feedback_marks_store, feedback_store, repository
from oiltech_digest.db.feedback_marks_store import AGENT, TRIGGER

KIND = "feedback_mark"
STAGE = KIND
PROMPT_VERSION = "2026-11-29.1"
_OUTPUT_TOKENS = 1200
_TEXT_CHARS = 4000
_MARK_CHARS = 2000
_WINDOW_DAYS = 30
_QUOTE_MIN = 4
_ROLE_RU = {"admin": "администратор", "user": "участник"}

_TASK = """Ты агент ОС платформы мониторинга нефтесервиса. Эксперты оставляют на карточке сигнала отметки обратной связи.
В отметках администратора в «Рекомендациях AI-агенту» бывают правки атрибутов этой карточки, написанные словами:
«дата события март 2025», «регион: Ближний Восток», «участники: SLB; ADNOC», «это пилот, а не внедрение».

Найди такие правки только в отметках, помеченных «перенести», и верни их списком:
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
    return {"kind": KIND, "model": job_payload.get("model"), "reasoning": job_payload.get("reasoning"),
            "prompt_version": PROMPT_VERSION, "choices": _choices(ctx), "items": items}


def _choices(ctx: dict[str, Any]) -> dict[str, list[str]]:
    from oiltech_digest.feedback_changes import FIELDS

    found = {field: list(ctx["choices"].get(field) or []) for field in feedback_attributes.ATTRIBUTES
             if FIELDS[field].kind in ("theme", "choice")}
    found["oilfield_relevance"] = [one["label"] for one in ctx.get("relevance") or []]
    return found


def _item(signal_id: int) -> dict[str, Any] | None:
    from oiltech_digest.db import signal_card_store
    from oiltech_digest.feedback_review import card_lines
    from oiltech_digest.signal_card_pack import publication_text

    actions = feedback_marks_store.pending_actions(signal_id, AGENT)
    wanted = sorted({int(one) for action in actions for one in action["event_ids"]})
    if not wanted:
        return None
    card = feedback_store.review_cards([signal_id]).get(signal_id)
    if card is None:
        return None
    from oiltech_digest import feedback_describe

    # Часы базы, а не приложения: свежая отметка записана по ним и иначе выпала бы из окна.
    now = feedback_store.db_now()
    marks = feedback_store.signal_marks([signal_id], now - timedelta(days=_WINDOW_DAYS), now).get(signal_id) or []
    rows = feedback_marks_store.mark_rows(wanted)
    publication = next(iter(signal_card_store.card_inputs([signal_id])), {})
    applied = [change for action in actions for change in (action["details"] or {}).get("changes") or []]
    return {
        "signal_id": signal_id, "event_ids": wanted, "card": card_lines(card),
        "set_by": {key: value for key, value in (card.get("card_set_by") or {}).items() if isinstance(value, str)},
        "publication": {"title": publication_text(publication.get("title"))[:500],
                        "text": publication_text(publication.get("text"))[:_TEXT_CHARS]},
        "marks": [_mark(mark, wanted, rows) for mark in marks],
        "applied": [feedback_describe.describe(change) for change in applied],
    }


def _mark(mark: dict[str, Any], wanted: list[int], rows: dict[int, dict[str, Any]]) -> dict[str, Any]:
    """Отметка без имени автора: роль, день, тексты; у переносимой: какие поля уже задала форма."""
    from oiltech_digest.feedback_review_rules import VERDICT_RU

    own = rows.get(int(mark["id"])) or {}
    return {"id": int(mark["id"]), "role": _ROLE_RU.get(mark.get("role") or "", "автор материала"),
            "day": str(mark["created_at"])[:10], "transfer": int(mark["id"]) in wanted,
            "verdict": VERDICT_RU.get(mark.get("verdict") or "", mark.get("verdict") or ""),
            "reason": _cut(mark.get("reason")), "comment": _cut(mark.get("comment")),
            "form_fields": sorted((own.get("attributes_json") or {}).keys())}


def _cut(value: Any) -> str:
    return " ".join(str(value or "").split())[:_MARK_CHARS]


# --- Вызов модели (воркер, без базы) -------------------------------------------------------------


def answer_schema() -> dict[str, Any]:
    return {"name": "feedback_mark_attributes", "schema": {
        "type": "object", "additionalProperties": False, "required": ["attributes"],
        "properties": {"attributes": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["field", "value", "mark", "quote"],
            "properties": {"field": {"type": "string", "enum": list(feedback_attributes.ATTRIBUTES)},
                           "value": {"type": "string"}, "mark": {"type": "integer"}, "quote": {"type": "string"}},
        }}},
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
    return "\n".join(lines)


def model_input(item: dict[str, Any]) -> str:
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
                           ("Рекомендации AI-агенту", "comment")):
            if mark.get(key):
                lines.append(f"  {label}: {mark[key]}")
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
        row: dict[str, Any] = {"signal_id": item.get("signal_id"), "event_ids": item.get("event_ids") or []}
        try:
            response = client.complete_json(
                instructions(payload.get("choices") or {}), model_input(item), answer_schema(),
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
    отметок, что вошли в задачу. Сбой модели: часть ждёт следующей попытки."""
    from oiltech_digest import feedback_marks
    from oiltech_digest.feedback_review import _usage

    expected = {str(one) for one in signal_ids or []}
    rows = [row for row in result.get("marks") or [] if isinstance(row, dict) and str(row.get("signal_id")) in expected]
    feedback_store.record_usage(job_id, [usage for row in rows if (usage := _usage(row))], stage=STAGE)
    applied: dict[str, Any] = {"written": 0, "refused": 0, "errors": []}
    for row in rows:
        signal_id = int(row["signal_id"])
        actions = feedback_marks_store.pending_actions(signal_id, AGENT)
        pending = {int(one) for action in actions for one in action["event_ids"]}
        taken = sorted(pending & {int(one) for one in row.get("event_ids") or [] if isinstance(one, int)})
        if row.get("error") or not taken:
            applied["errors"].append({"signal_id": signal_id, "error": str(row.get("error") or "отметки не из задачи")})
            continue
        changes, refused = checked_apply(signal_id, row.get("answer"), taken)
        applied["written"] += sum(len(one) for one in changes.values())
        applied["refused"] += sum(len(one) for one in refused.values())
        feedback_marks.settle(signal_id, AGENT, taken, changes=changes, refused=refused)
    return applied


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
    from oiltech_digest.feedback_review_rules import plain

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
