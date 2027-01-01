"""Разбор чужой страницы в отдельном процессе, который можно прервать.

Страницы с Mac принимает процесс API, а разметку пишет чужой сайт. На нарочно испорченной странице обход дерева и
регулярные выражения идут минутами (80 тысяч знаков `&lt;` разбирались 22 секунды), и всё это время платформа не отвечала бы
никому. Отдельный процесс, который не уложился в срок, снимают, а страница считается неразобранной. Секретов и базы у него
нет: окружение пустое, наружу идёт только разобранное.

Сам процесс: `python -m oiltech_digest.ingestion.page_process`, задание и ответ в JSON через stdin и stdout. Разбор тот же, что у
остального сбора (request_parser).
"""

from __future__ import annotations

import base64
from dataclasses import asdict
from datetime import datetime
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import threading
from typing import Any

from oiltech_digest.ingestion import dates, request_parser
from oiltech_digest.ingestion.verdicts import ArticleFetch

logger = logging.getLogger(__name__)

# Обычная страница разбирается за доли секунды, запуск процесса занимает около половины секунды.
SECONDS = 20
# Самые длинные статьи этих сайтов около 60 тысяч знаков. Дальше текст читают фильтры платформы, на длинном они медленные.
MAX_TEXT_CHARS = 100_000
MAX_TITLE_CHARS = 500
_ROOT = Path(__file__).resolve().parents[2]
# Страницы одна за другой: программа больше одной и не шлёт, а чужой запрос с её ключом не займёт всё ядро.
_busy = threading.Lock()


class Unreadable(RuntimeError):
    """Страница не разобралась: не уложилась в срок или уронила разбор."""


class Busy(RuntimeError):
    """Ещё разбирается прошлая страница."""


def candidate_links(source: dict, url: str, body: bytes, limit: int) -> list[request_parser.CandidateLink]:
    """request_parser.extract_candidate_links в отдельном процессе."""
    found = _ask({"source": _plain(source), "url": url, "limit": limit}, body)
    return [request_parser.CandidateLink(**{**one, "published_at": dates.as_utc(one["published_at"])}) for one in found]


def article(source: dict, candidate: request_parser.CandidateLink, body: bytes, final_url: str | None) -> ArticleFetch:
    """request_parser.article_from_page в отдельном процессе."""
    got = _ask({"source": _plain(source), "candidate": asdict(candidate), "final_url": final_url}, body)
    if got["article"]:
        got["article"]["published_at"] = dates.as_utc(got["article"]["published_at"])
    return ArticleFetch(**got)


def _plain(source: dict) -> dict:
    """Строка источника без дат базы: разбору нужны селекторы, категория и номер."""
    return {key: value for key, value in source.items() if value is None or isinstance(value, (str, int, float))}


def _iso(value: Any) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError(f"не для JSON: {type(value).__name__}")


def _ask(task: dict, body: bytes) -> Any:
    if not _busy.acquire(blocking=False):
        raise Busy
    try:
        done = subprocess.run(
            [sys.executable, "-m", __name__], timeout=SECONDS, capture_output=True, cwd=_ROOT,
            input=json.dumps({**task, "body": base64.b64encode(body).decode("ascii")}, default=_iso).encode("utf-8"),
            env={"PATH": os.environ.get("PATH", ""), "PYTHONIOENCODING": "utf-8"})
    except subprocess.TimeoutExpired:
        raise Unreadable(f"не разобралась за {SECONDS} с") from None
    finally:
        _busy.release()
    if done.returncode != 0:
        raise Unreadable(done.stderr.decode("utf-8", "replace").strip()[-300:] or f"код {done.returncode}")
    return json.loads(done.stdout)


def _work(task: dict) -> Any:
    source, body = task["source"], base64.b64decode(task["body"])
    if "candidate" not in task:
        found = request_parser.extract_candidate_links(source, task["url"], body, limit=task["limit"])
        return [{**asdict(one), "title": one.title[:MAX_TITLE_CHARS]} for one in found]
    wanted = task["candidate"]
    candidate = request_parser.CandidateLink(**{**wanted, "published_at": dates.as_utc(wanted["published_at"])})
    got = request_parser.article_from_page(candidate, source, body, task["final_url"])
    article = got.article and {**got.article, "raw_text": got.article["raw_text"][:MAX_TEXT_CHARS]}
    return {"article": article, "failure": got.failure, "title": got.title[:MAX_TITLE_CHARS], "text_chars": got.text_chars,
            "detail": got.detail}


if __name__ == "__main__":
    json.dump(_work(json.load(sys.stdin)), sys.stdout, default=_iso, ensure_ascii=False)
