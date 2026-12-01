"""Починка начала текста уже собранных статей: меню, шапка и контакты для прессы в начале (article_heads).

Сторож вёрстки 01.12 нашёл у шести источников одно начало текста у разных статей. Разбор исправлен, здесь починка
строк в базе тем же порядком, что у починки дат: сухой прогон даёт поимённый план «id, было, стало», записывается
ровно он, без новой перекачки: владелец согласует список, и между согласованием и записью он не меняется.

Новое начало:
- строки контактов в начале сохранённого текста срезаются по самому тексту, страница не нужна (Wood Mackenzie
  собирается браузером на зарубежном воркере, с ядра её страницы не открываются);
- иначе новый разбор страницы тем же путём, что у сбора. В план статья идёт, только если начало другое, новый текст
  про заголовок и целиком есть в сохранённом (вместе с отрезанным хвостом): уходит обвязка страницы, своего текста не
  прибавляется. Страница, которую сайт поправил после сбора, в план не идёт.

Записывается текст (хвост режется заново тем же правилом повторов, что при сборе) и хэш тела. Перерасчёт сути
платный: только по флагу, только статьям последних дней, принятым «Отбором», в открытых месяцах, мимо выпуска
(fulltext_recompute.enqueue_after_body).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
from pathlib import Path
import re
import time
from typing import Any, Callable

from oiltech_digest import config
from oiltech_digest.db import repository
from oiltech_digest.ingestion import article_heads, normalize
from oiltech_digest.ingestion.article_page import parse_article_page
from oiltech_digest.source_watch_rules import head, head_key

logger = logging.getLogger(__name__)

CONTACTS, PAGE = "contacts", "page"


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


def _letters(text: str) -> str:
    """Буквы текста подряд, без пробелов, знаков и цифр: так сравниваются текст страницы и сохранённый."""
    return re.sub(r"[\W\d_]+", "", (text or "").lower())


def text_hash(text: str | None) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def plan_head(article: dict[str, Any], fetch_fn: Callable[[str], bytes | str | None]) -> tuple[HeadDecision, str]:
    """Решение по одной статье и новый текст (пустой, если не меняем). Страница качается, только если начало не
    чинится по самому тексту."""
    old = str(article.get("raw_text") or "")
    title, url = str(article.get("title") or ""), str(article.get("url") or "")

    def decision(action: str, how: str | None, reason: str, new: str = "") -> tuple[HeadDecision, str]:
        collected = article.get("collected_at")
        item = HeadDecision(int(article["id"]), article.get("source_id"), article.get("source_name"), action, how,
                            reason, url, collected.isoformat() if isinstance(collected, datetime) else collected,
                            len(old), len(new), old[:160].replace("\n", " "), new[:160].replace("\n", " "))
        return item, (new if action == "change" else "")

    cut = article_heads.cut_leading_contacts(old)
    if cut != old:
        return decision("change", CONTACTS, "contacts cut from stored text", cut)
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
    if _letters(new) not in _letters(old + str(article.get("text_tail") or "")):
        return decision("skip", PAGE, "page text differs from stored", new)
    return decision("change", PAGE, "start without page chrome", new)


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
            "changes": changes, "skipped": skipped}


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


def apply_plan(changes: list[dict[str, Any]]) -> dict[str, Any]:
    """Записать план: текст статьи пишется, только если он всё тот же, что в сухом прогоне (иначе это новый список и
    новое согласование)."""
    written: list[int] = []
    for item in changes:
        article_id = int(item["article_id"])
        with repository.get_connection() as conn:
            row = conn.execute("SELECT raw_text FROM articles WHERE id = %s", (article_id,)).fetchone()
        if row is None or text_hash(row[0]) != item["old_hash"]:
            continue
        new = str(item["new_text"])
        repository.update_article_full_text(article_id, new, normalize.is_truncated(new), "ok", "lxml")
        written.append(article_id)
    done = set(written)
    return {"planned": len(changes), "written_ids": written,
            "not_written_ids": [int(item["article_id"]) for item in changes if int(item["article_id"]) not in done]}


def recent_ids(changes: list[dict[str, Any]], written: list[int], days: int,
               now: datetime | None = None) -> list[int]:
    """Записанные статьи, собранные за последние `days` дней: только им положен платный перерасчёт сути."""
    if days <= 0:
        return []
    since = (now or datetime.now(timezone.utc)) - timedelta(days=days)
    done = set(written)
    recent = []
    for item in changes:
        collected = item.get("collected_at")
        moment = datetime.fromisoformat(collected) if collected else None
        if int(item["article_id"]) in done and moment is not None and moment >= since:
            recent.append(int(item["article_id"]))
    return recent
