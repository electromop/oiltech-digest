"""Разовая правка участника по прошлым отметкам (ОС v2).

Правки участников заводятся по отметке с выката; до него правки из отметок участников (текст, атрибуты, «Дубль»,
уборка) предлагал недельный срез, а со среза, который больше правок карточки не предлагает, они никуда не шли. Прошлые
отметки сами правками не становятся: по ним правки заводятся один раз по поимённому списку.

Список: отметки участников (учётка без прав администратора) с карточкой с момента since, по которым правки ещё нет и
которые не вошли ни в одно предложение разбора ОС, если отметка что-то поменяла бы, будь она отметкой администратора
(participant_edits.items_of; карточка выпуска закрытого месяца не в счёт). Сухой прогон по умолчанию: список, при
json_path и в файл; ничего не меняется. Применение (apply, только с файлом списка): правки заводятся по отметкам из
файла, которые и сейчас в списке; отметка, которой в файле нет, не берётся, даже если появилась. Модели не зовутся:
правка только ждёт решения администратора.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from oiltech_digest import feedback_changes, participant_edits
from oiltech_digest.db import feedback_store, participant_edits_store
from oiltech_digest.feed_window import MSK


def candidates(since: datetime) -> list[dict[str, Any]]:
    """Отметки участников, по которым завелась бы правка: номер, карточка, автор, время по Москве, поля правки."""
    found = []
    for row in participant_edits_store.marks_without_edit(since):
        signal_id = int(row["signal_id"])
        if feedback_changes.closed_issue_problem(signal_id):
            continue
        card = feedback_store.review_cards([signal_id]).get(signal_id)
        if card is None:
            continue
        mark = _mark(row)
        items, _refused = participant_edits.items_of(mark, card)
        if items:
            found.append({"event_id": int(row["id"]), "signal_id": signal_id, "author": row["author"],
                          "user_id": row["user_id"], "marked_at": row["created_at"].astimezone(MSK).isoformat(),
                          "fields": [item["field"] for item in items], "mark": mark})
    return found


def run(*, since: datetime, apply: bool, json_path: Path | None = None) -> dict[str, Any]:
    """Сухой прогон (список, при json_path и в файл) или правки по списку из файла. ValueError: применение без файла
    списка."""
    if apply and json_path is None:
        raise ValueError("правки заводятся только по файлу списка (--json) сухого прогона")
    found = candidates(since)
    listed = [{key: one[key] for key in ("event_id", "signal_id", "author", "marked_at", "fields")} for one in found]
    result: dict[str, Any] = {"apply": apply, "count": len(listed), "marks": listed, "created": [], "skipped": []}
    if not apply:
        if json_path is not None:
            json_path.write_text(json.dumps(listed, ensure_ascii=False, indent=2), encoding="utf-8")
        return result
    wanted = [int(one["event_id"]) for one in json.loads(json_path.read_text(encoding="utf-8"))]
    by_event = {one["event_id"]: one for one in found}
    for event_id in wanted:
        one = by_event.get(event_id)
        edit = None if one is None else participant_edits.record(event_id, one["signal_id"], one["mark"],
                                                                 author=one["author"], user_id=one["user_id"])
        if edit is None or edit.get("refused"):
            result["skipped"].append(event_id)
        else:
            result["created"].append({"event_id": event_id, "edit_id": edit["id"]})
    return result


def _mark(row: dict[str, Any]) -> dict[str, Any]:
    """Поля отметки так, как их принимает правка участника (как в форме ОС)."""
    return {"verdict": row["verdict"], "reason": row["reason"] or "", "comment": row["comment"] or "",
            "corrected_title": row["corrected_title"] or "", "corrected_thesis": row["corrected_thesis"] or "",
            "duplicate_of": row["duplicate_of_signal_id"], "attributes": row["attributes_json"] or {}}
