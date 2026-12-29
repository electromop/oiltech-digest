"""Эталон ОС для автопроверки правил эксперта (#190, спека #187): строки агента и шага.

Эталон ОС (решение 10 гриля): оценки и правки администратора и согласованные им улучшения; отметки остальных участников
попадают в него только через согласованное улучшение или принятую администратором правку участника (ОС v2): её
отметка идёт по правилам своего агента, как отметка администратора, полями, которые правка несла. ТОП заказчика в
эталон ОС не входит (решение владельца 13.11).
Соответствие оценки ожидаемому ответу: как в экзаменах (#133, утверждено 27.10):
- «Отбор»: «Не релевантно» → «не брать»; «Низкая ценность / шум» → «не брать», только если обоснование называет причину
  из справочника «Отбора»; остальные оценки годного сигнала → «брать»; «Не тот блок» → категория, которую поставил
  администратор (её же ставит согласованное «Не тот блок»), оценки без него → категория, в которой карточка показана;
  согласованная уборка → «не брать»;
- баллы: «Сильный сигнал» → «сильный», «Полезный сигнал» → «полезный», «Наблюдать» и «Фоновый материал» → «наблюдать»,
  «Низкая ценность / шум» и «Не релевантно» → «слабый», «Оценка завышена» → ступенью ниже посчитанной;
- «Карточка»: значения полей согласованных улучшений;
- «Дедуп»: «Дубль» с номером и согласованная склейка → «одно событие», отмена склейки → «не одно»;
- «Суть и перевод»: правки заголовка и сути администратора и согласованные, замечания администратора к тексту и
  переводу из его обоснования и рекомендаций (ошибки «Сути и перевода» в разметке сигнала; последние N, «было /
  стало»);
- поиск: ТОП-список темы за N дней: оценки администратора «Сильный» и «Полезный» и выбранные «в дайджест» (решение
  владельца 13.11).

Строка: ключ, сигнал, ожидаемый ответ, принятый ответ агента с версией набора правил, по которой он принят (только если
версия инструкции и справочников та же, что сейчас, и значение поставил агент, а не человек), и подпись для журнала.
По строке на сигнал (у «Дедупа» на пару, у «Карточки» на сигнал и поле): последняя отметка или улучшение.

ВНИМАНИЕ про тесты: соединение: `connection.get_connection()` атрибутом модуля.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any


from oiltech_digest import feedback_changes, feedback_describe, feedback_markup
from oiltech_digest.card_scores_exam_score import EXPERT_BANDS as VERDICT_BAND
from oiltech_digest.db import connection
from oiltech_digest.db.feedback_store import (APPLIED, APPLIED_STATUS, APPROVED, DONE, IMMEDIATE, PARTICIPANT_EDIT,
                                              PROPOSAL)
from oiltech_digest.db.repository import (CARD_SET_BY_AGENT, CARD_SET_BY_HUMAN, SYSTEM_TAG_UNCLASSIFIED,
                                          signal_digest_sql)
from oiltech_digest.feed_window import OTBOR_ACCEPT as ACCEPT, OTBOR_REJECT as REJECT
from oiltech_digest.signal_scoring import BAND_ORDER as BANDS

# Оценка администратора → ступень баллов: таблица экзамена «Карточки» (#133, VERDICT_BAND); «Оценка завышена»:
# ступенью ниже посчитанной.
_GOOD = ("strong_signal", "approved", "watch_later", "background_material", "overrated", "wrong_block")
# Поля «Карточки» по шагу правила: «компании и страны»: участники и страны события.
CARD_STEP_FIELDS = {"theme": ("theme",), "event_date": ("event_date",),
                    "participants": ("participants", "event_countries"), "event_type": ("event_type",),
                    "region": ("region",), "technology_class": ("technology_class",),
                    "maturity": ("technology_maturity",)}
# Шаги «Сути и перевода» → правки: заголовок, суть или обе (термины).
SUMMARY_STEP_FIELDS = {"title": ("title",), "summary": ("summary",), "terms": ("title", "summary")}
_ADMIN_MARK_SQL = ("JOIN users u ON u.id = sfe.user_id AND u.role = 'admin'")
_ADMIN_SQL = "EXISTS (SELECT 1 FROM users u WHERE u.id = sfe.user_id AND u.role = 'admin')"


def _accepted_edit_sql(*fields: str) -> str:
    """Отметка участника, чью правку с одним из этих полей принял администратор: в эталоне, как его отметка."""
    listed = ", ".join(f"'{field}'" for field in fields)
    return (f"EXISTS (SELECT 1 FROM feedback_actions pe WHERE pe.kind = '{PARTICIPANT_EDIT}'"
            f" AND pe.status = '{APPROVED}' AND pe.event_ids @> ARRAY[sfe.id]"
            f" AND EXISTS (SELECT 1 FROM jsonb_array_elements(pe.details->'items') item"
            f" WHERE item->>'field' IN ({listed})))")


# Подогнанный по отметке текст отменили из журнала: отметка в эталон «Сути» не идёт (отмена гасит запись подгонки,
# а не саму отметку). Правку участника приняли снова, и новый текст действует: идёт.
_FIT_UNDONE_SQL = (f"COALESCE((SELECT bool_and(change ? 'undone_at') FROM feedback_actions fit CROSS JOIN LATERAL"
                   f" jsonb_array_elements(COALESCE(fit.details->'changes', '[]'::jsonb)) change"
                   f" WHERE fit.kind = '{IMMEDIATE}' AND fit.event_ids @> ARRAY[sfe.id]"
                   f" AND change->>'field' = 'correction'), FALSE)")


def _reference_mark_sql(*fields: str) -> str:
    """Отметка в эталоне ОС: администратора или участника с принятой правкой этих полей."""
    return f"({_ADMIN_SQL} OR {_accepted_edit_sql(*fields)})"


def accepted_version(recipe: Any, *, prompt_version: str, dictionaries_key: str | None,
                      dictionaries_version: Any, same: dict[str, Any] | None = None) -> int | None:
    """Версия набора правил, по которой принят ответ агента, если его инструкция и справочники те же, что сейчас
    (рецепт до #190 без версии набора: принят без правил, версия 0); иначе None: принятый ответ не годится. same:
    поля рецепта, которые тоже должны совпасть, если они в рецепте есть (отпечаток критериев баллов)."""
    recipe = recipe if isinstance(recipe, dict) else {}
    if recipe.get("prompt_version") != prompt_version:
        return None
    if dictionaries_key and recipe.get(dictionaries_key) != dictionaries_version:
        return None
    if any(key in recipe and recipe[key] != value for key, value in (same or {}).items()):
        return None
    try:
        return max(0, int(recipe.get("expert_rules_version") or 0))
    except (TypeError, ValueError):
        return None


# --- «Отбор» -------------------------------------------------------------------------------------


def otbor_rows(steps: list[str], category: str | None, limit: int, *, reasons: dict[str, str]) -> list[dict[str, Any]]:
    """Решение и категория «Отбора» против оценок администратора и согласованных улучшений (категория, уборка).
    reasons: коды причин отказа справочника «Отбора» → подписи (их ищет обоснование «Шума»)."""
    from oiltech_digest import otbor
    from oiltech_digest.otbor_pack_format import load_dictionaries

    dictionaries = load_dictionaries()
    found = connection.select_rows(
        f"""
        SELECT DISTINCT ON (sfe.signal_id) sfe.id AS event_id, sfe.signal_id, sfe.verdict, sfe.reason, sfe.comment,
               sfe.created_at AS at, s.origin, s.origin_article_id, s.otbor_decision, s.signal_category, s.card_set_by,
               s.otbor_recipe, s.reject_reason, s.human_removal, COALESCE(s.title_ru, s.title) AS label
        FROM signal_feedback_events sfe
        JOIN signals s ON s.id = sfe.signal_id
        WHERE sfe.verdict = ANY(%s) AND s.otbor_decision IS NOT NULL AND s.merged_into_signal_id IS NULL
          AND {_reference_mark_sql("removed", "signal_category")}
        ORDER BY sfe.signal_id, sfe.created_at DESC, sfe.id DESC
        """, ([*_GOOD, "reject", "wrong_domain"],))
    found += connection.select_rows(
        f"""
        SELECT DISTINCT ON (fa.signal_id) NULL::bigint AS event_id, fa.signal_id, CASE
                 WHEN fa.details->'changes' @> '[{{"field": "removed"}}]' THEN 'removed' ELSE 'category' END AS verdict,
               NULL AS reason, NULL AS comment, fa.created_at AS at, s.origin, s.origin_article_id, s.otbor_decision,
               s.signal_category, s.card_set_by, s.otbor_recipe, s.reject_reason, s.human_removal,
               COALESCE(s.title_ru, s.title) AS label
        FROM feedback_actions fa JOIN feedback_actions p ON p.id = fa.parent_id AND p.kind = '{PROPOSAL}'
        JOIN signals s ON s.id = fa.signal_id
        WHERE fa.kind = '{APPLIED}' AND fa.status = '{APPLIED_STATUS}' AND s.merged_into_signal_id IS NULL
          AND (fa.details->'changes' @> '[{{"field": "removed"}}]'
               OR fa.details->'changes' @> '[{{"field": "signal_category"}}]')
        ORDER BY fa.signal_id, fa.created_at DESC
        """)
    latest: dict[int, dict[str, Any]] = {}
    for row in sorted(found, key=lambda one: one["at"]):
        latest[int(row["signal_id"])] = row
    rows = []
    for row in sorted(latest.values(), key=lambda one: one["at"], reverse=True):
        set_by = row["card_set_by"] or {}
        human_category = set_by.get("signal_category") == CARD_SET_BY_HUMAN
        if category and row["signal_category"] != category:
            continue
        kind, expected, reason = _otbor_expected(row, steps, reasons, human_category)
        if expected is None:
            continue
        version = accepted_version(row["otbor_recipe"], prompt_version=otbor.PROMPT_VERSION,
                                    dictionaries_key="dictionaries_version",
                                    dictionaries_version=dictionaries.get("version"))
        # ОС v2: «Шум» и «Не релевантно» администратора убирают карточку в «Убрано людьми»; решение «Отбора», каким оно
        # было до уборки, лежит в записи уборки: оно и есть принятый ответ агента.
        previous = (row["human_removal"] or {}).get("previous") or {} if row.get("human_removal") else None
        decided = ({"otbor_decision": previous.get("otbor_decision"), "reject_reason": previous.get("reject_reason"),
                    "by": previous.get("set_by")} if previous is not None else
                   {"otbor_decision": row["otbor_decision"], "reject_reason": row["reject_reason"],
                    "by": set_by.get("otbor_decision")})
        machine = (decided["by"] != CARD_SET_BY_HUMAN and decided["otbor_decision"] is not None and not human_category
                   and row["verdict"] not in ("removed", "category"))
        accepted = ({"decision": decided["otbor_decision"], "category": row["signal_category"],
                     "reason": decided["reject_reason"]} if machine and version is not None else None)
        ref = (f"article:{int(row['origin_article_id'])}" if row["origin"] == "feed" and row["origin_article_id"]
               else f"signal:{int(row['signal_id'])}")
        rows.append({"key": f"{kind}:{int(row['signal_id'])}", "signal_id": int(row["signal_id"]), "ref": ref,
                     "kind": kind, "expected": expected, "reason": reason, "accepted": accepted,
                     "accepted_version": version if accepted else None, "label": row["label"] or "",
                     "event_id": row["event_id"]})
        if len(rows) >= limit:
            break
    return rows


def _otbor_expected(row: dict[str, Any], steps: list[str], reasons: dict[str, str],
                    human_category: bool) -> tuple[str, Any, str | None]:
    """(вид строки, ожидаемый ответ, ожидаемая причина отказа). «Шум» даёт строку, только если обоснование называет
    причину справочника, и эта причина тоже ожидается («решение и причина», как в экзамене)."""
    verdict = row["verdict"]
    if "category" in steps and (verdict == "category" or (verdict == "wrong_block" and human_category)):
        return "category", row["signal_category"], None
    if "category" in steps and verdict in _GOOD and verdict != "wrong_block" and not human_category:
        category = row["signal_category"] if row["signal_category"] in ("business", "technology") else None
        return "category", category, None
    if not set(steps) - {"category"}:
        return "decision", None, None
    if verdict in ("wrong_domain", "removed"):
        return "decision", REJECT, None
    if verdict == "reject":
        text = f"{row['reason'] or ''} {row['comment'] or ''}".casefold()
        named = next((code for code, label in reasons.items() if len(label) >= 4 and label.casefold() in text), None)
        return "decision", REJECT if named else None, named
    if verdict in _GOOD:
        return "decision", ACCEPT, None
    return "decision", None, None


# --- Баллы ---------------------------------------------------------------------------------------


def scores_rows(category: str | None, limit: int) -> list[dict[str, Any]]:
    """Ступень баллов против оценки администратора; сигнал, который этап сейчас оценивает (принят «Отбором»)."""
    from oiltech_digest import signal_scores
    from oiltech_digest.db.signal_scores_store import _SCORABLE_SQL

    rubrics = signal_scores.load_rubrics()
    fingerprints = signal_scores.criteria_fingerprints(rubrics)
    found = connection.select_rows(
        f"""
        SELECT * FROM (
          SELECT DISTINCT ON (sfe.signal_id) sfe.id AS event_id, sfe.signal_id, sfe.verdict, sfe.created_at AS at,
                 s.score_band, s.scores_recipe, s.signal_category, s.score_profile,
                 COALESCE(s.title_ru, s.title) AS label
          FROM signal_feedback_events sfe
          JOIN signals s ON s.id = sfe.signal_id
          WHERE sfe.verdict = ANY(%s) AND s.score_band IS NOT NULL AND {_SCORABLE_SQL}
            AND {_reference_mark_sql("scores", "removed")}
          ORDER BY sfe.signal_id, sfe.created_at DESC, sfe.id DESC
        ) last ORDER BY at DESC
        """, ([*VERDICT_BAND, "overrated"],))
    rows = []
    for row in found:
        if category and row["signal_category"] != category:
            continue
        band = row["score_band"]
        if row["verdict"] == "overrated":
            expected = BANDS[min(BANDS.index(band) + 1, len(BANDS) - 1)] if band in BANDS else None
        else:
            expected = VERDICT_BAND[row["verdict"]]
        if expected is None:
            continue
        version = accepted_version(row["scores_recipe"], prompt_version=signal_scores.PROMPT_VERSION,
                                    dictionaries_key="rubrics_version", dictionaries_version=rubrics["version"],
                                    same={"criteria_fingerprint": fingerprints.get(row["score_profile"])})
        rows.append({"key": f"scores:{int(row['signal_id'])}", "signal_id": int(row["signal_id"]), "kind": "band",
                     "expected": expected, "accepted": band if version is not None else None,
                     "accepted_version": version, "label": row["label"] or "", "event_id": int(row["event_id"])})
        if len(rows) >= limit:
            break
    return rows


# --- «Карточка» ----------------------------------------------------------------------------------


def card_rows(steps: list[str], category: str | None, limit: int) -> list[dict[str, Any]]:
    """Поля «Карточки» против согласованных улучшений карточки, значений администратора (поле «Атрибуты сигнала» и
    перенос из рекомендаций) и принятых правок участников, неотменённых; по полю карточки последнее."""
    from oiltech_digest import signal_card
    from oiltech_digest.signal_card_pack import load_dictionaries

    fields = [field for step in steps for field in CARD_STEP_FIELDS.get(step, ())]
    if not fields:
        return []
    version_now = load_dictionaries().get("version")
    found = connection.select_rows(
        f"""
        SELECT fa.id AS action_id, fa.signal_id, fa.created_at AS at, change, s.card_recipe, s.signal_category,
               COALESCE(s.title_ru, s.title) AS label
        FROM feedback_actions fa LEFT JOIN feedback_actions p ON p.id = fa.parent_id
        JOIN signals s ON s.id = fa.signal_id
        CROSS JOIN LATERAL jsonb_array_elements(fa.details->'changes') change
        WHERE ((fa.kind = '{APPLIED}' AND fa.status = '{APPLIED_STATUS}' AND p.kind = '{PROPOSAL}')
               OR (fa.kind = '{IMMEDIATE}' AND fa.status = '{DONE}'
                   AND (p.id IS NULL OR (p.kind = '{PARTICIPANT_EDIT}' AND p.status = '{APPROVED}'))))
          AND change->>'field' = ANY(%s) AND NOT change ? 'undone_at' AND s.merged_into_signal_id IS NULL
        ORDER BY fa.created_at DESC, fa.id DESC
        """, (fields,))
    rows, seen = [], set()
    for row in found:
        change = row["change"] or {}
        key = f"card:{int(row['signal_id'])}:{change.get('field')}"
        if key in seen or (category and row["signal_category"] != category):
            continue
        seen.add(key)
        before = change.get("before") or {}
        version = accepted_version(row["card_recipe"], prompt_version=signal_card.PROMPT_VERSION,
                                    dictionaries_key="dictionaries_version", dictionaries_version=version_now)
        machine = before.get("set_by") == CARD_SET_BY_AGENT and version is not None
        rows.append({"key": key, "signal_id": int(row["signal_id"]), "kind": "field", "field": change.get("field"),
                     "expected": (change.get("after") or {}).get("columns") or {},
                     "accepted": before.get("columns") if machine else None,
                     "accepted_version": version if machine else None, "label": row["label"] or ""})
        if len(rows) >= limit:
            break
    return rows


def feed_articles(signal_ids: list[int]) -> dict[int, int]:
    """Сигналы ленты → их статьи: вход «Сути и перевода» у сигнала ленты: его статья."""
    found = connection.select_rows("SELECT id, origin_article_id FROM signals WHERE id = ANY(%s) AND origin = 'feed'"
                  " AND origin_article_id IS NOT NULL", ([int(one) for one in signal_ids],))
    return {int(row["id"]): int(row["origin_article_id"]) for row in found}


# --- «Дедуп» -------------------------------------------------------------------------------------


def dedup_rows(limit: int) -> list[dict[str, Any]]:
    """Пары «одно ли событие»: «Дубль» администратора с номером и согласованная склейка (одно), отмена склейки (не
    одно). По паре: последнее слово."""
    found = connection.select_rows(
        f"""
        SELECT sfe.signal_id AS a, sfe.duplicate_of_signal_id AS b, TRUE AS same, sfe.created_at AS at
        FROM signal_feedback_events sfe
        WHERE sfe.verdict = 'merge_duplicate' AND sfe.duplicate_of_signal_id IS NOT NULL
          AND {_reference_mark_sql("duplicate_of")}
        UNION ALL
        SELECT fa.signal_id, (change->>'root')::bigint, TRUE, fa.created_at
        FROM feedback_actions fa JOIN feedback_actions p ON p.id = fa.parent_id AND p.kind = '{PROPOSAL}'
        CROSS JOIN LATERAL jsonb_array_elements(fa.details->'changes') change
        WHERE fa.kind = '{APPLIED}' AND fa.status = '{APPLIED_STATUS}' AND change->>'field' = 'duplicate_of'
        UNION ALL
        SELECT signal_id, other_signal_id, same_event, created_at FROM signal_event_pairs
        """)
    latest: dict[tuple[int, int], dict[str, Any]] = {}
    for row in sorted(found, key=lambda one: one["at"]):
        if row["a"] is None or row["b"] is None or int(row["a"]) == int(row["b"]):
            continue
        pair = tuple(sorted((int(row["a"]), int(row["b"]))))
        latest[pair] = row
    rows = [{"key": f"pair:{a}:{b}", "signal_id": a, "pair": [a, b], "kind": "pair", "expected": bool(row["same"]),
             "accepted": None, "accepted_version": None, "label": ""}
            for (a, b), row in sorted(latest.items(), key=lambda item: item[1]["at"], reverse=True)]
    return rows[:limit]


# --- «Суть и перевод» ----------------------------------------------------------------------------

# Строк выборки текстов на образец: правки одного поля одной карточки сводятся в один образец (последняя по времени).
_ROWS_PER_SAMPLE = 4
# Текст эксперта: правки заголовка и сути администратора (форма ОС, «Дайджест», «Материалы») и тексты принятых правок
# участников, неотменённые. Итог подгонки (text_fit) текст модели, а не эксперта: эталоном служит текст самой отметки.
_EXPERT_TEXT_SQL = f"""((sfe.applied AND {_ADMIN_SQL}) OR {_accepted_edit_sql("title", "summary")})
          AND sfe.correction_undone_at IS NULL AND s.merged_into_signal_id IS NULL
          AND sfe.event_type <> 'text_fit' AND NOT {_FIT_UNDONE_SQL}
          AND (btrim(COALESCE(sfe.corrected_title, '')) <> '' OR btrim(COALESCE(sfe.corrected_thesis, '')) <> '')"""
_CATEGORY_SQL = "(%(category)s::text IS NULL OR s.signal_category = %(category)s)"


def summary_rows(steps: list[str], category: str | None, limit: int) -> list[dict[str, Any]]:
    """Последние тексты эксперта (правки заголовка и сути администратора, согласованные улучшения текста, тексты
    принятых правок участников) и замечания администратора к тексту и переводу из разметки сигнала: эталон рядом с
    «было / стало». Замечание к полю, которое эксперт переписал сам, не берётся, даже если его правка старше
    последних."""
    fields = {field for step in steps for field in SUMMARY_STEP_FIELDS.get(step, ())}
    rows = _summary_texts(fields, category, limit) + _summary_remarks(steps, fields, category, limit)
    return [row for _at, row in sorted(rows, key=lambda one: one[0], reverse=True)][:limit]


def _summary_key(signal_id: int, field: str) -> str:
    return f"text:{int(signal_id)}:{field}"


def _field_texts(row: dict[str, Any], fields: set[str]) -> list[tuple[str, str]]:
    """Поля правки (заголовок, суть) из тех, что меряет проверка, с непустым текстом."""
    return [(field, " ".join(text.split())) for field, text in (("title", row["corrected_title"]),
                                                                ("summary", row["corrected_thesis"]))
            if field in fields and (text or "").strip()]


def _summary_texts(fields: set[str], category: str | None, limit: int) -> list[tuple[Any, dict[str, Any]]]:
    found = connection.select_rows(
        f"""
        SELECT sfe.signal_id, sfe.created_at AS at, sfe.corrected_title, sfe.corrected_thesis,
               COALESCE(s.title_ru, s.title) AS label
        FROM signal_feedback_events sfe
        JOIN signals s ON s.id = sfe.signal_id
        WHERE {_EXPERT_TEXT_SQL} AND {_CATEGORY_SQL}
        ORDER BY sfe.created_at DESC, sfe.id DESC
        LIMIT %(rows)s
        """, {"category": category, "rows": int(limit) * _ROWS_PER_SAMPLE})
    rows, seen = [], set()
    for row in found:
        for field, text in _field_texts(row, fields):
            key = _summary_key(row["signal_id"], field)
            if key not in seen:
                seen.add(key)
                rows.append((row["at"], _summary_row(row, key, field, "text", text)))
    return rows[:limit]


def _rewritten_fields(signal_ids: set[int], fields: set[str]) -> set[str]:
    """Ключи полей этих карточек, которые эксперт переписал сам, за всё время."""
    if not signal_ids:
        return set()
    found = connection.select_rows(
        f"""
        SELECT sfe.signal_id, sfe.corrected_title, sfe.corrected_thesis
        FROM signal_feedback_events sfe
        JOIN signals s ON s.id = sfe.signal_id
        WHERE sfe.signal_id = ANY(%(ids)s) AND {_EXPERT_TEXT_SQL}
        """, {"ids": sorted(signal_ids)})
    return {_summary_key(row["signal_id"], field) for row in found for field, _text in _field_texts(row, fields)}


def _summary_remarks(steps: list[str], fields: set[str], category: str | None,
                     limit: int) -> list[tuple[Any, dict[str, Any]]]:
    """Замечания администратора к тексту и переводу: ошибки «Сути и перевода» шагов проверки в действующих разметках
    сигналов, у которых все отметки администратора и нет откликов потребителя, а цитата из его слов (обоснование
    оценки, рекомендации агенту; не подпись оценки и не текст правки). Время замечания: последняя из этих отметок.
    Строка на поле шага, по карточке и полю последняя; поле, которое эксперт переписал сам, замечания не берёт. Все
    отборы до среза: ошибок «Сути» в разметках немного, выборка идёт без предела."""
    found = connection.select_rows(
        f"""
        SELECT m.signal_id, err->>'step' AS step, err->>'quote' AS quote, COALESCE(s.title_ru, s.title) AS label,
               basis.at, basis.said
        FROM signal_markups m
        JOIN signals s ON s.id = m.signal_id
        CROSS JOIN LATERAL jsonb_array_elements(m.errors) err
        CROSS JOIN LATERAL (
            SELECT max(sfe.created_at) AS at, count(*) AS marks, bool_and({_ADMIN_SQL}) AS by_admin,
                   array_agg(sfe.reason) || array_agg(sfe.comment) AS said
            FROM jsonb_array_elements_text(COALESCE(err->'event_ids', '[]'::jsonb)) cited(id)
            JOIN signal_feedback_events sfe ON sfe.id = cited.id::bigint) basis
        WHERE err->>'agent' = 'summary' AND err->>'step' = ANY(%(steps)s) AND s.merged_into_signal_id IS NULL
          AND {_CATEGORY_SQL} AND btrim(COALESCE(err->>'quote', '')) <> ''
          AND jsonb_array_length(COALESCE(err->'reaction_ids', '[]'::jsonb)) = 0
          AND basis.marks > 0 AND basis.by_admin
        ORDER BY basis.at DESC, m.signal_id DESC
        """, {"steps": list(steps), "category": category})
    found = [row for row in found
             if feedback_markup.quoted(str(row["quote"]), [str(one) for one in row["said"] or [] if one])]
    rows, seen = [], _rewritten_fields({int(row["signal_id"]) for row in found}, fields)
    for row in found:
        for field in SUMMARY_STEP_FIELDS.get(row["step"], ()):
            key = _summary_key(row["signal_id"], field)
            if field in fields and key not in seen:
                seen.add(key)
                remark = "Замечание: " + " ".join(str(row["quote"]).split())
                rows.append((row["at"], _summary_row(row, key, field, "remark", remark)))
    return rows[:limit]


def _summary_row(row: dict[str, Any], key: str, field: str, kind: str, expected: str) -> dict[str, Any]:
    return {"key": key, "signal_id": int(row["signal_id"]), "kind": kind, "field": field, "expected": expected,
            "accepted": None, "accepted_version": None, "label": row["label"] or ""}


# --- Поиск радара --------------------------------------------------------------------------------


def search_rows(topic: str, days: int) -> list[dict[str, Any]]:
    """ТОП-список темы за days дней (решение владельца 13.11): карточки темы, поступившие за окно, с оценкой
    администратора «Сильный сигнал» или «Полезный сигнал» или выбранные «в дайджест»; ссылки и заголовок каждой."""
    since = datetime.now(timezone.utc) - timedelta(days=int(days))
    found = connection.select_rows(
        f"""
        SELECT s.id AS signal_id, COALESCE(s.title_ru, s.title) AS label, s.title,
               ARRAY(SELECT e.source_url FROM signal_evidence e WHERE e.signal_id = s.id AND e.source_url IS NOT NULL
                     UNION SELECT a.url FROM articles a WHERE a.id = s.origin_article_id) AS urls
        FROM signals s
        WHERE s.theme = %s AND s.first_seen_at >= %s AND s.merged_into_signal_id IS NULL
          AND ({signal_digest_sql('s')} OR EXISTS (
                SELECT 1 FROM signal_feedback_events sfe {_ADMIN_MARK_SQL}
                WHERE sfe.signal_id = s.id AND sfe.verdict IN ('strong_signal', 'approved')))
        ORDER BY s.first_seen_at DESC, s.id DESC
        """, (topic, since))
    return [{"key": f"top:{int(row['signal_id'])}", "signal_id": int(row["signal_id"]), "kind": "top",
             "expected": True, "accepted": None, "accepted_version": None, "label": row["label"] or "",
             "title": row["title"] or "", "urls": [url for url in row["urls"] or [] if url]} for row in found]


def card_field_value(field: str, values: dict[str, Any]) -> Any:
    """Значение поля «Карточки» для сравнения с эталоном: как его видят люди (подписи), а не как хранится. Карточка без
    темы хранит служебный тег «Не классифицировано», а в ответе агента темы просто нет: это один ответ."""
    spec = feedback_changes.FIELDS[field]
    columns = {column: values.get(column) for column in spec.columns}
    if columns.get("theme") == SYSTEM_TAG_UNCLASSIFIED:
        columns["theme"] = None
    return feedback_describe.display_value(field, columns
                                          | {"event_date_precision": values.get("event_date_precision")})
