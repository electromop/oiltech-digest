"""Изменения карточки контура ОС (#189, спека #187; ОС v2): как система записывает действие по отметке
администратора и как отменяет его и прежние применённые предложения из журнала ОС.

Каждое применённое изменение оставляет запись (change) в действии журнала: что поменяно и каким было до него. По ней
отмена возвращает прежнее состояние: правку заголовка и сути (запись журнала отметок больше не ложится на карточку:
снова текст модели или прежняя правка), категорию и баллы карточки («Не тот блок»), склейку (снимается, прежняя группа
восстанавливается, пишется пара «не одно событие» для «Дедупа»), решение «Отбора» («Убрано людьми»: «Вернуть»), поле
карточки (прежнее значение и прежняя отметка, кто его поставил), баллы пересчёта по «Оценка завышена». Отмена не трогает
то, что после действия поменял кто-то ещё: тогда она отказывает с причиной. Изменение словами: feedback_describe.

ВНИМАНИЕ про тесты: соединение: `connection.get_connection()` атрибутом модуля: изоляция тестов держится на подмене
этого атрибута.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Json

from oiltech_digest import feedback_describe
from oiltech_digest.db import connection, feedback_store, repository, signal_scores_store
from oiltech_digest.db.repository import CARD_SET_BY_HUMAN, refresh_platform_decisions


@dataclass(frozen=True)
class Field:
    """Поле карточки контура ОС: подпись, агент, чьё это поле, вид значения, колонки сигнала (первая: ключ
    card_set_by), колонки, которые пишутся вместе с ними (extra), и справочник."""
    label: str
    agent: str
    kind: str  # text, theme, choice, date, countries, companies, relevance, category, duplicate, removal, scores
    columns: tuple[str, ...] = ()
    dictionary: str | None = None
    extra: tuple[str, ...] = ()


FIELDS: dict[str, Field] = {
    "title": Field("Заголовок", "summary", "text"),
    "summary": Field("Суть", "summary", "text"),
    "theme": Field("Тема", "card", "theme", ("theme",)),
    "event_type": Field("Тип события", "card", "choice", ("event_type",), "event_type"),
    "technology_maturity": Field("Стадия (зрелость)", "card", "choice", ("technology_maturity",), "maturity"),
    # Дата, которую назвал человек, известна как дата события: источник «из текста» (её читает «Свежесть»).
    "event_date": Field("Дата события", "card", "date", ("event_date", "event_date_precision"),
                        extra=("event_date_source",)),
    "event_countries": Field("Страны события", "card", "countries", ("event_countries",)),
    "region": Field("Регион", "card", "choice", ("region",), "region"),
    "technology_class": Field("Класс технологии", "card", "choice", ("technology_class",), "technology_class"),
    "participants": Field("Компании-участники", "card", "companies", ("participants_json",)),
    "oilfield_relevance": Field("Связь с нефтесервисом", "otbor", "relevance", ("oilfield_relevance",)),
    "signal_category": Field("Категория (витрина)", "otbor", "category"),
    "duplicate_of": Field("Дубль карточки", "dedup", "duplicate"),
    "removed": Field("Убрать в «Убрано людьми»", "otbor", "removal"),
    "scores": Field("Баллы", "scores", "scores"),
}
CARD_KINDS = frozenset({"theme", "choice", "date", "countries", "companies", "relevance"})
CATEGORY_RU = feedback_describe.CATEGORY_RU
SCORE_COLUMNS = ("score", "score_profile", "score_items_json", "criteria_snapshot", "score_band", "scores_recipe",
                 "scores_stale_since")
_JSON_COLUMNS = frozenset({"participants_json", "score_items_json", "criteria_snapshot", "scores_recipe"})

class ChangeRefused(Exception):
    """Изменение не применено или не отменено: причина словами для журнала и ответа администратору."""


# --- Действия по отметке администратора ----------------------------------------------------------


def correction_change(event_id: int, *, title: bool, summary: bool) -> dict[str, Any]:
    """Правка заголовка и сути: уже лежит в журнале отметок, отмена её гасит."""
    return {"field": "correction", "event_id": int(event_id), "title": bool(title), "summary": bool(summary)}


def category_snapshot(signal_id: int) -> dict[str, Any] | None:
    """Категория, отметка, кто её поставил, и баллы карточки до «Не того блока»: их вернёт отмена."""
    with connection.get_connection() as conn:
        row = conn.cursor(row_factory=dict_row).execute(
            f"SELECT signal_category, card_set_by, {', '.join(SCORE_COLUMNS)} FROM signals WHERE id = %s",
            (int(signal_id),)).fetchone()
    if row is None:
        return None
    return _jsonable({"signal_category": row["signal_category"],
                      "set_by": (row["card_set_by"] or {}).get("signal_category"),
                      **{column: row[column] for column in SCORE_COLUMNS}})


def category_change(before: dict[str, Any] | None, category: str) -> dict[str, Any]:
    return {"field": "signal_category", "before": before, "after": category}


def scores_snapshot(signal_id: int) -> dict[str, Any] | None:
    """Баллы карточки до пересчёта по «Оценка завышена»: их вернёт отмена."""
    with connection.get_connection() as conn:
        row = conn.cursor(row_factory=dict_row).execute(
            f"SELECT {', '.join(SCORE_COLUMNS)} FROM signals WHERE id = %s", (int(signal_id),)).fetchone()
    return _jsonable(dict(row)) if row is not None else None


def scores_change(before: dict[str, Any], values: dict[str, Any]) -> dict[str, Any]:
    """Пересчёт баллов: прежние баллы целиком (их вернёт отмена) и новые итог и ступень, как они легли (итога нет: 0)."""
    score = values.get("score")
    return {"field": "scores", "before": before,
            "after": {"score": _jsonable(score) if score is not None else 0,
                      "score_band": values.get("score_band", values.get("band"))}}


def merge_children(signal_id: int) -> list[int]:
    """Карточки, склеенные с этой до её склейки: склейка уводит их к корню группы, отмена возвращает."""
    with connection.get_connection() as conn:
        rows = conn.execute("SELECT id FROM signals WHERE merged_into_signal_id = %s ORDER BY id",
                            (int(signal_id),)).fetchall()
    return [int(row[0]) for row in rows]


def removal_change(cause: str | None = None) -> dict[str, Any]:
    return {"field": "removed", **({"cause": cause} if cause else {})}


# --- Поле карточки ------------------------------------------------------------------------------


def apply_card_field(signal_id: int, field: str, value: dict[str, Any], *, step: str) -> dict[str, Any]:
    """Значение поля карточки с отметкой «поставил человек»: агент его больше не перезапишет. value: колонки поля (и
    те, что пишутся вместе с ними); step: строка «Хода решения»."""
    spec = FIELDS[field]
    allowed = (*spec.columns, *spec.extra)
    columns = [column for column in allowed if column in value]
    if not columns or any(column not in allowed for column in value):
        raise ChangeRefused(f"поле «{spec.label}»: значение не по форме")
    with connection.get_connection() as conn:
        row = conn.cursor(row_factory=dict_row).execute(
            f"SELECT card_set_by, {', '.join(columns)} FROM signals WHERE id = %s FOR UPDATE",
            (int(signal_id),)).fetchone()
        if row is None:
            raise ChangeRefused(f"карточки №{int(signal_id)} нет")
        set_by = dict(row["card_set_by"] or {})
        before = {"columns": _jsonable({column: row[column] for column in columns}), "set_by": set_by.get(field)}
        set_by[field] = CARD_SET_BY_HUMAN
        log = {"stage": "Человек", "text": step}
        conn.execute(
            f"UPDATE signals SET {', '.join(f'{column} = %s' for column in columns)}, card_set_by = %s,"
            " decision_log = COALESCE(decision_log, '[]'::jsonb) || %s::jsonb, updated_at = now() WHERE id = %s",
            (*(_db_value(column, value[column]) for column in columns), Json(set_by), Json([log]), int(signal_id)))
        conn.commit()
    return {"field": field, "before": before, "after": {"columns": _jsonable({column: value[column]
                                                                              for column in columns})}}


# --- Отмена --------------------------------------------------------------------------------------


def undo_problem(signal_id: int, change: dict[str, Any]) -> str | None:
    """Почему изменение не отменить сейчас; None: можно."""
    field = change.get("field")
    with connection.get_connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        if field in ("correction", "title", "summary"):
            row = cur.execute("SELECT correction_undone_at FROM signal_feedback_events WHERE id = %s",
                              (int(change["event_id"]),)).fetchone()
            if not row or row["correction_undone_at"] is not None:
                return "правка уже отменена"
            # Карточку выпуска закрытого месяца не меняет ни один путь, и отмена правки текста тоже: закрытый
            # выпуск только на просмотр.
            return closed_issue_problem(signal_id)
        # Склейка: смотрим ту карточку, что стала дублем (у склейки к раньше поступившей это бывает не карточка
        # отметки).
        target = int(change.get("merged") or signal_id) if field == "duplicate_of" else int(signal_id)
        row = cur.execute("SELECT * FROM signals WHERE id = %s", (target,)).fetchone()
    if row is None:
        return f"карточки №{target} нет"
    if field == "duplicate_of":
        # Разделить карточки, одна из которых в закрытом выпуске, значит поменять его: отказ, как и у самой склейки.
        problem = closed_issue_problem(int(change.get("root") or signal_id)) or closed_issue_problem(target)
        if problem:
            return problem
    spec = FIELDS.get(str(field))
    if field in ("signal_category", "scores") or (spec is not None and spec.kind in CARD_KINDS):
        problem = closed_issue_problem(signal_id)
        if problem:
            return problem
    if field == "signal_category":
        return None if row["signal_category"] == change.get("after") else "категорию с тех пор сменили"
    if field == "duplicate_of":
        return None if row["merged_into_signal_id"] == change.get("root") else "склейку с тех пор сняли или изменили"
    if field == "removed":
        return None if row["human_removal"] is not None else "карточку уже вернули из «Убрано людьми»"
    if field == "scores":
        return None if _same_score(row, change) else "баллы с тех пор пересчитали"
    if field == "returned":
        from oiltech_digest.db import human_return

        return human_return.undo_problem(signal_id, row, change)
    if spec is None or spec.kind not in CARD_KINDS:
        return "неизвестное изменение"
    return _field_changed(row, change)


def _same_score(row: dict[str, Any], change: dict[str, Any]) -> bool:
    """Балл тот же, что записало изменение. Ступень не сверяем: у того же балла её меняет и сдвиг границ."""
    return _jsonable(row["score"]) == (change.get("after") or {}).get("score")


def _recorded_columns(change: dict[str, Any]) -> list[str]:
    """Колонки, которые изменение записало: по записи (у изменений до ОС v2 без источника даты), иначе по полю."""
    after = (change.get("after") or {}).get("columns") or {}
    return list(after) or list(FIELDS[change["field"]].columns)


def _field_changed(row: dict[str, Any], change: dict[str, Any]) -> str | None:
    """Поле карточки после изменения поменял кто-то ещё: отмена его не трогает."""
    spec = FIELDS[change["field"]]
    after = (change.get("after") or {}).get("columns") or {}
    if _jsonable({column: row[column] for column in _recorded_columns(change)}) != after:
        return f"поле «{spec.label}» с тех пор поменяли"
    return None


def closed_issue_problem(signal_id: int) -> str | None:
    """Карточка в выпуске закрытого месяца: её поля, которые выпуск берёт живыми, не меняются (только просмотр)."""
    from oiltech_digest import feed_window

    if not repository.signal_selected_for_digest(signal_id):
        return None
    try:
        month = repository.signal_issue_month(signal_id)
    except KeyError:
        return f"карточки №{int(signal_id)} нет"
    if month and not feed_window.current().is_open(month):
        return "карточка в выпуске закрытого месяца: закрытый выпуск только на просмотр"
    return None


def undo_change(signal_id: int, change: dict[str, Any], *, author: str | None, action_id: int | None) -> None:
    """Вернуть прежнее состояние по записи изменения. ChangeRefused: не отменено (причина)."""
    problem = undo_problem(signal_id, change)
    if problem:
        raise ChangeRefused(problem)
    field = change["field"]
    if field in ("correction", "title", "summary"):
        with connection.get_connection() as conn:
            conn.execute("UPDATE signal_feedback_events SET correction_undone_at = now() WHERE id = %s"
                         " AND correction_undone_at IS NULL", (int(change["event_id"]),))
            conn.commit()
        return
    if field in ("signal_category", "scores"):
        _undo_scores(signal_id, change, author=author)
        return
    if field == "duplicate_of":
        _undo_merge(int(change.get("merged") or signal_id), change, author=author, action_id=action_id)
        return
    if field == "removed":
        from oiltech_digest.db import removed_by_people

        if removed_by_people.restore(signal_id, author=author) != removed_by_people.RESTORED:
            raise ChangeRefused("карточку уже вернули из «Убрано людьми»")
        return
    if field == "returned":
        from oiltech_digest.db import human_return

        problem = human_return.undo_return(signal_id, change, author=author)
        if problem:
            raise ChangeRefused(problem)
        return
    _undo_card_field(signal_id, change, author=author)


# --- Применить снова -----------------------------------------------------------------------------


def redoable(change: dict[str, Any]) -> bool:
    """Отменённое изменение можно применить снова: правка текста, поле карточки, уборка из лент. Категорию, склейку и
    баллы отметка пересчитывала моделью или меняла с другими карточками: для них нужна новая отметка."""
    spec = FIELDS.get(str(change.get("field")))
    return change.get("field") in ("correction", "removed") or (spec is not None and spec.kind in CARD_KINDS | {"text"})


def redo_change(signal_id: int, change: dict[str, Any], *, reason: str | None, author: str | None) -> None:
    """Вернуть на карточку отменённое изменение, если её с тех пор не меняли. Оно уже на карточке (прошлая попытка
    оборвалась до записи в журнал): менять нечего, это не отказ. reason: обоснование отметки, для записи уборки.
    ChangeRefused: не применено (причина)."""
    if not redoable(change):
        raise ChangeRefused("применить снова нельзя: оставьте на карточке новую отметку")
    problem = closed_issue_problem(signal_id)
    if problem:
        raise ChangeRefused(problem)
    field = change["field"]
    if field in ("correction", "title", "summary"):
        _redo_text(int(change["event_id"]))
    elif field == "removed":
        from oiltech_digest.db import removed_by_people

        problem = removed_by_people.remove(signal_id, author=author, reason=reason or "", cause=change.get("cause"))
        if problem and problem != removed_by_people.ALREADY:
            raise ChangeRefused(problem)
    else:
        # Обратное изменение: отменить возврат к прежнему значению значит поставить новое.
        back = {"field": field, "before": {"columns": change["after"]["columns"], "set_by": CARD_SET_BY_HUMAN},
                "after": {"columns": change["before"]["columns"]}}
        _undo_card_field(signal_id, back, author=author, step="Снова применено", may_be_done=True)


def _redo_text(event_id: int) -> None:
    """Правка заголовка и сути снова ложится на карточку. На карточке видна последняя правка поля: есть более поздняя,
    прежняя осталась бы под ней, поэтому отказ."""
    # Поле есть и в этой правке, и в более поздней действующей.
    newer = """btrim(COALESCE(e.{0}, '')) <> '' AND EXISTS (
        SELECT 1 FROM signal_feedback_events n WHERE n.signal_id = e.signal_id AND n.id > e.id AND n.applied
        AND NOT n.text_fit AND n.correction_undone_at IS NULL AND btrim(COALESCE(n.{0}, '')) <> '')"""
    with connection.get_connection() as conn:
        row = conn.execute(f"SELECT {newer.format('corrected_title')}, {newer.format('corrected_thesis')}"
                           " FROM signal_feedback_events e WHERE e.id = %s FOR UPDATE OF e", (event_id,)).fetchone()
        if row is None:
            raise ChangeRefused("отметки с этой правкой нет")
        changed = [name for name, found in zip(("заголовок", "суть"), row) if found]
        if changed:
            raise ChangeRefused(" и ".join(changed) + " с тех пор поменяли")
        conn.execute("UPDATE signal_feedback_events SET correction_undone_at = NULL WHERE id = %s", (event_id,))
        conn.commit()


def _undo_card_field(signal_id: int, change: dict[str, Any], *, author: str | None, step: str = "Отмена",
                     may_be_done: bool = False) -> None:
    """Прежнее значение поля и прежняя отметка, кто его поставил. may_be_done: это значение уже на карточке, и это не
    отказ."""
    spec = FIELDS[change["field"]]
    before = change.get("before") or {}
    columns = before.get("columns") or {}
    recorded = _recorded_columns(change)
    with connection.get_connection() as conn:
        row = conn.cursor(row_factory=dict_row).execute(
            f"SELECT card_set_by, {', '.join(recorded)} FROM signals WHERE id = %s FOR UPDATE",
            (int(signal_id),)).fetchone()
        # Проверка под замком: между проверкой журнала и записью поле мог поменять кто-то ещё.
        problem = f"карточки №{int(signal_id)} нет" if row is None else _field_changed(row, change)
        done = row is not None and may_be_done and _jsonable({column: row[column] for column in recorded}) == columns
        if problem and not done:
            raise ChangeRefused(problem)
        set_by = dict(row["card_set_by"] or {})
        _restore_set_by(set_by, change["field"], before.get("set_by"))
        log = {"stage": "Человек", "text": f"{step} из журнала ОС ({author or 'без имени'}): {spec.label.lower()}"
                                           + (" как было" if step == "Отмена" else "")}
        conn.execute(
            f"UPDATE signals SET {', '.join(f'{column} = %s' for column in recorded)}, card_set_by = %s,"
            " decision_log = COALESCE(decision_log, '[]'::jsonb) || %s::jsonb, updated_at = now() WHERE id = %s",
            (*(_db_value(column, columns.get(column)) for column in recorded), Json(set_by), Json([log]),
             int(signal_id)))
        conn.commit()


def _undo_scores(signal_id: int, change: dict[str, Any], *, author: str | None) -> None:
    """«Не тот блок»: прежние категория и баллы; пересчёт по «Оценка завышена»: прежние баллы."""
    before = change.get("before") or {}
    category = change["field"] == "signal_category"
    with connection.get_connection() as conn:
        row = conn.cursor(row_factory=dict_row).execute(
            "SELECT signal_category, card_set_by, score FROM signals WHERE id = %s FOR UPDATE",
            (int(signal_id),)).fetchone()
        if row is None or (category and row["signal_category"] != change.get("after")):
            raise ChangeRefused("категорию с тех пор сменили")
        if not category and not _same_score(row, change):
            raise ChangeRefused("баллы с тех пор пересчитали")
        set_by = dict(row["card_set_by"] or {})
        values = {column: before.get(column) for column in SCORE_COLUMNS}
        if values["score"] is None:
            values["score"] = 0
        assignments = ", ".join(f"{column} = %s" for column in SCORE_COLUMNS)
        if category:
            _restore_set_by(set_by, "signal_category", before.get("set_by"))
            text = "Отмена «Не того блока» из журнала ОС ({}): прежняя категория и баллы"
            sql = f"signal_category = %s, card_set_by = %s, {assignments}"
            params: tuple = (before.get("signal_category"), Json(set_by))
        else:
            text = "Отмена пересчёта по «Оценка завышена» из журнала ОС ({}): прежние баллы"
            sql, params = assignments, ()
        step = {"stage": "Человек", "text": text.format(author or "без имени")}
        conn.execute(
            f"UPDATE signals SET {sql}, decision_log = COALESCE(decision_log, '[]'::jsonb) || %s::jsonb,"
            " updated_at = now() WHERE id = %s",
            (*params, *(_db_value(column, values[column]) for column in SCORE_COLUMNS), Json([step]), int(signal_id)))
        # Прежняя ступень могла быть по прежним границам.
        signal_scores_store.refresh_bands([int(signal_id)], conn=conn, apply=True)
        refresh_platform_decisions([int(signal_id)], conn=conn)
        conn.commit()


def _undo_merge(merged: int, change: dict[str, Any], *, author: str | None, action_id: int | None) -> None:
    root = int(change["root"])
    with connection.get_connection() as conn:
        step = {"stage": "Человек", "text": f"Отмена склейки из журнала ОС ({author or 'без имени'}): не одно событие "
                                            f"с №{root}"}
        updated = conn.execute(
            "UPDATE signals SET merged_into_signal_id = NULL, merge_reason = NULL,"
            " decision_log = COALESCE(decision_log, '[]'::jsonb) || %s::jsonb, updated_at = now()"
            " WHERE id = %s AND merged_into_signal_id = %s", (Json([step]), int(merged), root)).rowcount
        if not updated:
            conn.rollback()
            raise ChangeRefused("склейку с тех пор сняли или изменили")
        children = [int(one) for one in change.get("children") or []]
        if children:
            conn.execute("UPDATE signals SET merged_into_signal_id = %s, updated_at = now()"
                         " WHERE id = ANY(%s) AND merged_into_signal_id = %s", (int(merged), children, root))
        # Публикаций у обеих стало по-другому: число и «Решение платформы» в той же транзакции (#132).
        conn.execute(f"UPDATE signals s SET evidence_count = {repository.signal_publication_count_sql('s')},"
                     " updated_at = now() WHERE s.id = ANY(%s)", ([int(merged), root],))
        refresh_platform_decisions([int(merged), root], conn=conn)
        feedback_store.write_pair(merged, root, same_event=False, source="undo_merge", action_id=action_id,
                                  author=author, conn=conn)
        conn.commit()


# --- Значения ------------------------------------------------------------------------------------


def _restore_set_by(set_by: dict[str, Any], key: str, previous: Any) -> None:
    if previous:
        set_by[key] = previous
    else:
        set_by.pop(key, None)


def _db_value(column: str, value: Any) -> Any:
    if column in _JSON_COLUMNS:
        return Json(value) if value is not None else None
    if column == "event_date" and isinstance(value, str) and value:
        return date.fromisoformat(value[:10])
    if column == "scores_stale_since" and isinstance(value, str) and value:
        return datetime.fromisoformat(value)
    return value


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if value.__class__.__name__ == "Decimal":
        return float(value)
    return value
