"""Замер страниц для второго шага сторожа вёрстки: лента без селекторов и контрольные статьи тем путём, каким собирает
источник. Только сеть и разбор, без базы и без записи: тот же замер идёт на ядре (шаг source-watch) и на воркере NL
(план приходит в задаче сбора, замер уходит в её итоге). Судит по замеру ядро (source_watch_passport).

Лента (листинг и браузер): кандидаты способа сбора, ссылки страницы без селекторов источника в порядке страницы (вне
меню, шапки и подвала, с подписью, похожей на заголовок: общий разбор ссылок сбора), сколько узлов находят селекторы
источника и каркас страницы. Статья: заголовок, дата, начало текста, длина и каркас, теми же функциями, что у сбора:
страница статьи запросом или браузером (листинг, браузер), текст страницы (RSS: заголовок и дату там даёт лента),
пост в превью канала (Telegram).
"""

from __future__ import annotations

import logging
import re
from typing import Any, Callable

from oiltech_digest import source_watch_rules as rules
from oiltech_digest.config import MIN_ARTICLE_TEXT_CHARS, REQUEST_ARTICLE_LIMIT
from oiltech_digest.ingestion import (article_page, dates, http_client, normalize, playwright_parser, request_parser,
                                      telegram_parser, verdicts)
from oiltech_digest.ingestion.request_parser import CandidateLink

logger = logging.getLogger(__name__)

LISTING_STRATEGIES = ("request", "playwright")
ARTICLE_STRATEGIES = ("request", "playwright", "rss", "telegram")
# Ссылок ленты в замере не больше этого: опора смотрит верх страницы, а итог задачи NL не должен разрастаться.
LINKS_LIMIT = 150
# Меню, шапка, подвал и боковая колонка: ссылки там стоят выше ленты на каждой странице сайта, и опора без этого
# фильтра принимала разделы сайта за свежие статьи (замер 30.11: 14 источников из 60 против двух).
_CHROME_TAGS = frozenset({"nav", "header", "footer", "aside"})
_CHROME_RE = re.compile(r"(^|[\s_-])(nav|navbar|navigation|menu|header|footer|breadcrumbs?|sidebar|banner|"
                        r"contentinfo)([\s_-]|$)")
# Индексная страница раздела («/activities/oil/index.html»): раздел сайта, а не статья, хотя по шаблону адреса её не
# отличить (JOGMEC, сухой прогон 30.11).
_INDEX_PAGE_RE = re.compile(r"/(index|default|home|main)\.(html?|php|aspx?|jsp)$", re.IGNORECASE)
_TELEGRAM_POST_RE = re.compile(r"^https?://t\.me/([A-Za-z0-9_]{3,64})/(\d+)/?$", re.IGNORECASE)
_SELECTORS = (("listing", "listing_selector"), ("link", "article_link_selector"), ("date", "article_date_selector"))


def measure(source: dict[str, Any], plan: dict[str, Any], heartbeat: Callable[[], None] | None = None) -> dict:
    """Замер по плану ядра: лента, если plan['listing'], и статьи plan['articles'] ({url, title, published_at}: что
    сохранено у статьи, заголовок и дата карточки для разбора, как у сбора). Сбой одной части не роняет остальные."""
    result: dict[str, Any] = {"version": rules.extraction_version()}
    strategy = (source.get("parse_strategy") or "").strip()
    if plan.get("listing") and strategy in LISTING_STRATEGIES:
        result["listing"] = _guarded(lambda: listing(source), {})
    articles = []
    for item in plan.get("articles") or []:
        if heartbeat is not None:
            heartbeat()
        articles.append(_guarded(lambda item=item: article(source, item), {"url": str(item.get("url") or "")}))
    result["articles"] = articles
    return result


def _guarded(step: Callable[[], dict[str, Any]], extra: dict[str, Any]) -> dict[str, Any]:
    try:
        return step()
    except Exception as exc:  # noqa: BLE001 - сбой замера одной страницы не роняет сторожа и задачу сбора NL
        logger.warning("source-watch: замер упал: %s %s", type(exc).__name__, extra.get("url") or "")
        return {**extra, "status": f"error:{type(exc).__name__}"}


def listing(source: dict[str, Any]) -> dict[str, Any]:
    """Лента так, как её берёт сбор, и та же страница без селекторов источника."""
    url = source.get("listing_url") or source.get("url")
    if not url:
        return {"status": "no_listing_url"}
    if source.get("parse_strategy") == "playwright":
        if not playwright_parser.is_available():
            return {"status": "playwright_unavailable"}
        candidates, content = playwright_parser.render_listing(source, url)
        if not content:
            return {"status": playwright_parser.last_fetch_status() or verdicts.FETCH_FAILED}
    else:
        content = http_client.fetch(url)
        if content is None:
            return {"status": verdicts.FETCH_FAILED}
        candidates = request_parser.extract_candidate_links(source, url, content, limit=REQUEST_ARTICLE_LIMIT)
    doc = normalize.parse_html(content)
    return {"status": "ok", "candidates": [_link(item) for item in candidates],
            "links": page_links(source, url, content, doc), "selector": selector_counts(source, doc),
            "skeleton": rules.skeleton(content)}


def page_links(source: dict[str, Any], url: str, content: bytes | str, doc) -> list[list[Any]]:
    """Ссылки страницы в её порядке, которые общий разбор ссылок сбора (без селекторов источника) счёл бы статьями,
    кроме ссылок меню, шапки и подвала: [адрес, подпись, дата карточки]."""
    bare = {**source, "listing_selector": None, "article_link_selector": None, "article_date_selector": None,
            "listing_strategy": None}
    generic = {normalize.url_key(item.url): item
               for item in request_parser.extract_candidate_links(bare, url, content, limit=10_000)}
    base_href = doc.xpath("string(//base/@href)").strip()
    base = (normalize.absolute_url(url, base_href) if base_href else None) or url
    links, seen = [], set()
    for anchor in doc.xpath("//a[@href]"):
        href = (anchor.get("href") or "").strip()
        if not href or href.startswith(("#", "javascript:", "mailto:")):
            continue
        full = normalize.absolute_url(base, href)
        key = normalize.url_key(full) if full else ""  # битый адрес: пропускается только эта ссылка
        # Ссылка в меню не занимает свой адрес: та же статья ниже, в самой ленте, считается.
        if not key or key in seen or key not in generic or _in_chrome(anchor) or _INDEX_PAGE_RE.search(
                full.split("?", 1)[0]):
            continue
        seen.add(key)
        links.append(_link(generic[key]))
        if len(links) >= LINKS_LIMIT:
            break
    return links


def _in_chrome(node) -> bool:
    for ancestor in node.iterancestors():
        tag = ancestor.tag.lower() if isinstance(ancestor.tag, str) else ""
        if tag in _CHROME_TAGS:
            return True
        marks = " ".join(filter(None, (ancestor.get("class"), ancestor.get("id"), ancestor.get("role")))).lower()
        if marks and _CHROME_RE.search(marks):
            return True
    return False


def selector_counts(source: dict[str, Any], doc) -> dict[str, int]:
    """Сколько узлов находит каждый селектор источника на странице. Селектор блока ленты без узлов сбор молча
    заменяет всей страницей (request_parser), и источник собирает ссылки отовсюду."""
    counts = {}
    for name, key in _SELECTORS:
        selector = (source.get(key) or "").strip()
        if selector:
            counts[name] = len(request_parser._nodes_by_selector(doc, selector))
    return counts


def _link(item: CandidateLink) -> list[Any]:
    return [item.url, (item.title or "")[:160], item.published_at.isoformat() if item.published_at else None]


def article(source: dict[str, Any], item: dict[str, Any]) -> dict[str, Any]:
    """Статья тем путём, каким её взял бы сбор. Заголовок и дата карточки ленты для разбора: сохранённые у статьи."""
    url = str(item.get("url") or "")
    title = str(item.get("title") or "")
    published = dates.as_utc(item.get("published_at"))
    strategy = (source.get("parse_strategy") or "").strip()
    if strategy == "telegram":
        return _telegram_post(url)
    if strategy == "rss":
        return _page_text(url, title, published)
    if strategy not in LISTING_STRATEGIES:
        return {"url": url, "status": "unsupported"}
    if strategy == "playwright" and not playwright_parser.is_available():
        return {"url": url, "status": "playwright_unavailable"}
    fetcher = playwright_parser.render_article if strategy == "playwright" else request_parser.fetch_article
    fetched = fetcher(CandidateLink(url, title, 0, published), source)
    found = fetched.article
    if found is None:
        return {"url": url, "status": fetched.failure or verdicts.FETCH_FAILED, "chars": fetched.text_chars}
    return _record(url, found.get("title"), found.get("published_at"), found.get("raw_text"), fetched.content,
                   ("title", "date", "text"))


def _page_text(url: str, title: str, published) -> dict[str, Any]:
    """RSS: текст страницы статьи тем разбором, что у дозагрузки полного текста; заголовок и дату даёт лента."""
    content = http_client.fetch(url)
    if content is None:
        return {"url": url, "status": verdicts.FETCH_FAILED}
    if request_parser._moved_to_home_page(url, http_client.final_url_of(url)):
        return {"url": url, "status": verdicts.REDIRECTED_HOME}
    _, _, text = article_page.parse_article_page(content, title, url=url, fallback_date=published)
    if len(text) < MIN_ARTICLE_TEXT_CHARS:
        return {"url": url, "status": verdicts.TOO_SHORT, "chars": len(text)}
    return _record(url, None, None, text, content, ("text",))


def _telegram_post(url: str) -> dict[str, Any]:
    """Пост канала: превью канала до этого поста (?before=), тем же разбором постов, что у сбора."""
    match = _TELEGRAM_POST_RE.match(url)
    if not match:
        return {"url": url, "status": "unsupported"}
    channel, post_id = match.groups()
    content = telegram_parser.fetch(f"https://t.me/s/{channel}?before={int(post_id) + 1}")
    if content is None:
        return {"url": url, "status": verdicts.FETCH_FAILED}
    wanted = url.rstrip("/").lower()
    post = next((post for post in telegram_parser.extract_posts(content, limit=100)
                 if post.url.rstrip("/").lower() == wanted), None)
    if post is None:
        return {"url": url, "status": "not_found"}
    return _record(url, post.title, post.published_at, post.text, None, ("title", "date", "text"))


def _record(url: str, title: str | None, published, text: str | None, content, checks) -> dict[str, Any]:
    moment = dates.as_utc(published)
    return {"url": url, "status": "ok", "title": (title or "")[:300],
            "published_at": moment.isoformat() if moment else None, "head": rules.head(text),
            "chars": len(text or ""), "skeleton": rules.skeleton(content), "checks": list(checks)}
