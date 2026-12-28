"""Вкладка «Предложено пользователями» журнала ОС (ОС v2): правки участников, которые ждут решения администратора, и
решённые.

Строка: заголовок карточки, кто (роль и имя участника) и когда, витрина; одна строка итога: что правка предлагает рядом
с тем, что на карточке сейчас («Регион: Россия → Европа», «Пересчитать баллы: оценка завышена (сейчас 81, сильный)»),
у решённой: что вышло («Принято: Убрано (шум)»); у поля пометка «поле уже менял администратор», если после отметки
участника администратор менял это поле (своей отметкой, принятой правкой, согласованным улучшением, отменой,
«Вернуть»). Обоснование и рекомендации свёрнуты. Статус: ждёт администратора, принято, отклонено, устарело. Кнопки
«Принять» и «Отклонить» только у ждущей и только администратору. Путь (предложено, решение, итог) только где шагов
больше двух.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from oiltech_digest import feedback_attributes, feedback_describe, feedback_journal_applied
from oiltech_digest.db import feedback_store, participant_edits_store
from oiltech_digest.db.feedback_store import APPROVED, DECISION, DISMISSED, IMMEDIATE, PARTICIPANT_EDIT, PENDING, STALE
from oiltech_digest.feedback_attributes import ATTRIBUTES
from oiltech_digest.feedback_changes import FIELDS
from oiltech_digest.participant_edits import STATUS_LABELS
from oiltech_digest.signal_scoring import BAND_LABELS

_TEXT_PREVIEW = 120
_RESULT_ITEMS = 2


def entries(*, is_admin: bool, since: datetime | None, until: datetime | None, showcase: str | None,
            agent: str | None, signal_id: int | None, q: str | None, status: str | None, author: str | None,
            limit: int, offset: int) -> list[dict[str, Any]]:
    rows = participant_edits_store.rows(since=since, until=until, showcase=showcase, agent=agent, signal_id=signal_id,
                                        q=q, status=status, author=author, limit=limit, offset=offset)
    return _built(rows, is_admin=is_admin)


def by_ids(edit_ids: list[int], *, is_admin: bool) -> list[dict[str, Any]]:
    """Правки по номерам: что предлагает каждая рядом с тем, что на карточке сейчас."""
    return _built(participant_edits_store.by_ids(edit_ids), is_admin=is_admin)


def _built(rows: list[dict[str, Any]], *, is_admin: bool) -> list[dict[str, Any]]:
    waiting = [row for row in rows if row["status"] == PENDING]
    cards = feedback_store.review_cards([row["signal_id"] for row in waiting if row["signal_id"]])
    touched = admin_touched(waiting)
    steps = feedback_store.children([row["id"] for row in rows])
    ctx = feedback_attributes.context() if any(_has_attributes(row) for row in waiting) else {}
    return [entry(row, card=cards.get(int(row["signal_id"] or 0)), touched=touched.get(int(row["id"]), set()),
                  steps=steps.get(int(row["id"]), []), ctx=ctx, is_admin=is_admin) for row in rows]


def entry(row: dict[str, Any], *, card: dict[str, Any] | None, touched: set[str], steps: list[dict[str, Any]],
          ctx: dict[str, Any], is_admin: bool) -> dict[str, Any]:
    details = row["details"] or {}
    status = row["status"]
    items = [_item(item, card if status == PENDING else None, ctx, touched) for item in details.get("items") or []]
    # Решение могли взять назад и принять снова: действует последнее.
    applied = next((step for step in reversed(steps) if step["kind"] == IMMEDIATE), None) if status == APPROVED else None
    decision = next((step for step in reversed(steps) if step["kind"] == DECISION), None)
    return {
        "key": f"action:{row['id']}", "kind": PARTICIPANT_EDIT, "tab": "proposed", "id": int(row["id"]),
        "at": feedback_journal_applied.iso(row["created_at"]), "author": row["author_name"],
        "role": row.get("author_role"), "role_label": feedback_describe.role_label(row.get("author_role") or "user"),
        "signal_id": row["signal_id"], "signal_title": row["signal_title"], "showcase": row["showcase"],
        "agents": list(row["agents"] or []), "event_id": row.get("mark_id"), "verdict": row.get("verdict"),
        "status": status, "status_label": STATUS_LABELS.get(status, status),
        "result": _result(status, items, applied, details), "changes": items,
        "refused": list(details.get("refused") or []), "details": feedback_journal_applied.mark_texts(row),
        "path": _path(row, decision, applied), "action_id": int(applied["id"]) if applied else None,
        "can_decide": is_admin and status == PENDING,
        "can_undo": is_admin and (status == DISMISSED or status == APPROVED and _undoable(applied)),
    }


def _undoable(applied: dict[str, Any] | None) -> bool:
    """Принятую правку можно взять назад: на карточку ничего не легло (уже было так) или легшее ещё действует. Пока текст
    или баллы у модели, отменять нечего."""
    return applied is None or feedback_journal_applied.outcome(applied)[0] == "applied"


def _item(item: dict[str, Any], card: dict[str, Any] | None, ctx: dict[str, Any],
          touched: set[str]) -> dict[str, Any]:
    """Поле правки словами: что предлагает и, у ждущей, что на карточке сейчас; пометка «поле уже менял
    администратор»."""
    field = str(item["field"])
    spec = FIELDS[field]
    shown = {"field": field, "label": spec.label, "admin_changed": field in touched}
    if field in ("title", "summary"):
        text = str(item.get("text") or "")
        current = None if card is None else ((card.get("title_ru") or card.get("title")) if field == "title"
                                             else card.get("summary"))
        return {**shown, "shown": text, "previous": current, "text": f"{spec.label}: {_cut(text)}"}
    if field in ATTRIBUTES:
        return {**shown, **_attribute(field, str(item.get("raw") or ""), card, ctx)}
    return {**shown, **_action(field, item, card or {})}


def _action(field: str, item: dict[str, Any], card: dict[str, Any]) -> dict[str, Any]:
    """Уборка, категория, склейка, пересчёт: что правка предлагает и, у ждущей (card не пуст), что сейчас."""
    if field == "removed":
        cause = feedback_describe.REMOVAL_CAUSE_RU.get(item.get("cause") or "")
        text = f"Убрать ({cause})" if cause else "Убрать в «Убрано людьми»"
        gone = bool(card.get("human_removal"))
        return {"previous": "в «Убрано людьми»" if gone else ("в витрине" if card else None),
                "text": text + (" (уже в «Убрано людьми»)" if gone else "")}
    if field == "signal_category":
        target, current = item.get("to"), card.get("signal_category")
        if not target:
            return {"text": "Не тот блок: сменить категорию"}
        after = feedback_describe.CATEGORY_RU.get(target, target)
        if current == target:
            return {"previous": after, "shown": after, "text": f"Категория: {after} (на карточке уже так)"}
        if not card:
            return {"shown": after, "text": f"Категория: {after}"}
        before = feedback_describe.CATEGORY_RU.get(current or "", current or "без категории")
        return {"previous": before, "shown": after, "text": f"Категория: {before} → {after}"}
    if field == "duplicate_of":
        root = card.get("merged_into_signal_id")
        return {"previous": f"склеена с №{root}" if root else ("своя карточка" if card else None),
                "text": f"Склеить с №{int(item['named'])}" + (f" (карточка уже склеена с №{root})" if root else "")}
    band = BAND_LABELS.get(card.get("score_band") or "")
    now = f"{feedback_describe.score_text(card.get('score'))}, {band}" if band else None
    return {"previous": now, "text": "Пересчитать баллы: оценка завышена" + (f" (сейчас {now})" if now else "")}


def _attribute(field: str, raw: str, card: dict[str, Any] | None, ctx: dict[str, Any]) -> dict[str, Any]:
    """Атрибут правки: «Регион: Россия → Европа» у ждущей (значение по справочнику против нынешнего на карточке),
    иначе значение, как его записал участник."""
    label = FIELDS[field].label
    if card is None:
        return {"shown": raw, "text": f"{label}: {raw}"}
    value, problem = feedback_attributes.parse(field, raw, card, ctx)
    before = {column: card.get(column) for column in (*FIELDS[field].columns, "event_date_precision")}
    previous = feedback_describe.display_value(field, before)
    if problem == feedback_attributes.SAME:
        return {"shown": previous, "previous": previous, "text": f"{label}: {previous} (на карточке уже так)"}
    if problem:
        return {"shown": raw, "previous": previous, "text": f"{label}: {raw} (не применится: {problem})"}
    after = feedback_describe.display_value(field, value)
    return {"shown": after, "previous": previous, "text": f"{label}: {previous} → {after}"}


def _result(status: str, items: list[dict[str, Any]], applied: dict[str, Any] | None,
            details: dict[str, Any]) -> str:
    """Одна строка итога: что предлагает (два первых поля и сколько ещё); у принятой: что вышло на карточке."""
    texts = [one["text"] for one in items]
    proposed = "; ".join(texts[:_RESULT_ITEMS]) + (f" и ещё {len(texts) - _RESULT_ITEMS}"
                                                    if len(texts) > _RESULT_ITEMS else "")
    if status == APPROVED:
        if applied is None:
            return "Принято: на карточке уже так, менять нечего"
        state, line = feedback_journal_applied.outcome(applied)
        if state in ("pending", "refused"):
            return "Принято, " + line[:1].lower() + line[1:]
        return ("Принято, затем отменено: " if state == "undone" else "Принято: ") + line
    if status == DISMISSED:
        return f"Отклонено, карточка без изменений: {proposed}"
    if status == STALE:
        return f"Устарело: {details.get('stale_reason') or 'без решения'}"
    return proposed


def _path(row: dict[str, Any], decision: dict[str, Any] | None, applied: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Путь правки: предложено, решение администратора, итог; показывается, где шагов больше двух."""
    path = [_step(f"Предложено отметкой участника №{row.get('mark_id')}", row["created_at"], row["author_name"])]
    if decision is not None:
        path.append(_step(STATUS_LABELS.get(decision["status"], decision["status"]).capitalize() + " администратором",
                          decision["created_at"], decision["author"]))
    if applied is not None:
        path.append(_step("Итог: " + feedback_journal_applied.outcome(applied)[1], applied["created_at"], None))
    return path if len(path) > 2 else []


def admin_touched(rows: list[dict[str, Any]]) -> dict[int, set[str]]:
    """Поля, которые администратор менял после отметки участника, по правкам: изменения, отмены и ждущие модели части
    строк «сразу», применения улучшений."""
    found: dict[int, set[str]] = {int(row["id"]): set() for row in rows}
    if not rows:
        return found
    since = min(row["mark_at"] or row["created_at"] for row in rows)
    actions = participant_edits_store.admin_actions_after([row["signal_id"] for row in rows if row["signal_id"]], since)
    for row in rows:
        moment = row["mark_at"] or row["created_at"]
        for action in actions:
            if action["signal_id"] == row["signal_id"] and action["created_at"] > moment:
                found[int(row["id"])] |= feedback_journal_applied.touched_fields(action["details"] or {})
    return found


def _has_attributes(row: dict[str, Any]) -> bool:
    return any(item.get("field") in ATTRIBUTES for item in (row["details"] or {}).get("items") or [])


def _cut(text: str) -> str:
    plain = " ".join(text.split())
    return plain if len(plain) <= _TEXT_PREVIEW else plain[:_TEXT_PREVIEW - 1].rstrip() + "…"


def _step(label: str, at: Any, author: str | None) -> dict[str, Any]:
    return {"label": label, "at": feedback_journal_applied.iso(at), "author": author}
