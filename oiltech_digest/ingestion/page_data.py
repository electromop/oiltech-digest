"""Статья, которую страница сайта рисует скриптом: текст берём там же, где его берёт сама страница.

В коде страницы новости QatarEnergy текста нет, её скрипт спрашивает текст обычным запросом у открытой службы того же
сайта. Сбор делает тот же запрос, а ответ складывает в простую страницу, которую дальше читает общий разбор
(article_page). Адресом статьи остаётся адрес страницы: его открывает человек.
"""

from __future__ import annotations

from html import escape
import json
from typing import Any
from urllib.parse import parse_qsl, urlsplit

_QATAR_HOST = "qatarenergy.qa"
# Язык 1033: английская версия новости.
_QATAR_DETAILS = "https://www.qatarenergy.qa/_vti_bin/QPInternetService.svc/GetNewsDetails/1033/{item}"


def data_url(url: str | None) -> str | None:
    """Откуда брать текст статьи вместо её страницы; None: страница обычная, текст в ней самой."""
    parts = urlsplit(url or "")
    host = (parts.hostname or "").lower().removeprefix("www.")
    if host != _QATAR_HOST or not parts.path.lower().endswith("/newsdetails.aspx"):
        return None
    item = next((value for key, value in parse_qsl(parts.query) if key.lower() == "itemid"), "")
    return _QATAR_DETAILS.format(item=item) if item.isdigit() else None


def as_page(content: bytes | str) -> bytes:
    """Ответ службы страницей статьи. Ответ не разобрался: страница пустая, и сбор скажет «текст короче порога»."""
    try:
        data = json.loads(content)
    except (ValueError, TypeError):
        data = None
    if not isinstance(data, dict):
        return b"<html><body></body></html>"
    title, body = _text(data.get("Title")), _text(data.get("Description"))
    published = data.get("PublicationDate")
    day = _text(published.get("RFCDateTime")) if isinstance(published, dict) else ""
    return (f'<html><head><meta charset="utf-8"><meta property="og:title" content="{escape(title)}">'
            f'<meta property="article:published_time" content="{escape(day)}"></head>'
            f"<body><article><h1>{escape(title)}</h1><div>{body}</div></article></body></html>").encode("utf-8")


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""
