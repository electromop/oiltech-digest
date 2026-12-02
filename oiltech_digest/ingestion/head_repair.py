"""Починка начала текста уже собранных статей: меню, шапка и контакты для прессы в начале (article_heads).

Сторож вёрстки 01.12 нашёл у шести источников одно начало текста у разных статей. Разбор исправлен, здесь починка
строк в базе тем же порядком, что у починки дат: сухой прогон даёт поимённый план «id, было, стало», записывается
ровно он, без новой перекачки: владелец согласует список, и между согласованием и записью он не меняется.

Новое начало:
- строки контактов в начале сохранённого текста срезаются по самому тексту, страница не нужна (Wood Mackenzie
  собирается браузером на зарубежном воркере, с ядра её страницы не открываются);
- иначе новый разбор страницы тем же путём, что у сбора. В план статья идёт, только если начало другое, новый текст
  про заголовок и целиком есть в сохранённом вместе с отрезанным хвостом, буква в букву и цифра в цифру: уходит
  обвязка страницы, своего текста не прибавляется. Страница, которую сайт поправил после сбора, в план не идёт.
  Что срезано в начале и в конце, план показывает; срез со связным текстом помечен к ручной проверке.

Записывается текст (хвост режется заново тем же правилом повторов, что при сборе) и хэш тела; статусы дозагрузки не
трогаются, страница статьи заново не качалась. Перерасчёт сути платный: после записи, статьям за последние дни (не
больше двух недель), принятым «Отбором», в открытых месяцах, мимо выпуска (fulltext_recompute.enqueue_after_body).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
from pathlib import Path
import time
from typing import Any, Callable

from oiltech_digest import config
from oiltech_digest.db import article_tail_store, repository
from oiltech_digest.ingestion import article_heads, article_tails, normalize
from oiltech_digest.ingestion.article_page import parse_article_page
from oiltech_digest.source_watch_rules import head, head_key

logger = logging.getLogger(__name__)

CONTACTS, PAGE = "contacts", "page"
# Платный перерасчёт сути только за две недели (правило владельца).
MAX_REPROCESS_DAYS = 14
_EDGE_CHARS = 100
_PROSE_PART_CHARS = 60


@dataclass(frozen=True)
class HeadDecision:
    article_id: int
    source_id: int | None
    source: str | None
    action: str  # change | skip
    how: str | None  # contacts | page
    reason: str
    url: str
    collected_at: str | None
    old_chars: int
    new_chars: int
    old_head: str
    new_head: str
    cut_start_chars: int = 0
    cut_start: str = ""
    cut_end_chars: int = 0
    cut_end: str = ""
    flags: list[str] = field(default_factory=list)


def _letters(text: str) -> tuple[str, list[int]]:
    """Буквы и цифры текста подряд строчными и где каждая стоит в тексте: так сравниваются текст страницы и
    сохранённый."""
    letters, positions = [], []
    for index, char in enumerate(text or ""):
        if char.isalnum():
            lowered = char.lower()
            letters.append(lowered)
            positions.extend([index] * len(lowered))
    return "".join(letters), positions


def text_hash(text: str | None) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def _has_prose(text: str) -> bool:
    """В куске есть абзац с предложением: срезан текст, а не меню, подвал или ссылки."""
    return any(len(part.strip()) >= _PROSE_PART_CHARS and (
        part.strip().endswith((".", "!", "?", "…", "»", "。")) or article_tails._SENTENCE_BREAK_RE.search(part))
        for part in text.split("\n\n"))


def _cuts(stored: str, new: str) -> tuple[str, str] | None:
    """Что срезано от сохранённого текста в начале и в конце, если новый текст целиком в нём; иначе None."""
    stored_letters, positions = _letters(stored)
    new_letters, _ = _letters(new)
    index = stored_letters.find(new_letters) if new_letters else -1
    if index < 0:
        return None
    first, last = positions[index], positions[index + len(new_letters) - 1]
    # Кавычки и точки вплотную к краю нового текста его же: «НОВАТЭК» в начале, точка в конце.
    while first > 0 and not stored[first - 1].isspace() and not stored[first - 1].isalnum():
        first -= 1
    while last + 1 < len(stored) and not stored[last + 1].isspace() and not stored[last + 1].isalnum():
        last += 1
    return stored[:first], stored[last + 1:]


def plan_head(article: dict[str, Any], fetch_fn: Callable[[str], bytes | str | None]) -> tuple[HeadDecision, str]:
    """Решение по одной статье и новый текст (пустой, если не меняем). Страница качается, только если начало не
    чинится по самому тексту."""
    old = str(article.get("raw_text") or "")
    stored = old + str(article.get("text_tail") or "")
    title, url = str(article.get("title") or ""), str(article.get("url") or "")

    def decision(action: str, how: str | None, reason: str, new: str = "",
                 cuts: tuple[str, str] = ("", "")) -> tuple[HeadDecision, str]:
        collected = article.get("collected_at")
        start, end = cuts
        flags = [name for name, piece in (("text cut at start", start), ("text cut at end", end)) if _has_prose(piece)]
        item = HeadDecision(int(article["id"]), article.get("source_id"), article.get("source_name"), action, how,
                            reason, url, collected.isoformat() if isinstance(collected, datetime) else collected,
                            len(old), len(new), old[:160].replace("\n", " "), new[:160].replace("\n", " "),
                            len(start), start[:_EDGE_CHARS].replace("\n", " "), len(end),
                            end[-_EDGE_CHARS:].replace("\n", " "), flags if action == "change" else [])
        return item, (new if action == "change" else "")

    cut = article_heads.cut_leading_contacts(old)
    if cut != old:
        # Хвост, отрезанный при записи, остаётся: запись режет его заново тем же правилом.
        new = cut + str(article.get("text_tail") or "")
        return decision("change", CONTACTS, "contacts cut from stored text", new, (old[:len(old) - len(cut)], ""))
    try:
        content = fetch_fn(url)
    except Exception as exc:  # noqa: BLE001 - одна статья не валит починку
        logger.warning("head_repair fetch failed article=%s: %s", article.get("id"), exc)
        content = None
    if not content:
        return decision("skip", None, "page not downloaded")
    _, _, new = parse_article_page(content, title, url=url)
    if len(new) < config.MIN_ARTICLE_TEXT_CHARS:
        return decision("skip", PAGE, "new text too short", new)
    if head_key(head(new)) == head_key(head(old)):
        return decision("skip", PAGE, "same start", new)
    if not normalize.title_matches_body(title, new):
        return decision("skip", PAGE, "new text does not match title", new)
    cuts = _cuts(stored, new)
    if cuts is None:
        return decision("skip", PAGE, "page text differs from stored", new)
    return decision("change", PAGE, "start without page chrome", new, cuts)


def repair_heads(articles: list[dict[str, Any]], *, fetch_fn: Callable[[str], bytes | str | None] | None = None,
                 pause_seconds: float = 0.5) -> dict[str, Any]:
    """Сухой прогон: план новых начал текста и отчёт по каждой статье. В базу не пишет."""
    if fetch_fn is None:
        from oiltech_digest.ingestion.http_client import fetch as fetch_fn  # noqa: PLW0127
    changes: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for article in articles:
        item, new = plan_head(article, fetch_fn)
        if item.action == "change":
            changes.append({**asdict(item), "old_hash": text_hash(article.get("raw_text")), "new_text": new})
        else:
            skipped.append(asdict(item))
        if pause_seconds and (item.how == PAGE or item.reason == "page not downloaded"):
            time.sleep(pause_seconds)
    stats: dict[str, int] = {}
    for item in changes + skipped:
        key = f"{item['action']}:{item['reason']}"
        stats[key] = stats.get(key, 0) + 1
    return {"checked": len(articles), "changed": len(changes), "stats": dict(sorted(stats.items())),
            "flagged": sum(1 for item in changes if item["flags"]), "changes": changes, "skipped": skipped}


def load_plan(path: str | Path) -> list[dict[str, Any]]:
    """Замены из файла сухого прогона (`--save-plan`). Не план: ValueError."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        changes = data["changes"]
        for item in changes:
            int(item["article_id"]), str(item["old_hash"]), str(item["new_text"])
        return changes
    except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"{path}: не план repair-article-heads ({type(exc).__name__}: {exc})") from exc


def _write(conn, article_id: int, new: str) -> None:
    kept, tail = article_tail_store.split_article_text(conn, article_id, new)
    conn.execute(
        "UPDATE articles SET raw_text = %s, text_tail = %s, body_hash = %s, text_truncated = %s, updated_at = now() "
        "WHERE id = %s",
        (kept, tail, normalize.compute_body_hash(new), normalize.is_truncated(new), article_id),
    )


def apply_plan(changes: list[dict[str, Any]]) -> dict[str, Any]:
    """Записать план. Текст пишется, только если он всё тот же, что в сухом прогоне (иначе это новый список и новое
    согласование): сверка и запись под блокировкой строки в одной транзакции. Статья, которую этот план уже записал
    (повтор после сбоя), второй раз не пишется и в «не записано» не идёт."""
    written: list[int] = []
    already: list[int] = []
    not_written: list[int] = []
    for item in changes:
        article_id, new = int(item["article_id"]), str(item["new_text"])
        with repository.get_connection() as conn:
            row = conn.execute("SELECT raw_text, text_tail FROM articles WHERE id = %s FOR UPDATE",
                               (article_id,)).fetchone()
            if row is not None and text_hash(row[0]) == item["old_hash"]:
                _write(conn, article_id, new)
                written.append(article_id)
            elif row is not None and _letters((row[0] or "") + (row[1] or ""))[0] == _letters(new)[0]:
                already.append(article_id)
            else:
                not_written.append(article_id)
            conn.commit()
    return {"planned": len(changes), "written_ids": written, "already_written_ids": already,
            "not_written_ids": not_written}


def recent_ids(changes: list[dict[str, Any]], ids: list[int], days: int, now: datetime | None = None) -> list[int]:
    """Статьи из `ids`, собранные за последние `days` дней: только им положен платный перерасчёт сути."""
    if days <= 0:
        return []
    since = (now or datetime.now(timezone.utc)) - timedelta(days=days)
    wanted = set(ids)
    recent = []
    for item in changes:
        collected = item.get("collected_at")
        moment = datetime.fromisoformat(collected) if collected else None
        if int(item["article_id"]) in wanted and moment is not None and moment >= since:
            recent.append(int(item["article_id"]))
    return recent
