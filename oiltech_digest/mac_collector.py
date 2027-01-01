"""Сбор с Mac: страницы сайтов, которые отказывают сетям хостинга, приносит программа на компьютере администратора.

Программа только носит страницы (scripts/mac-collector). Решает ядро: пора ли идти, какие ленты открыть, каких статей у
нас ещё нет. Разбирает страницы тот же код, что и остальной сбор (request_parser), дальше статья идёт обычным путём: до
решения «Отбора» в лентах её нет. Поэтому правка разбора или списка источников программу на Mac не трогает.

Проход: `plan` (пора ли, какие ленты), `listing` на каждую ленту (в ответ адреса новых статей), `article` на каждую
статью, `finish`. Сам по себе проход идёт не чаще раза в PASS_EVERY на источник; кнопка в программе снимает это
ограничение. Сайт отказал или не ответил на ленту или на две статьи подряд: остальные его страницы в этот проход не
открываются, обходить отказ программа не пробует. Одна закрытая статья сайта не останавливает: её просят ещё в следующие
проходы, после остальных и не больше MAX_TRIES раз. Проход оборвался (VPN, крышка ноутбука): за остатком ленты программа
возвращается через час.

Ключ программы открывает только эти четыре запроса и «что с проходом». Страницу статьи ядро берёт лишь по адресу, который
само попросило в этом проходе, и только с сайта этой ленты, а за сутки через ключ проходит не больше DAY_LIMIT статей:
каждая принятая стоит денег на обработку моделью. Чужую разметку разбирает отдельный процесс (page_process).
"""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import logging
import re
import secrets
from typing import Any
from urllib.parse import urlsplit

from oiltech_digest import network_policy
from oiltech_digest.api_access import mac_collector_open_to, mac_program_key
from oiltech_digest.db import mac_collector_store as store
from oiltech_digest.db import repository
from oiltech_digest.ingestion import dates, page_data, page_process, request_parser, verdicts
from oiltech_digest.ingestion.http_client import USER_AGENT
from oiltech_digest.ingestion.listing_cards import same_site
from oiltech_digest.ingestion.verdicts import ArticleFetch

logger = logging.getLogger(__name__)

# Сам по себе проход идёт раз в день; чуть меньше суток, чтобы время сбора не уползало вслед за временем включения.
PASS_EVERY = timedelta(hours=20)
# Кнопка: сразу после удачного прохода той же ленты идти незачем, нового там нет.
MANUAL_EVERY = timedelta(minutes=10)
# Проход без запросов дольше этого оборван: ноутбук закрыли, программу сняли или пропала сеть. Между запросами живая программа
# молчит меньше двух минут: пауза, загрузка страницы и её разбор.
SILENT_MINUTES = 3
# Отказ на одной статье ничего не говорит о сайте, на двух подряд говорит.
MISSES_IN_A_ROW = 2
MAX_TRIES = 3
# Столько дней без принесённой ленты норма (выходные, отпуск, выключенный VPN), дальше тревога сторожа источников.
STALE_DAYS = 3
# Карточек с одной ленты. У JPT на странице 15, и больше 15 новых статей за семь дней подряд осенью не выходило.
ARTICLE_LIMIT = 15
DAY_LIMIT = 200
PAUSE_SECONDS = 2.0
# Самая большая из собираемых страниц (Deloitte) 400 КБ; в base64 предел укладывается в общий предел тела запроса 2 МБ.
MAX_PAGE_BYTES = 1_400_000
MAX_URL_CHARS = 2000

# Сколько принесённых статей показать: в окне программы список прокручивается, на экране «Источники» он коротким хвостом.
WINDOW_ARTICLES = 60
SCREEN_ARTICLES = 10

OK, REFUSED, NO_ANSWER, HTTP_ERROR = "ok", "refused", "no_answer", "http_error"
# Страница пришла, а взять с неё нечего: разбор не уложился в срок или карточек нет (сменилась вёрстка, проверка браузера).
UNREADABLE, EMPTY = "unreadable", "empty"
_TROUBLES = {REFUSED: "сайт отказал", NO_ANSWER: "сайт не открылся", HTTP_ERROR: "страница не открылась",
             UNREADABLE: "страница не разобралась", EMPTY: "на странице нет статей"}
# Сайт говорит «вам нельзя»: повтор этого не меняет, и остальные его страницы в этот проход не открываем.
_REFUSALS = frozenset({401, 403, 407, 429, 451})
_PAUSED = "Сбор с Mac выключен на экране «Источники»"
# Чем источник решает, куда идёт программа и какие ссылки открывает.
_ROUTE_FIELDS = frozenset({"url", "listing_url", "listing_strategy", "listing_selector", "article_link_selector",
                           "article_date_selector", "parse_strategy", "network_region"})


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
        raise Refused(422, "Страница пришла испорченной") from None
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
    """До какого времени ленту открывать рано; None: можно сейчас. Ждать нечего, если сайт не ответил (VPN выключен, нет
    сети), у него временный сбой (5xx) или проход оборвался и новые статьи ленты остались не принесены."""
    if feed is None or feed["listing"] == NO_ANSWER or feed["unfinished"]:
        return None
    if feed["listing"] == HTTP_ERROR and (feed["status"] or 0) >= 500:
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


def trouble(listing: str | None, status: int | None) -> str | None:
    """Что с лентой не так, словами; None: открылась или за ней ещё не ходили."""
    text = _TROUBLES.get(listing or "")
    return f"{text}, код {status}" if text and status and status >= 300 else text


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


def _of_the_site(source: dict[str, Any], url: str) -> bool:
    """Страница того же сайта, что и лента, и её адрес программа сможет вернуть. Разметку пишет сайт: чужой `<base href>`
    увёл бы программу на любой адрес, а в ленту лёг бы чужой под именем этого источника."""
    parts, own = urlsplit(url), urlsplit(_listing_url(source))
    return (parts.scheme in ("https", own.scheme) and same_site(parts.hostname or "", own.hostname or "")
            and len(url) <= MAX_URL_CHARS)


def may_edit(user: dict[str, Any], source: dict[str, Any], updates: dict[str, Any]) -> bool:
    """Можно ли этой учётке так поправить источник. Куда ходит компьютер владельца программы, решает только он: остальные
    администраторы такой источник включают и выключают, но адрес, разбор и сам путь через Mac не меняют."""
    through_mac = network_policy.collected_on_mac(source) or network_policy.collected_on_mac(updates)
    return not (through_mac and _ROUTE_FIELDS & updates.keys()) or mac_collector_open_to(user)


def _in_pass(key: dict[str, Any], pass_id: int, source_id: int) -> dict[str, Any] | None:
    """Источник живого прохода; None: его только что выключили или перевели на другой путь, сам проход идёт дальше."""
    if key.get("paused_at") is not None:
        raise Refused(409, _PAUSED)
    if not store.touch_pass(pass_id, int(key["id"])):
        raise Refused(409, "Этот сбор уже закончен")
    return store.source(source_id)


def _close_site(pass_id: int, source: dict[str, Any], got: Page) -> None:
    """Сайт отказал или молчит: это записывается ленте, на которой он остановил проход, и его лентам, до которых проход не
    дошёл. Иначе отказ не увидел бы никто, а программа возвращалась бы к сайту каждый час за следующей лентой."""
    rest = [int(other["id"]) for other in store.sources() if _host(other) == _host(source) and other["id"] != source["id"]]
    store.close_site(pass_id, int(source["id"]), rest, listing=got.outcome, status=got.status)


def listing(key: dict[str, Any], pass_id: int, source_id: int, got: Page,
            now: datetime | None = None) -> dict[str, Any]:
    """Принять ленту и ответить, какие статьи принести. `stop`: сайт отказал или молчит, остальные его ленты в этот
    проход не открывать; `trouble`: что с лентой не так, для человека."""
    now = now or datetime.now(timezone.utc)
    source = _in_pass(key, pass_id, source_id)
    if source is None:
        return _nothing_to_bring("источник выключен")
    if store.feed(pass_id, source_id) is not None:
        raise Refused(409, "Эту ленту в этот сбор уже приняли")
    if got.outcome in (REFUSED, NO_ANSWER):
        _close_site(pass_id, source, got)
        return {**_nothing_to_bring(trouble(got.outcome, got.status)), "stop": True}
    store.count_misses(pass_id, missed=False)
    outcome, candidates = got.outcome, []
    if outcome == OK:
        outcome, candidates = _candidates(source, got.body)
    if outcome != OK:
        store.record_feed(pass_id, source_id, listing=outcome, status=got.status)
        return _nothing_to_bring(trouble(outcome, got.status))
    wanted, known, old = _wanted(source, candidates, room=DAY_LIMIT - store.added_since(now - timedelta(hours=24)))
    store.record_feed(pass_id, source_id, listing=OK, status=got.status, candidates=len(candidates), known=known,
                      skipped=old, pending=wanted)
    repository.touch_last_parsed(source_id)
    repository.update_source_request_state(source_id, last_seen_article_url=candidates[0].url,
                                           last_seen_published_at=candidates[0].published_at,
                                           last_listing_hash=request_parser._listing_hash(candidates))
    asked = [address for address, item in wanted.items() if item["asked"]]
    return {"articles": [{"url": address, "fetch": page_data.data_url(address) or address} for address in asked],
            "stop": False, "trouble": None}


def _nothing_to_bring(reason: str | None) -> dict[str, Any]:
    return {"articles": [], "stop": False, "trouble": reason}


def _candidates(source: dict[str, Any], body: bytes) -> tuple[str, list[request_parser.CandidateLink]]:
    """Ссылки ленты на статьи этого же сайта и чем кончился разбор."""
    try:
        found = _in_own_process(page_process.candidate_links, source, _listing_url(source), body, ARTICLE_LIMIT)
    except page_process.Unreadable as exc:
        logger.warning("сбор с Mac: лента источника %s: %s", source["id"], exc)
        return UNREADABLE, []
    own = [candidate for candidate in found if _of_the_site(source, candidate.url)]
    return (OK if own else EMPTY), own


def _wanted(source: dict[str, Any], candidates: list[request_parser.CandidateLink],
            room: int) -> tuple[dict[str, Any], int, int]:
    """Каких статей ленты у нас нет (адрес, заголовок и дата карточки, `tries` прошлых неудач), сколько знакомых и старых.
    `asked`: эту просим сейчас. Не открывшиеся раньше стоят последними, чтобы не заслонять новые, а после MAX_TRIES неудач
    их не просят совсем."""
    tries = {url: int(item.get("tries") or 0) for url, item in store.last_pending(int(source["id"])).items()}
    cutoff = verdicts.old_cutoff(source, None)
    new, known, old = {}, 0, 0
    for candidate in candidates:
        if repository.article_exists(candidate.url):
            known += 1
        elif cutoff is not None and candidate.published_at and candidate.published_at < cutoff:
            old += 1
        else:
            day = candidate.published_at.isoformat() if candidate.published_at else None
            new[candidate.url] = {"title": candidate.title, "published_at": day, "tries": tries.get(candidate.url, 0)}
    fresh = sorted((url for url, item in new.items() if item["tries"] < MAX_TRIES), key=lambda url: new[url]["tries"])
    asked = fresh[:max(0, room)]
    given_up = [url for url, item in new.items() if item["tries"] >= MAX_TRIES]
    return {url: {**new[url], "asked": url in asked} for url in (*asked, *given_up)}, known, old


def _in_own_process(parse, *args):
    try:
        return parse(*args)
    except page_process.Busy:
        raise Refused(429, "Платформа ещё разбирает прошлую страницу, попробуйте через минуту") from None


_COUNTED = {verdicts.KNOWN: "known", verdicts.OLD: "skipped", verdicts.PREFILTER: "skipped", "duplicate": "skipped",
            "added": "added"}


def article(key: dict[str, Any], pass_id: int, source_id: int, url: str, got: Page,
            now: datetime | None = None) -> dict[str, Any]:
    """Принять страницу статьи: те же рубежи и та же вставка, что у остального сбора. В ответе сама статья, если она
    новая: окно программы показывает её сразу."""
    now = now or datetime.now(timezone.utc)
    source = _in_pass(key, pass_id, source_id)
    if source is None:
        return {"outcome": "source_off", "article": None, "stop": False}
    if store.added_since(now - timedelta(hours=24)) >= DAY_LIMIT:
        raise Refused(429, f"За сутки принято {DAY_LIMIT} статей, остальные завтра")
    wanted = store.take_pending(pass_id, source_id, url)
    if wanted is None:
        raise Refused(409, "Платформа не просила эту статью или уже приняла её")
    read = _read(source, url, wanted, got)
    outcome, added = verdicts.FETCH_FAILED, None
    for step in request_parser.candidate_steps(source, [_candidate(url, wanted)], article_fetcher=lambda item, of: read):
        outcome = step.stage
        if outcome == verdicts.READY:
            outcome = "added" if repository.insert_article(step.record) else "duplicate"
            if outcome == "added":
                added = _article({**step.record, "source": source["name"], "collected_at": now, "state": "waiting"})
    store.settle_article(pass_id, source_id, url, _COUNTED.get(outcome, "failed"))
    missed = got.outcome in (REFUSED, NO_ANSWER)
    # Статья, которая не открывалась и раньше, о самом сайте ничего нового не говорит.
    stop = not (missed and wanted["tries"]) and store.count_misses(pass_id, missed=missed) >= MISSES_IN_A_ROW
    if stop:
        _close_site(pass_id, source, got)
    return {"outcome": outcome, "article": added, "stop": stop}


def _candidate(url: str, wanted: dict[str, Any]) -> request_parser.CandidateLink:
    return request_parser.CandidateLink(url, str(wanted.get("title") or ""), 0, dates.as_utc(wanted.get("published_at")))


def _read(source: dict[str, Any], url: str, wanted: dict[str, Any], got: Page) -> ArticleFetch:
    if got.outcome == OK:
        try:
            return _in_own_process(page_process.article, source, _candidate(url, wanted), got.body, got.final_url)
        except page_process.Unreadable as exc:
            logger.warning("сбор с Mac: статья %s: %s", url, exc)
    return ArticleFetch(None, verdicts.FETCH_FAILED)


def finish(key: dict[str, Any], pass_id: int) -> dict[str, Any]:
    if not store.finish_pass(pass_id, int(key["id"])):
        raise Refused(409, "Этот сбор уже закончен")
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


def sites(pass_id: int | None) -> list[dict[str, Any]]:
    """Ленты, сложенные по сайтам: открывается и отказывает сайт целиком, по одной их показывать незачем. `added`: новые
    статьи прохода `pass_id`; `seen`: программа здесь уже была."""
    latest = store.latest_feeds()
    found: dict[str, dict[str, Any]] = {}
    failed: dict[str, list[str]] = {}
    closed: set[str] = set()
    for source in store.sources():
        host, feed = _host(source), latest.get(int(source["id"]))
        site = found.setdefault(host, {"host": host, "feeds": 0, "added": 0, "trouble": None, "seen": False})
        site["feeds"] += 1
        if feed is not None:
            site["seen"] = True
            if feed["pass_id"] == pass_id:
                site["added"] += int(feed["added"])
                closed.update([host] if feed["failed"] else [])
            failed.setdefault(host, []).extend(filter(None, [trouble(feed["listing"], feed["status"])]))
    for host, troubles in failed.items():
        if troubles:
            whole = len(troubles) == found[host]["feeds"]
            found[host]["trouble"] = (troubles[0] if whole else
                                      f"{len(troubles)} из {found[host]['feeds']} лент не открылись")
        elif host in closed and not found[host]["added"]:
            found[host]["trouble"] = "новые статьи не открылись"
    return list(found.values())


def _shown(articles: int) -> dict[str, Any]:
    """Общее для окна и экрана: последний сбор (`running`: он ещё идёт), сайты с его итогом и принесённые статьи."""
    last = store.last_pass(SILENT_MINUTES)
    pass_id = int(last["id"]) if last else None
    return {"last": {"started_at": last["started_at"], "running": last["running"],
                     "added": summary(pass_id)["added"]} if last else None,
            "sites": sites(pass_id), "articles": [_article(row) for row in store.brought(articles)]}


def status(key: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
    """Окно программы: включён ли сбор, чем кончился последний, когда следующий и что уже принесено."""
    _, next_at = _due(False, now or datetime.now(timezone.utc))
    return {"paused": key.get("paused_at") is not None, "next_at": next_at, **_shown(WINDOW_ARTICLES)}


def overview(now: datetime | None = None) -> dict[str, Any]:
    """Блок «Сбор с Mac» экрана «Источники»: ключ (без него самого), последний сбор, сайты и принесённые статьи."""
    key = store.live_key()
    return {"key": None if key is None else {name: key.get(name) for name in ("paused_at", "last_seen_at")},
            **_shown(SCREEN_ARTICLES), "stale": is_stale(key, now)}


def is_stale(key: dict[str, Any] | None, now: datetime | None = None) -> bool:
    """Ни одной открытой ленты дольше STALE_DAYS: программа молчит или VPN выключен. До первой удачи счёт идёт от выдачи
    ключа: программу ещё могли не поставить."""
    if key is None or not store.sources():
        return False
    opened = [feed["checked_at"] for feed in store.latest_feeds().values() if feed["listing"] == OK]
    return (now or datetime.now(timezone.utc)) - max(opened, default=key["issued_at"]) > timedelta(days=STALE_DAYS)
