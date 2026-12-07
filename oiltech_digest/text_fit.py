"""Подгонка текста человека (ОС v2): режим агента «Суть и перевод».

Рекомендуемые заголовок и суть из отметки администратора на карточку сами не ложатся: агент берёт текст человека за
основу и приводит его к своим правилам заголовка или сути. Источник правил один с обычной сутью и правкой заголовка
(prompts.SUMMARY_INSTRUCTIONS, TITLE_RULES, TITLE_MAX_CHARS) и с правилами эксперта шагов «Сути и перевода»: когда
правила сути поменяются, подгонка пойдёт по новым без отдельной правки. Ответ: итоговый текст или отказ «не о
публикации».

Задача: вид signal_summary с режимом fit (полоса пересчётов NL, одна на карточку, пока прежняя не выполнена), модель и
уровень рассуждения из настроек контура ОС. Ядро собирает пакет при выдаче (публикация карточки, текст человека,
нынешний текст), воркер без базы зовёт модель, ядро проверяет ответ кодом: правила заголовка (как у правки заголовка),
числа только из публикации или текста человека, имена ещё и из текста карточки (у английской публикации имена по-русски
есть только в переводе «Сути и перевода»). Итог ложится записью правки (вид text_fit) с автором отметки и
отменяется из журнала ОС; в журнале три слоя: текст человека, итог подгонки, текст до подгонки. Расход: стадия
text_fit.
"""

from __future__ import annotations

import re
from typing import Any, Callable

from oiltech_digest import feedback_settings, summary_text
from oiltech_digest.db import feedback_marks_store, feedback_store, repository
from oiltech_digest.db.feedback_marks_store import FIT, TRIGGER
from oiltech_digest.processing import prompts

KIND = "signal_summary"
MODE = "fit"
STAGE = "text_fit"
EVENT = "text_fit"
_TEXT_CHARS = 6000
_FIELDS = (("title", "corrected_title"), ("summary", "corrected_thesis"))

SCHEMA = {"name": "text_fit", "schema": {
    "type": "object", "additionalProperties": False, "required": ["about_publication", "text", "reason"],
    "properties": {"about_publication": {"type": "boolean"}, "text": {"type": "string"},
                   "reason": {"type": "string"}},
}}

_COMMON = """- Числа и имена людей и компаний: только те, что есть в публикации или в тексте эксперта.
- Если текст эксперта не о событии этой публикации (о другом событии, бессмыслица, служебная пометка, вопрос
  коллегам), верни about_publication = false, пустой text и в reason коротко, почему. Иначе about_publication = true,
  а reason пустой.
- Если во входе есть блок domain_glossary, он имеет приоритет: используй preferred_ru буквально и не используй
  forbidden_ru.

Ответ строго по JSON Schema."""

TITLE_INSTRUCTIONS = f"""Ты редактор заголовков нефтегазовых новостей. Во входе публикация (заголовок и начало текста) и
заголовок, который предложил эксперт. Возьми заголовок эксперта за основу и приведи его к правилам заголовка ниже:
смысл и формулировки эксперта сохрани, меняй только то, чего требуют правила. Не заменяй его заголовком издателя и
своим.

Правила заголовка:
- Заголовок называет событие, а не публикацию: кто что сделал. Не длиннее {prompts.TITLE_MAX_CHARS} знаков (около 12
  слов), длиннее нельзя: лишние подробности опусти.
{prompts.TITLE_RULES}
- Без эмодзи и хэштегов, без обрыва в конце.
{_COMMON}"""

SUMMARY_INSTRUCTIONS = f"""Ты отраслевой аналитик нефтесервиса. Во входе публикация и суть, которую написал эксперт.
Возьми суть эксперта за основу и приведи её к правилам, по которым агент пишет суть (они ниже): смысл, порядок и
формулировки эксперта сохрани, сокращай и правь только то, чего требуют правила. Не заменяй её своей сутью.

Правила сути:
{prompts.SUMMARY_INSTRUCTIONS}

Как подгонять:
- Предложений не добавляй: правило о числе предложений задаёт потолок, короткий текст эксперта остаётся коротким.
{_COMMON}"""


# --- Постановка (ядро) ---------------------------------------------------------------------------


def enqueue(signal_id: int) -> dict[str, Any] | None:
    """Задача подгонки текста ждущих отметок карточки: полоса пересчётов, модель и уровень из настроек контура."""
    from oiltech_digest import network_policy

    settings = feedback_settings.current()
    route = network_policy.route_ai_bulk()
    return repository.create_background_job(
        KIND, {"signal_ids": [int(signal_id)], "trigger": TRIGGER, "mode": MODE, "model": settings["fit_model"],
               "reasoning": settings["fit_reasoning"]},
        queue_name=route.queue_name, execution_region=route.execution_region, capability=route.capability)


# --- Пакет (ядро, при выдаче) --------------------------------------------------------------------


def build_payload(job_payload: dict[str, Any]) -> dict[str, Any]:
    """Пакет для воркера без базы: у карточки с ждущей подгонкой публикация, текст человека (последний по каждому полю
    из ждущих отметок), нынешний текст карточки и правила эксперта «Сути и перевода»."""
    from oiltech_digest.db import expert_rules_store

    items = [item for one in job_payload.get("signal_ids") or [] if (item := _item(int(one)))]
    return {"kind": KIND, "mode": MODE, "model": job_payload.get("model"), "reasoning": job_payload.get("reasoning"),
            "items": items, "expert_rules": expert_rules_store.payload_block("summary")}


def _item(signal_id: int) -> dict[str, Any] | None:
    from oiltech_digest.db import signal_card_store
    from oiltech_digest.signal_card_pack import publication_text

    chosen = wanted(signal_id)
    if not chosen["texts"]:
        return None
    card = feedback_store.review_cards([signal_id]).get(signal_id) or {}
    publication = next(iter(signal_card_store.card_inputs([signal_id])), {})
    return {
        "signal_id": signal_id, "event_ids": chosen["event_ids"],
        "fit": {field: text for field, (text, _event) in chosen["texts"].items()},
        "current": {"title": card.get("title_ru") or card.get("title") or "", "summary": card.get("summary") or ""},
        "title": publication_text(publication.get("title"))[:500], "source_name": publication.get("publisher") or "",
        "raw_text": publication_text(publication.get("text"))[:_TEXT_CHARS],
        "signal_category": card.get("signal_category"),
    }


def wanted(signal_id: int) -> dict[str, Any]:
    """Что подгонять у карточки: ждущие отметки и у каждого поля текст последней из них, где он есть."""
    actions = feedback_marks_store.pending_actions(signal_id, FIT)
    event_ids = sorted({int(one) for action in actions for one in action["event_ids"]})
    marks = feedback_marks_store.mark_rows(event_ids)
    texts: dict[str, tuple[str, int]] = {}
    for event_id in event_ids:
        mark = marks.get(event_id) or {}
        for field, column in _FIELDS:
            text = " ".join(str(mark.get(column) or "").split()) if field == "title" else str(
                mark.get(column) or "").strip()
            if text:
                texts[field] = (text, event_id)
    return {"event_ids": event_ids, "texts": texts, "marks": marks}


# --- Вызов модели (воркер, без базы) -------------------------------------------------------------


def process_payload(payload: dict[str, Any], heartbeat: Callable[..., None] | None = None) -> dict[str, Any]:
    """Сторона воркера: по вызову модели на поле (заголовок, суть); ответ модели как есть."""
    from oiltech_digest import expert_rules
    from oiltech_digest.processing.external_ai import StopRequested
    from oiltech_digest.processing.openai_client import output_budget
    from oiltech_digest.processing.pipeline import make_client

    model = str(payload.get("model") or "").strip()
    if not model:
        raise ValueError("signal_summary fit: в задаче нет модели подгонки (настройка контура ОС на ядре)")
    client = make_client()
    rules = payload.get("expert_rules")
    rows: list[dict[str, Any]] = []
    result = {"signal_summary": True, "kind": KIND, "mode": MODE, "expert_rules_version": expert_rules.version(rules),
              "summaries": rows}
    for item in payload.get("items") or []:
        if heartbeat:
            try:
                heartbeat(result)
            except StopRequested:
                result["partial"] = True
                break
        row: dict[str, Any] = {"signal_id": item.get("signal_id"), "event_ids": item.get("event_ids") or []}
        for field in ("title", "summary"):
            if not (item.get("fit") or {}).get(field):
                continue
            try:
                response = client.complete_json(
                    instructions(field, {**item, "expert_rules": rules}), model_input(field, item), SCHEMA,
                    max_output_tokens=output_budget(900, payload.get("reasoning")), model=model,
                    reasoning_effort=payload.get("reasoning"))
            except Exception as exc:  # noqa: BLE001 - одно поле не роняет пачку
                row[field] = {"error": str(exc)[:300]}
                continue
            row[field] = {"answer": response.data, "model": response.model, "input_tokens": response.input_tokens,
                          "output_tokens": response.output_tokens}
        rows.append(row)
    return result


def instructions(field: str, item: dict[str, Any]) -> str:
    """Инструкция подгонки поля с правилами эксперта шага «Сути и перевода» (заголовок или суть) и категории."""
    from oiltech_digest.processing.pipeline import SUMMARY_RULE_STEPS, TITLE_RULE_STEPS, with_expert_rules

    if field == "title":
        return with_expert_rules(TITLE_INSTRUCTIONS, item, TITLE_RULE_STEPS)
    return with_expert_rules(SUMMARY_INSTRUCTIONS, item, SUMMARY_RULE_STEPS)


def model_input(field: str, item: dict[str, Any]) -> str:
    """Вход подгонки: публикация, текст эксперта и нынешний текст карточки; термины словаря, если они есть."""
    from oiltech_digest.processing.domain_glossary import glossary_prompt_block

    label = "Заголовок эксперта" if field == "title" else "Суть эксперта"
    current = "Заголовок карточки сейчас" if field == "title" else "Суть карточки сейчас"
    text = item.get("raw_text") or ""
    base = "\n".join([
        f"Заголовок публикации: {item.get('title') or ''}",
        f"Издатель: {item.get('source_name') or ''}",
        f"Текст публикации: {text[:1500] if field == 'title' else text}",
        f"{current}: {(item.get('current') or {}).get(field) or ''}",
        f"{label}: {(item.get('fit') or {}).get(field) or ''}",
    ])
    glossary = glossary_prompt_block({"title": item.get("title") or "", "raw_text": text, "id": item.get("signal_id")},
                                     limit=8)
    return f"{base}\n\n{glossary}" if glossary else base


# --- Применение (ядро) ---------------------------------------------------------------------------


def apply_result(result: dict[str, Any], *, job_id: int | None, signal_ids: list[Any] | None) -> dict[str, Any]:
    """Сторона ядра: проверить подогнанный текст кодом и положить его записью правки с автором отметки; закрыть
    подгонку у отметок, что вошли в задачу. Сбой модели по полю: часть ждёт следующей попытки."""
    from oiltech_digest import feedback_marks

    expected = {str(one) for one in signal_ids or []}
    rows = [row for row in result.get("summaries") or [] if isinstance(row, dict)
            and str(row.get("signal_id")) in expected]
    feedback_store.record_usage(job_id, [usage for row in rows if (usage := _usage(row))], stage=STAGE)
    applied: dict[str, Any] = {"written": 0, "refused": 0, "errors": []}
    for row in rows:
        signal_id = int(row["signal_id"])
        chosen = wanted(signal_id)
        taken = [one for one in chosen["event_ids"] if one in {int(x) for x in row.get("event_ids") or []
                                                               if isinstance(x, int)}]
        errors = [f"{field}: {row[field]['error']}" for field in ("title", "summary")
                  if isinstance(row.get(field), dict) and row[field].get("error")]
        if errors or not taken:
            applied["errors"] += [{"signal_id": signal_id, "error": "; ".join(errors) or "отметки не из задачи"}]
            continue
        changes, refused = _settle_values(signal_id, row, chosen, taken)
        applied["written"] += sum(len(one) for one in changes.values())
        applied["refused"] += sum(len(one) for one in refused.values())
        feedback_marks.settle(signal_id, FIT, taken, changes=changes, refused=refused)
    return applied


def _settle_values(signal_id: int, row: dict[str, Any], chosen: dict[str, Any],
                   taken: list[int]) -> tuple[dict[int, list[dict[str, Any]]], dict[int, list[dict[str, Any]]]]:
    """Что легло на карточку и что нет, по отметкам: подогнанный текст пишется записью правки той отметки, чей текст
    подгонялся; более ранние отметки того же поля получают «подогнан текст более поздней отметки»."""
    from oiltech_digest import feedback_changes
    from oiltech_digest.db import signal_card_store

    changes: dict[int, list[dict[str, Any]]] = {}
    refused: dict[int, list[dict[str, Any]]] = {}
    closed = feedback_changes.closed_issue_problem(signal_id)
    publication = next(iter(signal_card_store.card_inputs([signal_id])), {})
    card = feedback_store.review_cards([signal_id]).get(signal_id) or {}
    accepted: dict[int, dict[str, str]] = {}
    for field, (human, event_id) in chosen["texts"].items():
        # Более ранние отметки того же поля: в работу идёт текст последней (в этой задаче или в следующей).
        for other in taken:
            mark = chosen["marks"].get(other) or {}
            if other != event_id and str(mark.get(dict(_FIELDS)[field]) or "").strip():
                refused.setdefault(other, []).append(_refused(field, f"подогнан текст более поздней отметки №{event_id}"))
        if event_id not in taken:
            continue
        answer = (row.get(field) or {}).get("answer")
        text, problem = (None, closed) if closed else checked(field, answer, human, publication, card=card)
        if problem:
            refused.setdefault(event_id, []).append(_refused(field, problem))
            continue
        accepted.setdefault(event_id, {})[field] = text
    for event_id, texts in accepted.items():
        mark = chosen["marks"].get(event_id) or {}
        new_event = repository.record_signal_feedback_event(
            None, EVENT, signal_id=signal_id, user_id=mark.get("user_id"), applied=True,
            corrected_title=texts.get("title"), corrected_thesis=texts.get("summary"))
        layers = {field: {"human": chosen["texts"][field][0], "fitted": text,
                          "before": (card.get("title_ru") or card.get("title") or "") if field == "title"
                          else card.get("summary") or ""} for field, text in texts.items()}
        changes.setdefault(event_id, []).append({"field": "correction", "event_id": int(new_event), "fitted": True,
                                                 "title": "title" in texts, "summary": "summary" in texts,
                                                 "layers": layers})
    return changes, refused


def checked(field: str, answer: Any, human: str, publication: dict[str, Any], *,
            card: dict[str, Any]) -> tuple[str | None, str | None]:
    """Подогнанный текст, прошедший проверку кодом, или почему не применено. Числа только из публикации и текста
    эксперта; имена ещё и из карточки (card_text): у английской публикации имена по-русски есть только в переводе
    «Сути и перевода» («Мексиканский залив» из «US Gulf»)."""
    from oiltech_digest.processing import pipeline
    from oiltech_digest.processing.external_ai import _core_glossary
    from oiltech_digest.signal_card_pack import publication_text

    if not isinstance(answer, dict) or not isinstance(answer.get("text"), str):
        return None, "ответ модели не по схеме"
    if answer.get("about_publication") is False:
        reason = " ".join(str(answer.get("reason") or "").split())[:300]
        return None, "текст не о публикации" + (f": {reason}" if reason else "")
    source = f"{publication_text(publication.get('title'))}\n{publication_text(publication.get('text'))}"
    seen = f"{source}\n{human}"
    text = " ".join(answer["text"].split()) if field == "title" else answer["text"].strip()
    text = _core_glossary(text, {"title": publication.get("title") or "", "raw_text": source})
    if not text:
        return None, "модель вернула пустой текст"
    if field == "title" and not pipeline.title_follows_rules(text, publication.get("publisher")):
        return None, f"заголовок не по правилам (до {prompts.TITLE_MAX_CHARS} знаков, без тире, скобок и издания): {text}"
    if field == "summary":
        # Длину сути держит код, как у «Сути и перевода»: длиннее предела: целыми предложениями, без нового вызова.
        text = summary_text.capped(text)
    extra_numbers = sorted(pipeline._numbers(text) - pipeline._numbers(seen))
    if extra_numbers:
        return None, f"числа {', '.join(extra_numbers)} нет ни в публикации, ни в тексте эксперта"
    names = new_names(text, f"{seen}\n{card_text(card)}")
    if names:
        return None, f"имён {', '.join(names)} нет ни в публикации, ни в карточке, ни в тексте эксперта"
    return text, None


def card_text(card: dict[str, Any]) -> str:
    """Текст карточки, из которого подгонка может брать имена: заголовок и суть, как их видят люди (с правками), и текст
    «Сути и перевода», если его правили (original_*: перевод публикации остаётся законным источником имён)."""
    parts = [card.get("title_ru") or card.get("title"), card.get("summary"), card.get("original_title_ru"),
             card.get("original_summary")]
    return "\n".join(dict.fromkeys(str(part) for part in parts if part))


def new_names(text: str, seen: str) -> list[str]:
    """Слова с заглавной буквы, которых нет во входе: по предложениям (первое слово предложения не имя)."""
    from oiltech_digest.processing.pipeline import _new_names

    found: list[str] = []
    for sentence in re.split(r"(?<=[.!?…])\s+", text):
        found += [name for name in _new_names(sentence, seen) if name not in found]
    return found


def _refused(field: str, reason: str) -> dict[str, Any]:
    return {"field": field, "label": "Заголовок" if field == "title" else "Суть", "reason": str(reason)[:500]}


def _usage(row: dict[str, Any]) -> dict[str, Any] | None:
    """Оплаченные вызовы подгонки карточки одной строкой стадии text_fit (заголовок и суть вместе)."""
    from oiltech_digest import config

    tokens_in = tokens_out = 0
    model = None
    for field in ("title", "summary"):
        part = row.get(field) if isinstance(row.get(field), dict) else {}
        try:
            tokens_in += max(0, int(part.get("input_tokens") or 0))
            tokens_out += max(0, int(part.get("output_tokens") or 0))
        except (TypeError, ValueError):
            continue
        model = model or (str(part.get("model") or "")[:100] or None)
    if not tokens_in + tokens_out:
        return None
    price_in, price_out = config.price_for_model(model)
    return {"signal_id": int(row["signal_id"]), "model": model, "input_tokens": tokens_in, "output_tokens": tokens_out,
            "cost_usd": round((tokens_in * price_in + tokens_out * price_out) / 1_000_000, 6)}
