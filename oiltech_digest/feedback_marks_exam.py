"""Проверка моделей задач по отметке на эталоне (ОС v2): подгонка текста человека и перенос атрибутов агентом ОС.

Модели новых шагов выбираются проверкой до включения, цена прогона называется до запуска. Два
шага, как у прежних экзаменов: база на ядре, ключ модели там, где идёт прогон.
1. pack (ядро, только чтение): эталон с 13.11 в JSON без имён авторов. Подгонка: правки заголовка и сути
   администратора (текст человека и публикация). Атрибуты: согласованные изменения атрибутов из предложений разбора ОС
   (карточка до изменения, отметки основания, какие поле и значение легли).
2. run (где есть модель): по умолчанию сухой прогон: строки, вызовы и цена по моделям; с run: вызовы теми же функциями,
   что у воркера, и счёт теми же проверками кодом, что у ядра. Подгонка: доля прошедших проверку, близость к тексту
   человека, отказы. Атрибуты: точность и полнота по паре «поле и значение».
"""

from __future__ import annotations

import difflib
from datetime import datetime
from typing import Any

from oiltech_digest import config

FIT_MODELS = ("gpt-6-luna", "gpt-6.1-terra", "gpt-6-sol")
AGENT_MODELS = ("gpt-6.1-terra", "gpt-6-sol")
# Оценка цены до вызова: вход по знакам (около трёх знаков на токен), выход: ответ с рассуждением по уровню.
_CHARS_PER_TOKEN = 3
_OUTPUT = {"fit": 150, "agent": 200}
_REASONING_FACTOR = {"low": 2, "medium": 4, "high": 8}
_FIELDS = (("title", "corrected_title"), ("summary", "corrected_thesis"))


class ExamError(ValueError):
    """Проверку нельзя провести: пустой эталон, модель без цены, не та выгрузка."""


# --- Эталон (ядро, только чтение) ----------------------------------------------------------------


def build_pack(since: datetime) -> dict[str, Any]:
    from oiltech_digest import feedback_attributes

    ctx = feedback_attributes.context()
    return {"kind": "feedback_marks_exam", "since": since.isoformat(), "choices": ctx["choices"],
            "relevance": ctx["relevance"], "fit": _fit_rows(since), "agent": _agent_rows(since)}


def _fit_rows(since: datetime) -> list[dict[str, Any]]:
    from psycopg.rows import dict_row

    from oiltech_digest.db import connection, signal_card_store
    from oiltech_digest.signal_card_pack import publication_text

    with connection.get_connection() as conn:
        rows = conn.cursor(row_factory=dict_row).execute(
            "SELECT sfe.id, sfe.signal_id, sfe.corrected_title, sfe.corrected_thesis, s.title, s.title_ru, s.summary"
            " FROM signal_feedback_events sfe JOIN users u ON u.id = sfe.user_id AND u.role = 'admin'"
            " JOIN signals s ON s.id = sfe.signal_id WHERE sfe.event_type = 'comment_added' AND sfe.applied"
            " AND sfe.correction_undone_at IS NULL AND sfe.created_at >= %s"
            " AND (btrim(COALESCE(sfe.corrected_title, '')) <> '' OR btrim(COALESCE(sfe.corrected_thesis, '')) <> '')"
            " ORDER BY sfe.id", (since,)).fetchall()
    publications = {int(one["signal_id"]): one for one in signal_card_store.card_inputs([row["signal_id"] for row in rows])}
    found = []
    for row in rows:
        publication = publications.get(int(row["signal_id"])) or {}
        for field, column in _FIELDS:
            if (row[column] or "").strip():
                found.append({"id": f"{row['id']}:{field}", "field": field, "human": row[column].strip(),
                              "current": (row["title_ru"] or row["title"] or "") if field == "title"
                              else row["summary"] or "",
                              # Карточка целиком: из неё проверка берёт имена, как на ядре.
                              "card": {"title": row["title_ru"] or row["title"] or "", "summary": row["summary"] or ""},
                              "publication": {"title": publication_text(publication.get("title"))[:500],
                                              "text": publication_text(publication.get("text"))[:6000],
                                              "publisher": publication.get("publisher") or ""}})
    return found


def _agent_rows(since: datetime) -> list[dict[str, Any]]:
    from psycopg.rows import dict_row

    from oiltech_digest import feedback_changes, feedback_describe
    from oiltech_digest.db import connection, feedback_store
    from oiltech_digest.feedback_review import card_lines

    with connection.get_connection() as conn:
        applied = conn.cursor(row_factory=dict_row).execute(
            "SELECT fa.signal_id, fa.details, p.event_ids FROM feedback_actions fa JOIN feedback_actions p"
            " ON p.id = fa.parent_id AND p.kind = 'signal_proposal' WHERE fa.kind = 'applied' AND fa.status = 'applied'"
            " AND fa.created_at >= %s ORDER BY fa.id", (since,)).fetchall()
    found = []
    for row in applied:
        changes = [one for one in (row["details"] or {}).get("changes") or []
                   if feedback_changes.FIELDS.get(one.get("field"), None) is not None
                   and feedback_changes.FIELDS[one["field"]].kind in feedback_changes.CARD_KINDS]
        card = feedback_store.review_cards([row["signal_id"]]).get(int(row["signal_id"]))
        marks = feedback_store.marks_by_id(row["event_ids"] or [])
        # Агент ОС переносит атрибуты только из рекомендаций администратора: эталон, где основание есть у него.
        if not changes or card is None or not any(mark.get("role") == "admin" for mark in marks.values()):
            continue
        before = dict(card)
        for change in changes:
            before.update((change.get("before") or {}).get("columns") or {})
        found.append({
            "id": f"{row['signal_id']}:{min(row['event_ids'] or [0])}", "signal_id": int(row["signal_id"]),
            "card": card_lines(before), "before": _jsonable(before),
            "marks": [{"id": int(mark["id"]), "role": feedback_describe.role_label(mark.get("role"), without="автор материала"),
                       "day": feedback_describe.day(mark["created_at"]), "transfer": mark.get("role") == "admin",
                       "verdict": mark.get("verdict") or "", "reason": mark.get("reason") or "",
                       "comment": mark.get("comment") or "", "form_fields": []} for mark in marks.values()],
            "expected": [{"field": change["field"], "value": feedback_describe.display_value(
                change["field"], (change.get("after") or {}).get("columns") or {})} for change in changes],
        })
    return found


def _jsonable(value: Any) -> Any:
    from oiltech_digest.feedback_changes import _jsonable as jsonable

    return jsonable(value)


# --- Прогон (где есть модель) --------------------------------------------------------------------


def plan(pack: dict[str, Any], *, fit_models: tuple[str, ...], agent_models: tuple[str, ...],
         reasoning: str) -> dict[str, Any]:
    """Сухой прогон: строки, вызовы и цена по моделям (оценка по длине входа и уровню рассуждения)."""
    _check_pack(pack)
    from oiltech_digest import feedback_agent, text_fit

    fit_chars = sum(len(text_fit.instructions(one["field"], _fit_item(one)))
                    + len(text_fit.model_input(one["field"], _fit_item(one))) for one in pack["fit"])
    agent_chars = sum(len(feedback_agent.instructions(_choices(pack))) + len(feedback_agent.model_input(_agent_item(one)))
                      for one in pack["agent"])
    out = _REASONING_FACTOR.get(reasoning, 2)
    return {"reasoning": reasoning,
            "fit": [_price(model, fit_chars, len(pack["fit"]), _OUTPUT["fit"] * out) for model in fit_models],
            "agent": [_price(model, agent_chars, len(pack["agent"]), _OUTPUT["agent"] * out) for model in agent_models],
            "rows": {"fit": len(pack["fit"]), "agent": len(pack["agent"])}}


def _price(model: str, chars: int, calls: int, output: int) -> dict[str, Any]:
    if not model.startswith("gpt-6"):
        raise ExamError(f"модель {model} не из линейки gpt-6 (правило владельца 07.11)")
    if not any(model.startswith(prefix) for prefix in config.OPENAI_MODEL_PRICES):
        raise ExamError(f"у модели {model} нет цены в OPENAI_MODEL_PRICES")
    price_in, price_out = config.price_for_model(model)
    tokens_in, tokens_out = -(-chars // _CHARS_PER_TOKEN), output * calls
    return {"model": model, "calls": calls, "input_tokens": tokens_in, "output_tokens": tokens_out,
            "cost_usd": round((tokens_in * price_in + tokens_out * price_out) / 1_000_000, 4)}


def run(pack: dict[str, Any], *, fit_models: tuple[str, ...], agent_models: tuple[str, ...], reasoning: str,
        client: Any) -> dict[str, Any]:
    """Вызовы моделей и счёт: по модели метрики подгонки и переноса атрибутов; совет: самая дешёвая из прошедших."""
    _check_pack(pack)
    fit = [_fit_score(pack, model, reasoning, client) for model in fit_models]
    agent = [_agent_score(pack, model, reasoning, client) for model in agent_models]
    return {"reasoning": reasoning, "fit": fit, "agent": agent,
            "advice": {"fit": _cheapest([one for one in fit if one["passed"] >= 0.9 and one["similarity"] >= 0.6]),
                       "agent": _cheapest([one for one in agent if agent and one["f1"] >= max(
                           row["f1"] for row in agent) - 0.05])}}


def _fit_item(row: dict[str, Any]) -> dict[str, Any]:
    publication = row["publication"]
    return {"signal_id": row["id"], "fit": {row["field"]: row["human"]}, "current": {row["field"]: row["current"]},
            "title": publication["title"], "source_name": publication["publisher"], "raw_text": publication["text"]}


def _fit_score(pack: dict[str, Any], model: str, reasoning: str, client: Any) -> dict[str, Any]:
    from oiltech_digest import text_fit

    passed, similar, refused = 0, [], []
    for row in pack["fit"]:
        item = _fit_item(row)
        response = client.complete_json(text_fit.instructions(row["field"], item), text_fit.model_input(row["field"], item),
                                        text_fit.SCHEMA, max_output_tokens=900, model=model, reasoning_effort=reasoning)
        card = row.get("card") or {}
        text, problem = text_fit.checked(row["field"], response.data, row["human"],
                                         {**row["publication"], "text": row["publication"]["text"]},
                                         f"{card.get('title') or ''}\n{card.get('summary') or ''}")
        if problem:
            refused.append({"id": row["id"], "reason": problem})
            continue
        passed += 1
        similar.append(difflib.SequenceMatcher(None, text.split(), row["human"].split()).ratio())
    total = max(len(pack["fit"]), 1)
    return {"model": model, "rows": len(pack["fit"]), "passed": round(passed / total, 3),
            "similarity": round(sum(similar) / len(similar), 3) if similar else 0.0, "refused": refused,
            "price": config.price_for_model(model)}


def _choices(pack: dict[str, Any]) -> dict[str, list[str]]:
    choices = {field: list(values) for field, values in (pack.get("choices") or {}).items()}
    choices["oilfield_relevance"] = [one["label"] for one in pack.get("relevance") or []]
    return choices


def _agent_item(row: dict[str, Any]) -> dict[str, Any]:
    return {"signal_id": row["signal_id"], "event_ids": [one["id"] for one in row["marks"] if one["transfer"]],
            "card": row["card"], "set_by": {}, "publication": {"title": "", "text": ""}, "marks": row["marks"],
            "applied": []}


def _agent_score(pack: dict[str, Any], model: str, reasoning: str, client: Any) -> dict[str, Any]:
    from oiltech_digest import feedback_agent, feedback_attributes
    from oiltech_digest.feedback_describe import display_value
    from oiltech_digest.signal_card_countries import Countries
    from oiltech_digest.signal_card_pack import load_dictionaries

    ctx = {"choices": pack["choices"], "relevance": pack["relevance"], "countries": Countries(load_dictionaries())}
    hit = got = wanted = 0
    for row in pack["agent"]:
        item = _agent_item(row)
        response = client.complete_json(feedback_agent.instructions(_choices(pack)), feedback_agent.model_input(item),
                                        feedback_agent.answer_schema(), max_output_tokens=1200, model=model,
                                        reasoning_effort=reasoning)
        marks = {one["id"]: one for one in row["marks"]}
        found = set()
        for one in (response.data or {}).get("attributes") or []:
            mark = marks.get(one.get("mark"))
            if mark is None or not feedback_agent._quoted(str(one.get("quote") or ""), mark):
                continue
            value, problem = feedback_attributes.parse(one.get("field"), one.get("value"), row["before"], ctx)
            if value is not None:
                found.add((one["field"], display_value(one["field"], value)))
        expected = {(one["field"], one["value"]) for one in row["expected"]}
        hit, got, wanted = hit + len(found & expected), got + len(found), wanted + len(expected)
    precision = hit / got if got else 0.0
    recall = hit / wanted if wanted else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"model": model, "rows": len(pack["agent"]), "precision": round(precision, 3), "recall": round(recall, 3),
            "f1": round(f1, 3), "price": config.price_for_model(model)}


def _cheapest(rows: list[dict[str, Any]]) -> str | None:
    return min(rows, key=lambda one: one["price"])["model"] if rows else None


def _check_pack(pack: dict[str, Any]) -> None:
    if pack.get("kind") != "feedback_marks_exam":
        raise ExamError("не та выгрузка: нужна feedback-marks-exam-pack")
    if not pack.get("fit") and not pack.get("agent"):
        raise ExamError("эталон пуст: правок текста администратора и согласованных атрибутов с этой даты нет")
