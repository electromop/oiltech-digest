"""Отметка ОС (#188, спека #187; ОС v2): одна форма у любой карточки обеих витрин и в «Отклонённых»,
один путь записи.

Отметка ложится в журнал ОС (signal_feedback_events) с автором, у любой карточки: находки поиска, сигнала ленты,
материала коллеги, любой категории. Карточку сразу меняет только отметка администратора (feedback_marks): «Не
релевантно» и «Низкая ценность / шум» убирают в «Убрано людьми», «Не тот блок» меняет категорию, «Дубль» с номером
склеивает с раньше поступившей карточкой, поле «Атрибуты сигнала» меняет атрибут; заголовок и суть подгоняет «Суть и
перевод», «Оценка завышена» пересчитывает баллы, атрибуты из рекомендаций переносит агент ОС. Отметка остальных
участников карточку не меняет: её видно блоком на карточке, а то, что она поменяла бы, ждёт решения администратора
правкой участника (participant_edits). Положительная оценка карточку не двигает: место и «Решение платформы» по баллу
платформы.

Старая память агента (signal_agent_memory) отметкой не пишется и агентами не читается (#188): её читатель, судья прежней
цепочки радара, снят 08.11, а словарь замен, который разбор «Рекомендаций AI-агенту» заводил из каждой стрелки «А → Б»,
портил заголовки найденных страниц. Переводы терминов эксперта перешли в словарь «Сути и перевода».
"""

from __future__ import annotations

import csv
import logging
import re
from pathlib import Path
from typing import Any

from oiltech_digest.db import repository

logger = logging.getLogger(__name__)

# Виды прежней памяти: по ним админ смотрит её историю (/api/signals/memory); новых строк отметка не пишет.
FEEDBACK_MEMORY_TYPES = {
    "signal_glossary",
    "signal_quality_rule",
    "signal_query_hint",
    "signal_source_preference",
    "signal_title_correction",
    "signal_verdict",
    "signal_duplicate",
}

# Оценки, которые у администратора меняют карточку сразу (ОС v2: feedback_marks). Остальные оценки карточку не двигают.
WRONG_BLOCK = "wrong_block"
DUPLICATE = "merge_duplicate"
NOT_RELEVANT = "wrong_domain"
NOISE = "reject"
OVERRATED = "overrated"
# Почему «Не тот блок» администратора не сменил категорию (signal_scores.wrong_block, #132): как сейчас, только у
# принятого «Отбором» бизнеса или технологии.
NOT_RECATEGORIZED = ("«Не тот блок» сразу меняет категорию только у карточки, принятой «Отбором» в бизнес-ленту или "
                     "технологический радар")


def record_feedback(fields: dict[str, Any], *, user_id: int | None, author: str | None,
                    applies: bool) -> dict[str, Any]:
    """Записать отметку ОС одним путём для любой карточки. applies: у отметки есть право на действия (отметка
    администратора); без него отметка карточку не меняет: её правки и атрибуты лежат в её блоке, а то, что она
    поменяла бы, ждёт решения администратора правкой участника.

    У администратора (ОС v2) поле формы задаёт действие сразу (feedback_marks): уборка, категория, склейка,
    атрибуты кодом; подгонка текста, пересчёт по «Оценка завышена» и перенос атрибутов из рекомендаций задачами моделей.
    Возвращает номер записи журнала, applied и итог действий: recategorized или recategorize_refused, merged и
    merge_refused, removed и remove_refused, attributes (сколько атрибутов легло), pending (что ждёт модели), refused
    (что не применено и почему); у отметки участника: participant_edit (номер, статус и поля правки), если она что-то
    поменяла бы, или edit_refused: почему правки нет (карточка в выпуске закрытого месяца). ValueError: пустая отметка,
    поле атрибутов не по форме или нет карточки."""
    from oiltech_digest import feedback_attributes

    comment = str(fields.get("comment") or "").strip()
    verdict = _normalize_verdict(fields.get("verdict"))
    reason = str(fields.get("reason") or "").strip()
    corrected_title = " ".join(str(fields.get("corrected_title") or "").split())
    corrected_thesis = str(fields.get("corrected_thesis") or "").strip()
    duplicate_of = _optional_int(fields.get("duplicate_of_signal_id"))
    attributes = feedback_attributes.form_values(fields.get("attributes"))
    article_id = _optional_int(fields.get("article_id"))
    signal_id = _optional_int(fields.get("signal_id"))
    source_url = str(fields.get("source_url") or "").strip()
    if not any([comment, verdict, reason, corrected_title, corrected_thesis, duplicate_of, attributes]):
        raise ValueError("comment or structured feedback is required")
    if article_id is None and signal_id is None and not source_url:
        raise ValueError("article_id, signal_id or source_url is required")
    # Текст администратора у карточки идёт подгонкой «Сути и перевода»: сам на карточку не ложится.
    acts = applies and signal_id is not None
    event_id = repository.record_signal_feedback_event(
        article_id,
        "comment_added",
        signal_id=signal_id,
        signal_evidence_id=_optional_int(fields.get("signal_evidence_id")),
        source_url=source_url or None,
        signal_title=str(fields.get("signal_title") or "").strip() or None,
        user_id=user_id,
        comment=comment,
        verdict=verdict,
        reason=reason or None,
        corrected_title=corrected_title or None,
        corrected_thesis=corrected_thesis or None,
        duplicate_of_signal_id=duplicate_of,
        applied=applies,
        attributes=attributes or None,
        text_fit=acts and bool(corrected_title or corrected_thesis),
    )
    repository.attach_feedback_to_signal_training_examples(event_id, signal_id=signal_id)
    if signal_id is not None:
        # Разметка сигнала для правил агентам (ОС v2): по каждой отметке агент ОС размечает карточку заново.
        from oiltech_digest.db import feedback_markup_store

        feedback_markup_store.want(int(signal_id), event_id)
    result: dict[str, Any] = {"event_id": event_id, "applied": applies}
    mark = {"verdict": verdict, "reason": reason, "comment": comment, "corrected_title": corrected_title,
            "corrected_thesis": corrected_thesis, "duplicate_of": duplicate_of, "attributes": attributes}
    if acts:
        from oiltech_digest import feedback_marks

        result.update(feedback_marks.apply(event_id, int(signal_id), mark, author=author, user_id=user_id))
    elif signal_id is not None:
        # Отметка участника: что она поменяла бы, ждёт решения администратора правкой участника. Сбой правки отметку
        # не роняет: она уже записана, а правку по ней заведёт разовая команда participant-edits-backfill.
        from oiltech_digest import participant_edits

        try:
            edit = participant_edits.record(event_id, int(signal_id), mark, author=author, user_id=user_id)
        except Exception:  # noqa: BLE001 - отметка сохранена, правка заводится отдельно
            logger.exception("participant_edit_record_failed event=%s signal=%s", event_id, signal_id)
            edit = None
        if edit is not None and edit.get("refused"):
            result["edit_refused"] = edit["refused"]
        elif edit is not None:
            result["participant_edit"] = edit
    if signal_id is not None:
        _queue_markup(int(signal_id))
    return result


def _queue_markup(signal_id: int) -> None:
    """Задача агента ОС за разметкой карточки (у отметки администратора с задачами моделей она уже поставлена)."""
    from oiltech_digest import feedback_marks

    try:
        feedback_marks.queue(signal_id)
    except Exception:  # noqa: BLE001 - отметка сохранена, задачу поставит шаг планировщика
        logger.exception("feedback_markup_queue_failed signal=%s", signal_id)


def import_signal_feedback_csv(path: str | Path, *, user_id: int | None = None, dry_run: bool = False) -> dict[str, Any]:
    """ОС из таблицы заказчика (CSV): строка с комментарием ложится в журнал ОС тем же путём, что форма."""
    rows = _read_feedback_csv(path)
    events = 0
    for row in rows:
        comment = str(row.get("Комментарий") or "").strip()
        if not comment:
            continue
        events += 1
        if dry_run:
            continue
        record_feedback({"comment": comment, "signal_title": row.get("Сигнал"), "source_url": row.get("URL")},
                        user_id=user_id, author=None, applies=True)
    return {"rows": len(rows), "feedback_events": events, "dry_run": dry_run}


def _normalize_verdict(value: Any) -> str | None:
    verdict = str(value or "").strip().lower()
    if not verdict:
        return None
    aliases = {
        "good": "approved",
        "useful": "approved",
        "полезно": "approved",
        "ok": "approved",
        "bad": "reject",
        "noise": "reject",
        "шум": "reject",
        "дубль": "merge_duplicate",
        "duplicate": "merge_duplicate",
        "merge": "merge_duplicate",
        "не тот блок": "wrong_block",
        "бизнес": "wrong_block",
        "завышено": "overrated",
        "оценка завышена": "overrated",
    }
    verdict = aliases.get(verdict, verdict)
    allowed = {
        # Шкала заказчика (список эксперта заказчика от 13.09): оценка человека, а не модели.
        "strong_signal",
        "approved",
        "watch_later",
        "background_material",
        "reject",
        "wrong_domain",
        "merge_duplicate",
        # «Не тот блок»: бизнес-сигнал в технологическом радаре (встреча 21.09, решение 5).
        "wrong_block",
        # «Оценка завышена» (03.10): находка годная, но балл выше, чем она стоит.
        "overrated",
        # Ниже: вердикты прежней шкалы. С экрана убраны (заказчик их не просил),
        # но приём оставлен: в signal_feedback_events уже лежат строки с ними,
        # и запрет сделал бы прошлую разметку невалидной задним числом.
        "needs_better_source",
        "bad_translation",
        "too_generic",
    }
    return verdict if verdict in allowed else None


# Карточки темы за период поиска (30 дней), а не за 3 дня: 17.10 в теме было до 32 таких.
RESEARCH_KNOWN_TITLES = 40


def known_titles_block(known_titles: list[str] | None) -> str:
    """Уже найденное по теме, чтобы поиск искал новое, а не повторы. Это единственное из прошлого, что получает
    поиск (#138, граница данных О-7, решение владельца 03.11): ОС экспертов в его промпт не идёт."""
    known = _dedupe([re.sub(r"\s+", " ", str(title)).strip()[:140] for title in known_titles or [] if str(title).strip()])
    if not known:
        return ""
    return ("Уже есть на радаре по этой теме — не повторяй, ищи новое:\n"
            + "\n".join(f"- {title}" for title in known[:RESEARCH_KNOWN_TITLES]))


def _read_feedback_csv(path: str | Path) -> list[dict[str, str]]:
    text = Path(path).read_text(encoding="utf-8-sig")
    lines = [line for line in text.splitlines() if not line.startswith(",,,,")]
    reader = csv.DictReader(lines)
    return [dict(row) for row in reader if row.get("Комментарий")]


def _dedupe(values: list[str]) -> list[str]:
    seen = set()
    result = []
    for value in values:
        normalized = re.sub(r"\s+", " ", value).strip()
        key = normalized.lower()
        if normalized and key not in seen:
            seen.add(key)
            result.append(normalized)
    return result


def _optional_int(value: Any) -> int | None:
    if value in (None, ""):
        return None
    return int(value)
