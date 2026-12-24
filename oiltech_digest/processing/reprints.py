"""Перепечатки: одна публикация, разошедшаяся по нескольким изданиям (№21).

Разделение труда между правилом и моделью здесь не вкусовое, а вынужденное:
его продиктовал замер на реальном случае заказчика от 08.09 («все 4 новости об
одном»):

    «Компания» испытала НОВЫЕ буровые установки…      EnergyLand   2327 зн.
    Компания ВНЕДРЯЕТ НОВОЕ ПОКОЛЕНИЕ сейсмических…   ROGTEC       2366 зн.
    Компания испытала РОССИЙСКИЕ буровые установки…   Neftegaz.ru  1026 зн.
    Компания испытала РОССИЙСКИЕ буровые установки…   Neftegaz.ru  3181 зн.

Совпадение значимых слов заголовка между ЭТИМИ парами: от 36% до 78%, по телу
ещё ниже (23-42%). То есть одного порога, который ловит все четыре и не ловит
лишнего, не существует: настоящие дубли размазаны по всей шкале. Это же показала
июльская проба: лексика провалила кейс владельца (0.11-0.47).

Поэтому:

* ПРАВИЛО отвечает за полноту. Оно дешёвое, SQL, без ИИ, и намеренно взято
  широким (порог 35%): его задача: сузить 30 000 статей до десятков пар в сутки,
  а не решать.
* МОДЕЛЬ отвечает за точность, и ей задаётся УЗКИЙ вопрос: «одно ли это
  событие», а не «похожи ли». Свободная формулировка развалилась бы так же, как
  развалился гейт релевантности, когда его спросили про степень вместо
  принадлежности.

Правил два, судья один. Первое сравнивает заголовки (repository.reprint_candidates).
Второе (gist_pairs) ловит пересказ с другим заголовком: сравнивает заголовок вместе с
сутью и общие компании, и смотрит не только ленту, но и находки радара против ленты.

Решение записывается как пометка, а не удаление: заказчик уже видел, как у него
исчезают материалы, и второй раз так делать нельзя.
"""

from __future__ import annotations

import hashlib
import itertools
import logging
from typing import Any

from oiltech_digest import config, signal_dedup, word_forms
from oiltech_digest.db import reprint_store, repository
from oiltech_digest.db.repository import SIGNAL_ORIGIN_FEED, SIGNAL_ORIGIN_RADAR
from oiltech_digest.processing.openai_client import AIResponse, output_budget
from oiltech_digest.processing.prompts import REPRINT_INSTRUCTIONS, REPRINT_SCHEMA

logger = logging.getLogger(__name__)

# Порог взят не из общих соображений, а по нижней границе настоящих дублей в
# случае заказчика (36%) с запасом вниз. Выше: теряем перепечатки, которые он
# видит глазами; ниже, растёт счёт модели, но не ошибка: решает всё равно она.
DEFAULT_MIN_OVERLAP = 0.35
# Порог по русскому заголовку карточки статьи (04.11), как у дедупа радара: основы слов те же
# (word_forms.title_stems). Английская статья и её русский пересказ, переписанный заголовок: из 45 пар ленты,
# которые судья счёл одним событием, исходный заголовок ловил 5, а настоящие дубли лежат и ниже 0,35.
DEFAULT_RU_MIN_OVERLAP = signal_dedup.PAIR_MIN_OVERLAP
# Копии одного издания (то же издание выложило новость второй раз под новым адресом: World Oil, 14.12, bp и Serica
# Energy) идут к судье только при почти одинаковом заголовке: похожие заголовки одного издания чаще разные новости о
# той же компании. Серию с числом в заголовке («Главные новости за 4 декабря») правило не берёт; одинаковые заголовки
# идут к судье, он различает их по тексту и дате. Замер 14.12 на проде за 7 дней: 4 настоящие копии сходятся на 0,83 и
# 1,0, сводки «Главные новости среды: топ-10» разных дней на 0,6.
DEFAULT_SAME_SOURCE_MIN_OVERLAP = 0.7
DEFAULT_MAX_DAYS = 5
# Второе правило: доля общих основ у заголовков с сутью. Замер на проде по постам канала за 14-24.12: 17 новостей вышли
# по два-три раза, это 29 пар; заголовки из них показали судье одну. Сходство сути от 0,18 находит 26 пар, вместе с
# меньшим порогом при общей компании 28, и сходятся все 17 новостей. Издания берут новость друг у друга несколько дней,
# поэтому срок длиннее, чем у похожих заголовков.
GIST_MIN_OVERLAP = 0.18
GIST_MIN_OVERLAP_SAME_COMPANY = 0.12
GIST_MAX_DAYS = 7
BODY_LIMIT = 2500


def full_band(min_overlap: float, max_overlap: float) -> bool:
    """Обычная сверка, а не прицельная проверка полосы сходства заголовков: только она смотрит и суть."""
    return max_overlap >= 1 and min_overlap <= DEFAULT_MIN_OVERLAP


def find_candidates(days: int = 14, min_overlap: float = DEFAULT_MIN_OVERLAP,
                    max_days_apart: int = DEFAULT_MAX_DAYS, limit: int = 200,
                    max_overlap: float = 1.0, ru_min_overlap: float | None = DEFAULT_RU_MIN_OVERLAP,
                    same_source_min_overlap: float | None = DEFAULT_SAME_SOURCE_MIN_OVERLAP) -> list[dict]:
    """Пары-кандидаты: близкие даты, пересечение значимых слов исходного или русского заголовка; у обычной сверки
    (full_band) ещё и пары с похожей сутью (gist_pairs).

    Копии одного издания: только при почти одинаковом заголовке (same_source_min_overlap) и не серия. В июле
    схлопывание по одному заголовку, без судьи, уничтожило сотни статей серийных сводок («Топ-10 новостей дня»):
    серию правило не берёт, остальное решает судья по тексту.
    """
    found = repository.reprint_candidates(
        days=days, min_overlap=min_overlap, max_overlap=max_overlap,
        max_days_apart=max_days_apart, limit=limit, ru_min_overlap=ru_min_overlap,
        same_source_min_overlap=same_source_min_overlap,
    )
    if full_band(min_overlap, max_overlap):
        known = reprint_store.judged_pairs(days) | {(int(one["a_id"]), int(one["b_id"])) for one in found}
        found += gist_pairs(reprint_store.cards(days), known=known)
        # Порядок не связан с силой сходства, как у первого правила: под лимит не должны попадать одни очевидные пары.
        found.sort(key=lambda one: hashlib.md5(f"{one['a_id']}:{one['b_id']}".encode()).hexdigest())
    return found[:limit]


def gist_pairs(cards: list[dict[str, Any]], *, known: set[tuple[int, int]]) -> list[dict[str, Any]]:
    """Пары карточек разных изданий с похожей сутью, не дальше GIST_MAX_DAYS дней: при общей компании порог ниже.
    known: пары, которые судья уже видел или увидит. Две находки радара между собой не сверяются: их сводит прогон
    радара. Находка с лентой сверяется, когда обе оценены: судится пара один раз, а кому остаться, решает ступень
    (mark_same_event)."""
    seen = [(card, word_forms.title_stems(card["gist"]), signal_dedup.company_keys(card)) for card in cards]
    found = []
    for (one, stems, firms), (other, other_stems, other_firms) in itertools.combinations(seen, 2):
        (a_id, a_title), (b_id, b_title) = sorted((int(card["ref"]), card["title"]) for card in (one, other))
        if b_id < 0 or (a_id, b_id) in known or (one["source_id"] and one["source_id"] == other["source_id"]) \
                or (a_id < 0 and not (one["scored"] and other["scored"])) \
                or abs(one["day"] - other["day"]).total_seconds() > GIST_MAX_DAYS * 86400:
            continue
        overlap = signal_dedup.overlap(stems, other_stems)
        if overlap >= (GIST_MIN_OVERLAP_SAME_COMPANY if firms & other_firms else GIST_MIN_OVERLAP):
            found.append({"a_id": a_id, "b_id": b_id, "a_title": a_title, "b_title": b_title,
                          "overlap": round(overlap, 3)})
    return found


class ReprintSetupError(ValueError):
    """Модель судьи не задана: задача падает с понятной причиной до первого вызова."""


def configured_model() -> str:
    """Модель судьи: явная настройка OPENAI_REPRINT_MODEL, без отката на модель ленты (спека #128, история 48).

    До 03.11 судья молча шёл на OPENAI_MODEL (gpt-5-mini, её снимают 11.12.2026). Сбой пары считается «разными
    событиями», поэтому без модели прогон выглядел бы зелёным, а перепечатки копились бы в ленте: падаем сразу."""
    if not config.OPENAI_REPRINT_MODEL:
        raise ReprintSetupError("OPENAI_REPRINT_MODEL не задан: модель ленты судья перепечаток не берёт")
    return config.OPENAI_REPRINT_MODEL


def judge_pair(left: dict, right: dict, client, rules_block: Any = None) -> AIResponse:
    """Спросить модель, одно ли это событие. Тела режем: решение принимается по
    факту, а не по объёму, и длинный хвост только удорожает вызов. rules_block: правила эксперта «Дедупа» (#190),
    все с пометкой категории; правил нет: инструкция прежняя."""
    from oiltech_digest import expert_rules

    return client.complete_json(
        expert_rules.with_rules(REPRINT_INSTRUCTIONS, rules_block, every_category=True),
        _pair_prompt(left, right),
        REPRINT_SCHEMA,
        max_output_tokens=output_budget(700, config.OPENAI_REPRINT_REASONING),
        model=configured_model(),
        reasoning_effort=config.OPENAI_REPRINT_REASONING,
    )


def review_candidates(candidates: list[dict], client, *, dry_run: bool = True) -> dict[str, Any]:
    """Прогнать кандидатов через судью и, если не сухой прогон, записать решения и расход."""
    configured_model()
    stats = {"checked": 0, "reprints": 0, "distinct": 0, "errors": 0, "skipped": 0}
    decisions: list[dict[str, Any]] = []
    usage: list[dict[str, Any]] = []
    for pair in candidates:
        left = reprint_store.publication(int(pair["a_id"]))
        right = reprint_store.publication(int(pair["b_id"]))
        if left is None or right is None:
            continue
        stats["checked"] += 1
        try:
            response = judge_pair(left, right, client)
        except Exception as exc:  # noqa: BLE001 - одна пара не валит прогон
            logger.warning("reprint_judge_failed a=%s b=%s: %s", pair["a_id"], pair["b_id"], exc)
            stats["errors"] += 1
            continue
        usage.append({"model": response.model, "input_tokens": response.input_tokens,
                      "output_tokens": response.output_tokens})

        same = bool(response.data.get("same_event"))
        reason = str(response.data.get("reason") or "")[:500]
        if not same:
            stats["distinct"] += 1
            decisions.append({**pair, "same_event": False, "reason": reason})
            continue

        primary_id = _resolve_primary(response.data.get("primary_id"), left, right)
        duplicate_id = int(right["id"]) if primary_id == int(left["id"]) else int(left["id"])
        stats["reprints"] += 1
        decisions.append({
            **pair, "same_event": True, "primary_id": primary_id,
            "duplicate_id": duplicate_id, "reason": reason,
        })
        if not dry_run:
            try:
                mark_same_event(duplicate_id, primary_id, similarity=pair.get("overlap"), reason=reason,
                                model=response.model)
            except ValueError as exc:
                # Инварианты пометки отбивают одну пару, а не весь прогон.
                logger.warning("reprint_mark_skipped a=%s b=%s: %s",
                               pair["a_id"], pair["b_id"], exc)
                stats["skipped"] += 1
                stats["reprints"] -= 1
    if not dry_run:
        repository.record_reprint_usage(None, usage)
    return {"stats": stats, "decisions": decisions, "dry_run": dry_run}


def mark_same_event(duplicate_id: int, primary_id: int, *, similarity: Any, reason: str | None,
                    model: str | None) -> None:
    """Записать «одно событие»: у события остаётся одна карточка. Сходятся не статьи, а карточки, под которыми они стоят
    в витрине: третий пересказ присоединяется ко всей группе.

    Кто остаётся. Ступень балла важнее полноты: за полной, но слабой или ещё не оценённой статьёй событие ушло бы из
    канала и из списка сильных. Ступени равны: та, что полнее (primary_id). Сильную карточку за слабой не прячем
    никогда: если главной ей быть нельзя, остаются обе. Главной не становится карточка другого месяца (событие ушло бы
    из витрины своего) и находка радара над статьёй ленты: статью держит ещё и своя пометка, и вдвоём с ней склейка
    карточек могла бы спрятать обе. ValueError: не записано, пара остаётся двумя карточками."""
    found = reprint_store.standing([duplicate_id, primary_id])
    copy, main = found.get(int(duplicate_id)), found.get(int(primary_id))
    if copy is None or main is None:
        if min(int(duplicate_id), int(primary_id)) < 0:
            raise ValueError(f"карточки пары {duplicate_id} и {primary_id} нет")
        repository.mark_article_reprint(article_id=duplicate_id, primary_id=primary_id, similarity=similarity,
                                        reason=reason, decided_by="ai", model=model)
        return
    if copy.signal_id == main.signal_id:
        return
    if main.origin != SIGNAL_ORIGIN_FEED:
        copy, main = main, copy
    if main.origin != SIGNAL_ORIGIN_FEED or copy.origin not in (SIGNAL_ORIGIN_FEED, SIGNAL_ORIGIN_RADAR):
        # Две находки радара сводит его прогон, а карточку материала коллеги сверка не трогает: статью мог склеить с ней
        # человек.
        raise ValueError(f"карточки {copy.signal_id} и {main.signal_id} сверка не склеивает")
    if copy.origin == SIGNAL_ORIGIN_RADAR:
        if copy.rank < main.rank:
            raise ValueError(f"находка радара {copy.signal_id} сильнее карточки ленты {main.signal_id}: остаются обе")
        if not reprint_store.hide_radar(copy, main, reason):
            raise ValueError(f"находку радара {copy.signal_id} разобрал человек: не прячем")
        return
    if copy.rank < main.rank:
        if copy.month != main.month:
            raise ValueError(f"карточка {copy.signal_id} сильнее {main.signal_id}, но другого месяца: остаются обе")
        copy, main = main, copy
        reason = "главная с более высокой ступенью балла" + (f"; судья: {reason}" if reason else "")
    repository.mark_article_reprint(article_id=copy.article_id, primary_id=main.article_id, similarity=similarity,
                                    reason=reason, decided_by="ai", model=model)


def resolve_primary(raw: Any, a_id: int, a_len: int, b_id: int, b_len: int) -> int:
    """Главная копия: та, что полнее как самостоятельный материал (если ступени балла равны: mark_same_event).

    ЕДИНСТВЕННОЕ место этого правила: раньше оно жило двумя копиями: здесь и в
    external_ai.apply_reprint_review_result, и молча разъехалось бы при первой
    же правке.

    Ответ модели принимаем, только если это один из двух наших id: с посторонним
    числом мы пометили бы дублем не ту статью. Иначе решаем длиной: в случае
    заказчика копии были 1026, 2327, 2366 и 3181 знак, и короткая оказалась
    обрывком с дефектом склейки заголовка.
    """
    try:
        candidate = int(raw)
    except (TypeError, ValueError):
        candidate = 0
    if candidate in (int(a_id), int(b_id)):
        return candidate
    return int(a_id) if int(a_len) >= int(b_len) else int(b_id)


def _resolve_primary(raw: Any, left: dict, right: dict) -> int:
    return resolve_primary(
        raw,
        int(left["id"]), len(left.get("raw_text") or ""),
        int(right["id"]), len(right.get("raw_text") or ""),
    )


def _pair_prompt(left: dict, right: dict) -> str:
    return "\n".join([
        _one(left, "A"),
        "",
        _one(right, "B"),
    ])


def _one(article: dict, label: str) -> str:
    text = (article.get("raw_text") or "")[:BODY_LIMIT]
    return "\n".join([
        f"[{label}] id: {article.get('id')}",
        f"источник: {article.get('source_name') or ''}",
        f"дата: {article.get('published_at') or ''}",
        f"заголовок: {article.get('title') or ''}",
        f"текст: {text}",
    ])
