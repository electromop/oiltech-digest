"""Сбор с Mac: страницы сайтов, которые отказывают сетям хостинга, приносит программа на компьютере администратора.

Программа только носит страницы (scripts/mac-collector). Решает ядро: пора ли идти, какие ленты открыть, каких статей у
нас ещё нет. Разбирает страницы тот же код, что и остальной сбор (request_parser), дальше статья идёт обычным путём: до
решения «Отбора» в лентах её нет. Поэтому правка разбора или списка источников программу на Mac не трогает.

Проход: `plan` (пора ли, какие ленты), `listing` на каждую ленту (в ответ адреса новых статей), `article` на каждую
статью, `finish`. Сам по себе проход идёт не чаще раза в PASS_EVERY на источник; кнопка в программе снимает это
ограничение. Сайт отказал или не ответил: остальные его ленты в этот проход не открываются, обходить отказ программа не
пробует.

Ключ программы открывает только эти четыре запроса и «что с проходом». Страницу статьи ядро берёт лишь по адресу, который
само попросило в этом проходе, а за сутки через ключ проходит не больше DAY_LIMIT статей: каждая принятая стоит денег на
обработку моделью.
"""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import re
import secrets
from typing import Any
from urllib.parse import urlsplit

from oiltech_digest.api_access import mac_program_key
from oiltech_digest.db import mac_collector_store as store
from oiltech_digest.db import repository
from oiltech_digest.ingestion import dates, page_data, request_parser, verdicts
from oiltech_digest.ingestion.http_client import USER_AGENT

# Сам по себе проход идёт раз в день; чуть меньше суток, чтобы время сбора не уползало вслед за временем включения.
PASS_EVERY = timedelta(hours=20)
# Кнопка: сразу после удачного прохода той же ленты идти незачем, нового там нет.
MANUAL_EVERY = timedelta(minutes=10)
# Проход без запросов дольше этого оборван: ноутбук закрыли или пропала сеть.
SILENT_MINUTES = 15
# Столько дней без принесённой ленты норма (выходные, отпуск, выключенный VPN), дальше тревога сторожа источников.
STALE_DAYS = 3
# Карточек с одной ленты. У JPT на странице 15, и больше 15 новых статей за семь дней подряд осенью не выходило.
ARTICLE_LIMIT = 15
DAY_LIMIT = 200
PAUSE_SECONDS = 2.0
# Самая большая из собираемых страниц (Deloitte) 400 КБ; в base64 предел укладывается в общий предел тела запроса 2 МБ.
MAX_PAGE_BYTES = 1_400_000

# Сколько принесённых статей показать: в окне программы список прокручивается, на экране «Источники» он коротким хвостом.
WINDOW_ARTICLES = 60
SCREEN_ARTICLES = 10

OK, REFUSED, NO_ANSWER, HTTP_ERROR = "ok", "refused", "no_answer", "http_error"
_TROUBLES = {REFUSED: "сайт отказал", NO_ANSWER: "сайт не открылся", HTTP_ERROR: "страница не открылась"}
# Сайт говорит «вам нельзя»: повтор этого не меняет, и остальные его страницы в этот проход не открываем.
_REFUSALS = frozenset({401, 403, 407, 429, 451})
_PAUSED = "Сбор с Mac выключен на экране «Источники»"


class Refused(Exception):
    """Запрос программы отклонён: код ответа и причина словами."""

    def __init__(self, status: int, reason: str) -> None:
        super().__init__(reason)
        self.status, self.reason = status, reason


@dataclass(frozen=True)
class Page:
    """Что программа получила от сайта: код ответа (None: ответа нет), куда привели переадресации и сама страница."""

    status: int | None
    final_url: str | None = None
    body: bytes | None = None

    @property
    def outcome(self) -> str:
        if self.status is None:
            return NO_ANSWER
        if self.status in _REFUSALS:
            return REFUSED
        return OK if 200 <= self.status < 300 and self.body else HTTP_ERROR


def page(status: int | None, final_url: str | None, body_b64: str | None) -> Page:
    try:
        body = base64.b64decode(body_b64, validate=True) if body_b64 else None
    except (binascii.Error, ValueError):
        raise Refused(422, "Страница пришла не в base64") from None
    if body is not None and len(body) > MAX_PAGE_BYTES:
        raise Refused(413, f"Страница больше {MAX_PAGE_BYTES // 1000} КБ")
    return Page(status, final_url, body)


# --- ключ ---------------------------------------------------------------------------------------


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def issue_key(user_id: int | None) -> str:
    """Новый ключ; прежний перестаёт действовать. Показывается один раз, в базе остаётся хэш."""
    key = "mac_" + secrets.token_urlsafe(32)
    store.issue_key(_hash(key), user_id)
    return key


def owner_of(authorization: str | None, app_version: str | None = None) -> dict[str, Any]:
    """Строка действующего ключа; без него отказ 401."""
    key = mac_program_key(authorization)
    row = store.key_by_hash(_hash(key)) if key else None
    if row is None:
        raise Refused(401, "Ключ не подходит или отозван. Выдайте новый на экране «Источники»")
    store.touch_key(int(row["id"]), app_version)
    return row


# --- проход -------------------------------------------------------------------------------------


def _waits_until(feed: dict[str, Any] | None, manual: bool) -> datetime | None:
    """До какого времени ленту открывать рано; None: можно сейчас. Без ответа (VPN выключен, нет сети) ждать нечего."""
    if feed is None or feed["listing"] == NO_ANSWER:
        return None
    if manual:
        return feed["checked_at"] + MANUAL_EVERY if feed["listing"] == OK else None
    return feed["checked_at"] + PASS_EVERY


def _due(manual: bool, now: datetime) -> tuple[list[dict[str, Any]], datetime | None]:
    """Источники, за лентой которых пора идти, и время ближайшей, если сейчас идти не за чем."""
    latest = store.latest_feeds()
    ready, waits = [], []
    for source in store.sources():
        until = _waits_until(latest.get(int(source["id"])), manual)
        if until is None or until <= now:
            ready.append(source)
        else:
            waits.append(until)
    return ready, (min(waits) if waits and not ready else None)


def _listing_url(source: dict[str, Any]) -> str:
    return source.get("listing_url") or source.get("url") or ""


def _host(source: dict[str, Any]) -> str:
    return (urlsplit(_listing_url(source)).hostname or "").lower().removeprefix("www.")


def _name(name: str) -> str:
    """Имя ленты для человека: «JPT, бурение». В базе раздел стоит после тире и с прописной."""
    head, _, section = name.partition(" \u2014 ")
    if re.match("[А-ЯЁ][а-яё]", section):
        section = section[0].lower() + section[1:]
    return f"{head}, {section}" if section else head


def _trouble(listing: str | None, status: int | None) -> str | None:
    """Почему лента не открылась, словами; None: открылась или за ней ещё не ходили."""
    text = _TROUBLES.get(listing or "")
    return f"{text}, код {status}" if text and status else text


def _not_now(reason: str, next_at: datetime | None = None) -> dict[str, Any]:
    return {"due": False, "reason": reason, "next_at": next_at, "pass_id": None, "sources": []}


def plan(key: dict[str, Any], *, manual: bool, now: datetime | None = None) -> dict[str, Any]:
    """Пора ли идти и за какими лентами. Завёл проход, значит программа его и закончит (`finish`)."""
    now = now or datetime.now(timezone.utc)
    if key.get("paused_at") is not None:
        return _not_now(_PAUSED)
    if not store.sources():
        return _not_now("Источников для сбора с Mac нет")
    ready, next_at = _due(manual, now)
    if not ready:
        return _not_now("Все ленты уже собраны", next_at)
    pass_id = store.start_pass(int(key["id"]), manual=manual, silent_minutes=SILENT_MINUTES)
    if pass_id is None:
        return _not_now("Сбор уже идёт")
    return {"due": True, "reason": None, "next_at": None, "pass_id": pass_id, "user_agent": USER_AGENT,
            "pause_seconds": PAUSE_SECONDS,
            "sources": [{"id": int(source["id"]), "name": _name(source["name"]), "host": _host(source),
                         "url": _listing_url(source)} for source in ready]}


def _in_pass(key: dict[str, Any], pass_id: int, source_id: int) -> dict[str, Any]:
    if key.get("paused_at") is not None:
        raise Refused(409, _PAUSED)
    if not store.touch_pass(pass_id, int(key["id"])):
        raise Refused(409, "Этот проход уже закончен")
    source = store.source(source_id)
    if source is None:
        raise Refused(404, "Такого источника у сбора с Mac нет")
    return source


def listing(key: dict[str, Any], pass_id: int, source_id: int, got: Page,
            now: datetime | None = None) -> dict[str, Any]:
    """Принять ленту и ответить, какие статьи принести. `stop`: сайт отказал или молчит, остальные его ленты в этот
    проход не открывать; `trouble`: что с лентой не так, для человека."""
    now = now or datetime.now(timezone.utc)
    source = _in_pass(key, pass_id, source_id)
    if store.feed(pass_id, source_id) is not None:
        raise Refused(409, "Эта лента в проходе уже принята")
    outcome = got.outcome
    if outcome != OK:
        stop = outcome in (REFUSED, NO_ANSWER)
        same_site = [int(other["id"]) for other in store.sources() if _host(other) == _host(source)] if stop else []
        store.record_feed(pass_id, [source_id, *(other for other in same_site if other != source_id)],
                          listing=outcome, status=got.status)
        return {"articles": [], "stop": stop, "trouble": _trouble(outcome, got.status)}
    url = _listing_url(source)
    candidates = request_parser.extract_candidate_links(source, url, got.body, limit=ARTICLE_LIMIT)
    cutoff = verdicts.old_cutoff(source, None)
    pending: dict[str, Any] = {}
    known = old = 0
    for candidate in candidates:
        if repository.article_exists(candidate.url):
            known += 1
        elif cutoff is not None and candidate.published_at and candidate.published_at < cutoff:
            old += 1
        else:
            pending[candidate.url] = {"title": candidate.title, "published_at":
                                      candidate.published_at.isoformat() if candidate.published_at else None}
    room = max(0, DAY_LIMIT - store.added_since(now - timedelta(hours=24)))
    wanted = dict(list(pending.items())[:room])
    store.record_feed(pass_id, [source_id], listing=OK, status=got.status, candidates=len(candidates), known=known,
                      skipped=old, pending=wanted)
    newest = candidates[0] if candidates else None
    repository.touch_last_parsed(source_id)
    repository.update_source_request_state(
        source_id, last_seen_article_url=newest.url if newest else None,
        last_seen_published_at=newest.published_at if newest else None,
        last_listing_hash=request_parser._listing_hash(candidates))
    return {"articles": [{"url": address, "fetch": page_data.data_url(address) or address} for address in wanted],
            "stop": False, "trouble": None}


_COUNTED = {verdicts.KNOWN: "known", verdicts.OLD: "skipped", verdicts.PREFILTER: "skipped", "duplicate": "skipped",
            "added": "added"}


def article(key: dict[str, Any], pass_id: int, source_id: int, url: str, got: Page,
            now: datetime | None = None) -> dict[str, Any]:
    """Принять страницу статьи: те же рубежи и та же вставка, что у остального сбора. В ответе сама статья, если она
    новая: окно программы показывает её сразу."""
    now = now or datetime.now(timezone.utc)
    source = _in_pass(key, pass_id, source_id)
    if store.added_since(now - timedelta(hours=24)) >= DAY_LIMIT:
        raise Refused(429, f"За сутки принято {DAY_LIMIT} статей, остальные завтра")
    wanted = store.take_pending(pass_id, source_id, url)
    if wanted is None:
        raise Refused(409, "Этой статьи ядро не просило или она уже принята")
    candidate = request_parser.CandidateLink(url, str(wanted.get("title") or ""), 0,
                                             dates.as_utc(wanted.get("published_at")))
    body = got.body if got.outcome == OK else None
    outcome, added = verdicts.FETCH_FAILED, None
    for step in request_parser.candidate_steps(
            source, [candidate],
            article_fetcher=lambda item, of: request_parser.article_from_page(item, of, body, got.final_url)):
        outcome = step.stage
        if outcome == verdicts.READY:
            outcome = "added" if repository.insert_article(step.record) else "duplicate"
            if outcome == "added":
                added = _article({**step.record, "source": source["name"], "collected_at": now, "state": "waiting"})
    store.count_article(pass_id, source_id, _COUNTED.get(outcome, "failed"))
    return {"outcome": outcome, "article": added, "stop": got.outcome in (REFUSED, NO_ANSWER)}


def finish(key: dict[str, Any], pass_id: int) -> dict[str, Any]:
    if not store.finish_pass(pass_id, int(key["id"])):
        raise Refused(409, "Этот проход уже закончен")
    return summary(pass_id)


# --- что показать: окно программы и экран «Источники» --------------------------------------------


def _article(row: dict[str, Any]) -> dict[str, Any]:
    return {**{key: row.get(key) for key in ("title", "url", "published_at", "collected_at", "state")},
            "source": _name(row["source"])}


def summary(pass_id: int) -> dict[str, Any]:
    """Итог прохода числами: новые статьи, ленты и сколько из них не открылось."""
    feeds = store.feeds_of_pass(pass_id)
    return {"added": sum(int(feed["added"]) for feed in feeds), "feeds": len(feeds),
            "failed": sum(feed["listing"] != OK for feed in feeds)}


def _last_pass() -> dict[str, Any] | None:
    row = store.last_pass()
    return None if row is None else {"id": int(row["id"]), "manual": bool(row["manual"]), "started_at": row["started_at"],
                                     "finished_at": row["finished_at"], "added": summary(int(row["id"]))["added"]}


def sites(pass_id: int | None) -> list[dict[str, Any]]:
    """Ленты, сложенные по сайтам: открывается и отказывает сайт целиком, по одной их показывать незачем. `added`: новые
    статьи прохода `pass_id`; `seen`: программа здесь уже была."""
    latest = store.latest_feeds()
    found: dict[str, dict[str, Any]] = {}
    failed: dict[str, list[str]] = {}
    for source in store.sources():
        host, feed = _host(source), latest.get(int(source["id"]))
        site = found.setdefault(host, {"host": host, "feeds": 0, "added": 0, "trouble": None, "seen": False})
        site["feeds"] += 1
        if feed is not None:
            site["seen"] = True
            site["added"] += int(feed["added"]) if feed["pass_id"] == pass_id else 0
            failed.setdefault(host, []).extend(filter(None, [_trouble(feed["listing"], feed["status"])]))
    for host, troubles in failed.items():
        if troubles:
            whole = len(troubles) == found[host]["feeds"]
            found[host]["trouble"] = (troubles[0] if whole else
                                      f"{len(troubles)} из {found[host]['feeds']} лент не открылись")
    return list(found.values())


def status(key: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
    """Окно программы: включён ли сбор, чем кончился последний проход, когда следующий и что уже принесено."""
    now = now or datetime.now(timezone.utc)
    last = _last_pass()
    ready, next_at = _due(False, now)
    return {"paused": key.get("paused_at") is not None, "waiting": len(ready), "next_at": next_at, "last": last,
            "sites": sites(last["id"] if last else None),
            "articles": [_article(row) for row in store.brought(WINDOW_ARTICLES)]}


def overview(now: datetime | None = None) -> dict[str, Any]:
    """Блок «Сбор с Mac» экрана «Источники»: ключ (без него самого), последний проход, сайты и принесённые статьи."""
    key = store.live_key()
    last = _last_pass()
    return {"key": None if key is None else {name: key.get(name) for name in
                                            ("issued_at", "paused_at", "last_seen_at", "app_version")},
            "last": last, "sites": sites(last["id"] if last else None),
            "articles": [_article(row) for row in store.brought(SCREEN_ARTICLES)], "stale": is_stale(key, now)}


def is_stale(key: dict[str, Any] | None, now: datetime | None = None) -> bool:
    """Ни одной открытой ленты дольше STALE_DAYS: программа молчит или VPN выключен. До первой удачи счёт идёт от выдачи
    ключа: программу ещё могли не поставить."""
    if key is None or not store.sources():
        return False
    opened = [feed["checked_at"] for feed in store.latest_feeds().values() if feed["listing"] == OK]
    return (now or datetime.now(timezone.utc)) - max(opened, default=key["issued_at"]) > timedelta(days=STALE_DAYS)
