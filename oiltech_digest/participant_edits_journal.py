"""Вкладка «Предложено пользователями» журнала ОС (ОС v2): правки участников, которые ждут решения администратора, и
решённые.

Строка: заголовок карточки, кто (роль и имя участника) и когда, витрина; одна строка итога: что правка предлагает рядом
с тем, что на карточке сейчас («Регион: Россия → Европа», «Убрать (шум)»), у решённой: что вышло («Принято: Убрано
(шум)»); у поля пометка «поле уже менял администратор», если после отметки участника администратор менял это поле (своей
отметкой, принятой правкой, согласованным улучшением, отменой, «Вернуть»). Обоснование и рекомендации свёрнуты. Статус:
ждёт администратора, принято, отклонено, устарело. Кнопки «Принять» и «Отклонить» только у ждущей и только
администратору. Путь (предложено, решение, применено) только где шагов больше двух.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from oiltech_digest import feedback_attributes, feedback_describe, feedback_journal_applied
from oiltech_digest.db import feedback_store, participant_edits_store
from oiltech_digest.db.feedback_store import APPROVED, DECISION, DISMISSED, IMMEDIATE, PENDING, STALE
from oiltech_digest.participant_edits import KIND, STATUS_LABELS

_TEXT_PREVIEW = 120
_RESULT_ITEMS = 2


def entries(*, is_admin: bool, since: datetime | None, until: datetime | None, showcase: str | None,
            agent: str | None, signal_id: int | None, q: str | None, status: str | None, author: str | None,
            limit: int, offset: int) -> list[dict[str, Any]]:
    rows = participant_edits_store.rows(since=since, until=until, showcase=showcase, agent=agent, signal_id=signal_id,
                                        q=q, status=status, author=author, limit=limit, offset=offset)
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
    applied = next((step for step in steps if step["kind"] == IMMEDIATE), None)
    decision = next((step for step in steps if step["kind"] == DECISION), None)
    return {
        "key": f"action:{row['id']}", "kind": KIND, "tab": "proposed", "id": int(row["id"]),
        "at": _iso(row["created_at"]), "author": row["author_name"], "role": row.get("author_role"),
        "role_label": feedback_describe.role_label(row.get("author_role") or "user"), "signal_id": row["signal_id"],
        "signal_title": row["signal_title"], "showcase": row["showcase"], "agents": list(row["agents"] or []),
        "event_id": row.get("mark_id"), "verdict": row.get("verdict"), "status": status,
        "status_label": STATUS_LABELS.get(status, status), "result": _result(status, items, applied, details),
        "changes": items, "refused": list(details.get("refused") or []), "details": _details(row),
        "path": _path(row, decision, applied), "action_id": int(applied["id"]) if applied else None,
        "can_decide": is_admin and status == PENDING,
    }


def _item(item: dict[str, Any], card: dict[str, Any] | None, ctx: dict[str, Any],
          touched: set[str]) -> dict[str, Any]:
    """Поле правки словами: что предлагает и, у ждущей, что на карточке сейчас; пометка «поле уже менял
    администратор»."""
    from oiltech_digest.feedback_changes import FIELDS

    field = str(item["field"])
    spec = FIELDS[field]
    shown = {"field": field, "label": spec.label, "admin_changed": field in touched}
    if field == "removed":
        cause = feedback_describe.REMOVAL_CAUSE_RU.get(item.get("cause") or "")
        return {**shown, "text": f"Убрать ({cause})" if cause else "Убрать в «Убрано людьми»"}
    if field == "signal_category":
        current = (card or {}).get("signal_category")
        other = {"business": "technology", "technology": "business"}.get(current or "")
        if card is None or other is None:
            return {**shown, "text": "Не тот блок: сменить категорию"}
        return {**shown, "previous": feedback_describe.CATEGORY_RU[current], "shown": feedback_describe.CATEGORY_RU[other],
                "text": f"Категория: {feedback_describe.CATEGORY_RU[current]} → {feedback_describe.CATEGORY_RU[other]}"}
    if field == "duplicate_of":
        return {**shown, "text": f"Склеить с №{int(item['named'])}"}
    if field == "scores":
        return {**shown, "text": "Пересчитать баллы: оценка завышена"}
    if field in ("title", "summary"):
        text = str(item.get("text") or "")
        current = None if card is None else ((card.get("title_ru") or card.get("title")) if field == "title"
                                             else card.get("summary"))
        return {**shown, "shown": text, "previous": current, "text": f"{spec.label}: {_cut(text)}"}
    return {**shown, **_attribute(field, str(item.get("raw") or ""), card, ctx)}


def _attribute(field: str, raw: str, card: dict[str, Any] | None, ctx: dict[str, Any]) -> dict[str, Any]:
    """Атрибут правки: «Регион: Россия → Европа» у ждущей (значение по справочнику против нынешнего на карточке),
    иначе значение, как его записал участник."""
    from oiltech_digest.feedback_changes import FIELDS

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
        return "Принято" + _outcome(applied)
    if status == DISMISSED:
        return f"Отклонено, карточка без изменений: {proposed}"
    if status == STALE:
        return f"Устарело: {details.get('stale_reason') or 'без решения'}"
    return proposed


def _outcome(applied: dict[str, Any] | None) -> str:
    """Что вышло у принятой правки, по её строке «сразу»: легло, ждёт модели, не применено или отменено потом."""
    if applied is None:
        return ": на карточке уже так, менять нечего"
    details = applied["details"] or {}
    line = feedback_journal_applied.applied_line(applied)
    state = feedback_journal_applied.status_of(applied["status"], details.get("changes") or [],
                                               details.get("refused") or [], details.get("pending") or [])
    if state in ("pending", "refused"):
        return ", " + line[:1].lower() + line[1:]
    if state == "undone":
        return ", затем отменено: " + line
    return ": " + line


def _path(row: dict[str, Any], decision: dict[str, Any] | None, applied: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Путь правки: предложено, решение администратора, что применено; показывается, где шагов больше двух."""
    path = [_step(f"Предложено отметкой участника №{row.get('mark_id')}", row["created_at"], row["author_name"])]
    if decision is not None:
        path.append(_step(STATUS_LABELS.get(decision["status"], decision["status"]).capitalize() + " администратором",
                          decision["created_at"], decision["author"]))
    if applied is not None:
        path.append(_step("Итог: " + feedback_journal_applied.applied_line(applied), applied["created_at"], None))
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
                found[int(row["id"])] |= touched_fields(action["details"] or {})
    return found


def touched_fields(details: dict[str, Any]) -> set[str]:
    """Поля правки, которые задело действие журнала: изменения и отмены по полю, части, ждущие модели."""
    fields: set[str] = set()
    for change in [*(details.get("changes") or []), *(details.get("undone") or [])]:
        field = change.get("field")
        if field == "correction":
            fields |= {name for name in ("title", "summary") if change.get(name)}
        elif field == "returned":
            fields |= {"removed", "signal_category"}
        elif field:
            fields.add(str(field))
    for part in details.get("pending") or []:
        if part.get("part") == "fit":
            fields |= set(part.get("fields") or [])
        elif part.get("part") == "scores":
            fields.add("scores")
    if "signal_category" in fields:
        fields.add("scores")
    return fields


def _has_attributes(row: dict[str, Any]) -> bool:
    from oiltech_digest.feedback_attributes import ATTRIBUTES

    return any(item.get("field") in ATTRIBUTES for item in (row["details"] or {}).get("items") or [])


def _details(row: dict[str, Any]) -> dict[str, Any]:
    """Тексты отметки участника (на экране свёрнуты под «Обоснование и рекомендации»)."""
    return {key: row.get(key) for key in ("reason", "comment", "corrected_title", "corrected_thesis",
                                          "duplicate_of_signal_id", "attributes_json") if row.get(key)}


def _cut(text: str) -> str:
    plain = " ".join(text.split())
    return plain if len(plain) <= _TEXT_PREVIEW else plain[:_TEXT_PREVIEW - 1].rstrip() + "…"


def _step(label: str, at: Any, author: str | None) -> dict[str, Any]:
    return {"label": label, "at": _iso(at), "author": author}


def _iso(value: Any) -> str | None:
    return value.isoformat() if hasattr(value, "isoformat") else value
