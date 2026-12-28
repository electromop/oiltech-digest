"""Правки участников (ОС v2): что отметка участника поменяла бы в карточке, будь она отметкой администратора.

Отметка участника (учётки без прав администратора) карточку не меняет. По ней заводится правка участника: строка
журнала ОС вида participant_edit, одна на отметку, со списком того, что отметка администратора применила бы сразу
(feedback_marks.apply): уборка в «Убрано людьми» («Не релевантно», «Низкая ценность / шум»), категория («Не тот
блок», с категорией, куда перенести), склейка («Дубль» с номером), пересчёт баллов («Оценка завышена»), заголовок и
суть (подгонка «Сутью и переводом»), атрибуты из поля «Атрибуты сигнала». Значение атрибута не из справочника правкой
не становится (видно с причиной), такое же, как на карточке, тоже; отметка без единого такого поля правки не заводит.
Атрибуты, написанные словами в «Рекомендациях AI-агенту», правкой участника не становятся: агент ОС переносит их только
из отметок администратора. Карточку выпуска закрытого месяца не меняет ни один путь: правка по ней не заводится, а
участник получает причину.

Правка ждёт решения администратора во вкладке «Предложено пользователями» (participant_edits_journal). «Принять»
применяет её тем же путём, что отметку администратора: атрибут кодом, текст подгонкой «Сути и перевода» (текст участника
за основу, запись правки с автором отметки), баллы пересчётом; строка «сразу» ложится под правку (parent_id) и видна в
«Применено автоматически» с отменой. «Отклонить» ничего не меняет, правка остаётся в журнале. Без решения дольше срока
из настроек контура: «устарело», тоже ничего не меняет. Решает только администратор (проверка прав: API).
"""

from __future__ import annotations

import logging
from typing import Any

from oiltech_digest import feedback_attributes, feedback_changes, feedback_marks, feedback_undo
from oiltech_digest.db import feedback_marks_store, feedback_store, participant_edits_store
from oiltech_digest.db.feedback_store import APPROVED, DISMISSED, PARTICIPANT_EDIT, PENDING, STALE
from oiltech_digest.feedback_journal_base import JournalNotFound, JournalRefused
from oiltech_digest.signal_feedback import DUPLICATE, OVERRATED, WRONG_BLOCK

logger = logging.getLogger(__name__)

DECISIONS = {"approve": APPROVED, "dismiss": DISMISSED}
STATUS_LABELS = {PENDING: "ждёт администратора", APPROVED: "принято", DISMISSED: "отклонено", STALE: "устарело"}
# Поля правки, которые задаёт оценка отметки (уборка, категория, склейка, пересчёт): при «Принять» оценка едет в
# действие, иначе нет (оценка без такого поля карточку не меняет и у администратора).
VERDICT_FIELDS = frozenset({"removed", "signal_category", "duplicate_of", "scores"})
TEXT_COLUMNS = (("title", "corrected_title"), ("summary", "corrected_thesis"))
# «Не тот блок» переносит карточку из одной витрины в другую: куда, считается по категории на момент отметки.
OTHER_CATEGORY = {"business": "technology", "technology": "business"}


def items_of(mark: dict[str, Any], card: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Что отметка поменяла бы в карточке, будь она отметкой администратора, и что правкой не станет (значение атрибута
    не из справочника) с причиной. mark: поля отметки, как их принимает feedback_marks.apply."""
    items: list[dict[str, Any]] = []
    verdict = mark.get("verdict")
    if verdict in feedback_marks.REMOVAL_CAUSES:
        items.append({"field": "removed", "cause": feedback_marks.REMOVAL_CAUSES[verdict]})
    elif verdict == WRONG_BLOCK:
        items.append({"field": "signal_category", "to": OTHER_CATEGORY.get(card.get("signal_category") or "")})
    elif verdict == DUPLICATE and mark.get("duplicate_of") is not None:
        items.append({"field": "duplicate_of", "named": int(mark["duplicate_of"])})
    elif verdict == OVERRATED:
        items.append({"field": "scores"})
    for field, key in TEXT_COLUMNS:
        text = str(mark.get(key) or "").strip()
        if text:
            items.append({"field": field, "text": text})
    refused: list[dict[str, Any]] = []
    attributes = mark.get("attributes") or {}
    ctx = feedback_attributes.context() if attributes else {}
    for field, raw in attributes.items():
        _value, problem = feedback_attributes.parse(field, raw, card, ctx)
        if problem == feedback_attributes.SAME:
            continue
        if problem:
            refused.append(feedback_marks.refused_entry(field, problem))
            continue
        items.append({"field": field, "raw": raw})
    return items, refused


def record(event_id: int, signal_id: int, mark: dict[str, Any], *, author: str | None,
           user_id: int | None) -> dict[str, Any] | None:
    """Правка участника по его отметке: строка журнала «ждёт администратора» (номер, статус, поля). Карточка в выпуске
    закрытого месяца: правки нет, причина (refused) и поля, которые она поменяла бы. None: отметка ничего бы не
    поменяла или карточки нет."""
    card = feedback_store.review_cards([signal_id]).get(int(signal_id))
    if card is None:
        return None
    items, refused = items_of(mark, card)
    if not items:
        return None
    fields = [item["field"] for item in items]
    closed = feedback_changes.closed_issue_problem(signal_id)
    if closed:
        return {"refused": closed, "fields": fields}
    agents = {feedback_changes.FIELDS[item["field"]].agent for item in items}
    edit_id = feedback_store.create_action(PARTICIPANT_EDIT, PENDING, signal_id=signal_id, event_ids=[event_id],
                                           agents=agents, details={"items": items, "refused": refused},
                                           author=author, user_id=user_id)
    return {"id": edit_id, "status": PENDING, "fields": fields}


def decide(edit_id: int, decision: str, *, author: str | None, user_id: int | None) -> dict[str, Any]:
    """«Принять» или «Отклонить» правку участника. Принятую система применяет тем же путём, что отметку
    администратора, от имени администратора; отклонённая ничего не меняет. JournalNotFound: правки нет;
    JournalRefused: она уже не ждёт решения или применить не вышло (тогда правка снова ждёт)."""
    status = DECISIONS.get(decision)
    if status is None:
        raise JournalRefused("правку участника можно принять или отклонить")
    edit = participant_edits_store.record_decision(edit_id, status, author=author, user_id=user_id)
    if edit is None:
        found = feedback_store.get_action(edit_id)
        if found is None or found["kind"] != PARTICIPANT_EDIT:
            raise JournalNotFound(f"правки участника №{int(edit_id)} нет")
        raise JournalRefused(f"правка уже не ждёт решения: {STATUS_LABELS.get(found['status'], found['status'])}")
    if status == DISMISSED:
        return {"status": DISMISSED}
    try:
        outcome = _apply(edit, author=author, user_id=user_id)
    except Exception as exc:  # noqa: BLE001 - правка не теряется: снова ждёт решения
        logger.exception("participant_edit_apply_failed edit=%s", edit_id)
        participant_edits_store.reopen(edit_id)
        raise JournalRefused(f"применить правку не вышло, она снова ждёт решения: {str(exc)[:200]}") from exc
    return {"status": APPROVED, **outcome}


def take_back(edit_id: int, *, author: str | None, user_id: int | None) -> dict[str, Any]:
    """Взять решение назад: правка снова ждёт. Принятая сначала снимается с карточки (как «Отменить» в «Уже применено»):
    если карточку с тех пор меняли и отменить нельзя, решение остаётся."""
    edit = feedback_store.get_action(edit_id)
    if edit is None or edit["kind"] != PARTICIPANT_EDIT:
        raise JournalNotFound(f"правки участника №{int(edit_id)} нет")
    applied = (edit["details"] or {}).get("applied_action_id")
    if edit["status"] == APPROVED and applied:
        done = feedback_undo.undo(int(applied), author=author, user_id=user_id)
        if done["failed"]:
            raise JournalRefused(f"отменилось не всё: {done['failed']}")
    if edit["status"] not in (APPROVED, DISMISSED) or not participant_edits_store.wait_again(
            edit_id, before=edit["status"], author=author, user_id=user_id):
        raise JournalRefused(f"брать назад нечего: правка {STATUS_LABELS.get(edit['status'], edit['status'])}")
    return {"status": PENDING}


def _apply(edit: dict[str, Any], *, author: str | None, user_id: int | None) -> dict[str, Any]:
    """Правка как отметка администратора: оценка (если правка от неё), тексты, «Дубль» и атрибуты правки. Рекомендации
    участника в действие не идут: агент ОС переносит атрибуты только из отметок администратора. «Не тот блок», когда
    карточка уже в той витрине, куда правка её переносит, не переключает её обратно."""
    event_id = int(edit["event_ids"][0])
    mark_row = feedback_marks_store.mark_rows([event_id]).get(event_id) or {}
    by_field = {item["field"]: item for item in (edit["details"] or {}).get("items") or []}
    target = (by_field.get("signal_category") or {}).get("to")
    if target is not None:
        card = feedback_store.review_cards([int(edit["signal_id"])]).get(int(edit["signal_id"])) or {}
        if card.get("signal_category") == target:
            by_field.pop("signal_category")
    mark = {
        "verdict": mark_row.get("verdict") if VERDICT_FIELDS & set(by_field) else None,
        "reason": str(mark_row.get("reason") or "").strip(), "comment": "",
        "corrected_title": (by_field.get("title") or {}).get("text") or "",
        "corrected_thesis": (by_field.get("summary") or {}).get("text") or "",
        "duplicate_of": (by_field.get("duplicate_of") or {}).get("named"),
        "attributes": {field: str(item.get("raw") or "") for field, item in by_field.items()
                       if field in feedback_attributes.ATTRIBUTES},
    }
    origin = {"edit_id": int(edit["id"]), "author": mark_row.get("author_name")}
    outcome = feedback_marks.apply(event_id, int(edit["signal_id"]), mark, author=author, user_id=user_id,
                                   parent_id=int(edit["id"]), origin=origin)
    if outcome.get("action_id"):
        participant_edits_store.attach_applied(int(edit["id"]), int(outcome["action_id"]))
    return outcome
