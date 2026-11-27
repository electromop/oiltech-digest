"""Сторож вёрстки источников: тихая поломка ленты видна сразу, а не по датам статей.

Сбор не падает, когда лента отвечает не тем: 404 вместо RSS, ошибка PHP в теле, служебная HTML-страница, 403 от защиты
сайта, страница без ссылок на статьи. Источник просто молчит, и до 26.11 так молчали три журнала (45 дней), КМГ (34),
Минобрнауки (69) и JPT (две недели). Сторож раз в сутки, без ИИ и без записи статей, смотрит каждый включённый источник
тем путём, которым он собирается:

- на ядре: диагностика источника с одной статьёй (source_diagnostics.diagnose_source): лента не открылась (код ответа),
  RSS без записей (что пришло вместо них), свежайшая запись RSS старше порога, на странице ленты 0 ссылок (у браузера и
  стена защиты, blocked:403), в канале Telegram 0 постов;
- через NL: итоги задач сбора за сутки (у NL своя сеть, проверять оттуда с ядра бессмысленно): лента не открылась или
  без кандидатов во всех задачах;
- молчание: дней без новой статьи больше порога по истории самого источника (threshold_days), поэтому редкий источник
  тревоги не даёт. Лента открывается, а свежайшая статья на ней (с датой: у пункта меню её нет) у нас уже есть: сайт
  молчит сам, это не поломка. Чего правило не видит: на NL лента из давно собранных пунктов меню (дат итог задачи не
  несёт); это ловит разовый проход источников.

Вердикт и причина пишутся в source_watch_checks и видны на экране «Источники». Смена вердикта, которую подтвердили две
проверки подряд (разовый сбой сети не тревожит), уходит строкой ТРЕВОГА в журнал планировщика, а при
SOURCE_WATCH_NOTIFY_ENABLED и сообщением админам через полосу уведомлений NL (вид задачи source_watch_notify).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta, timezone
import logging
import math
import os
from typing import Any

from oiltech_digest import config, feed_window, lanes
from oiltech_digest.db import connection, source_watch_store
from oiltech_digest.ingestion import normalize, rss_parser, source_diagnostics

logger = logging.getLogger(__name__)

MSK = feed_window.MSK
KIND = "source_watch_notify"

# Шаг планировщика идёт раз в сутки с этого часа по Москве (умолчание 7: вне окна радара 00:00-02:30). Сообщение
# админам о смене вердикта: задача KIND в полосе уведомлений NL, тем же ботом и в тот же чат, что код допуска; включать
# после пересборки NL (контракт 15). Выключено: смена вердикта только строкой ТРЕВОГА в журнале и на экране.
HOUR = min(23, max(0, int(os.environ.get("SOURCE_WATCH_HOUR", "7"))))
NOTIFY_ENABLED = os.environ.get("SOURCE_WATCH_NOTIFY_ENABLED", "0").strip().lower() in {"1", "true", "yes", "on"}

OK, SILENT, FEED_FAILED, FEED_EMPTY, FEED_FROZEN = "ok", "silent", "feed_failed", "feed_empty", "feed_frozen"
# Сама проверка упала (исключение): не тревога и не «снова работает», такие проверки смену вердикта не объявляют.
UNKNOWN = "unknown"
VERDICTS = (FEED_FAILED, FEED_EMPTY, FEED_FROZEN, SILENT, UNKNOWN, OK)
LABELS = {OK: "работает", SILENT: "молчит дольше обычного", FEED_FAILED: "лента не открывается",
          FEED_EMPTY: "лента без статей", FEED_FROZEN: "лента застыла", UNKNOWN: "проверить не удалось"}

# Порог молчания не короче недели (как «Требует внимания» на экране) и не короче двух 90-х процентилей промежутка
# между выходами источника за год. Меньше пяти промежутков: истории мало, берутся две недели (сухой прогон 27.11:
# с неделей тревожили редкие источники, у которых за год несколько статей).
MIN_SILENCE_DAYS = config.SOURCE_STALE_DAYS
SHORT_HISTORY_DAYS = 2 * MIN_SILENCE_DAYS
MIN_GAPS = 5
FEED_DEAD_DAYS = source_diagnostics.FEED_STALE_DAYS
# Итоги задач NL берутся за сутки: сбор ставит их каждый цикл (около 40 за сутки на источник).
NL_WINDOW = timedelta(hours=24)
# Telegram отдаёт сообщение не длиннее 4096 знаков.
MESSAGE_LIMIT = 3900

_BODY_TEXT = {"html": "RSS: вместо ленты HTML-страница", "error": "RSS: вместо ленты текст ошибки сервера",
              "empty": "RSS: пустой ответ", "feed": "RSS: в ленте нет пунктов"}
_NL_TEXT = {"fetch_failed": "не открылась", "no_candidates": "без ссылок на статьи", "rss_empty": "без записей",
            "no_listing_url": "без адреса ленты"}


@dataclass
class FeedCheck:
    """Итог проверки пути сбора: verdict None, если путь проверить нечем (тогда судит только молчание). top_url:
    свежайшая статья ленты (первая запись RSS, первый пост, первая ссылка листинга); all_known: на NL лента открылась, и
    все её статьи уже собраны."""
    verdict: str | None
    reason: str = ""
    latest_entry: datetime | None = None
    details: dict[str, Any] = field(default_factory=dict)
    top_url: str | None = None
    top_dated: bool = False
    all_known: bool = False


def threshold_days(p90_gap_hours: float | None, gaps: int) -> int:
    """Порог молчания источника в днях: два 90-х процентиля его промежутка между выходами, не меньше недели."""
    if not p90_gap_hours or gaps < MIN_GAPS:
        return SHORT_HISTORY_DAYS
    return max(MIN_SILENCE_DAYS, math.ceil(2 * float(p90_gap_hours) / 24))


def _status_text(probe: dict[str, Any]) -> str:
    status = probe.get("status")
    if isinstance(status, int):
        return f"код {status}"
    error = str(probe.get("error") or "")
    return f"нет ответа ({error.split(':')[0]})" if error else "нет ответа"


def check_core_feed(source: dict[str, Any]) -> FeedCheck:
    """Путь сбора на ядре: та же диагностика, что кнопка «Диагностика» на экране, с одной статьёй."""
    try:
        report = source_diagnostics.diagnose_source(source, limit=1)
    except Exception as exc:  # одна сломанная проверка не останавливает сторожа; в журнал без трассировки
        logger.warning("source-watch: проверка источника %s упала: %s", source.get("id"), type(exc).__name__)
        return FeedCheck(UNKNOWN, f"проверка упала: {type(exc).__name__}")
    verdict = report.get("verdict")
    probe = report.get("rss_probe") or report.get("listing_probe") or report.get("preview_probe") or {}
    details = {"diagnose": verdict, "status": probe.get("status")}
    if verdict in ("missing_rss_url", "missing_listing_url", "missing_or_invalid_channel_url"):
        return FeedCheck(FEED_FAILED, "не задан адрес ленты", details=details)
    if verdict in ("rss_fetch_failed", "listing_fetch_failed", "preview_fetch_failed"):
        return FeedCheck(FEED_FAILED, _status_text(probe), details=details)
    if verdict == "no_entries":
        body = report.get("body") or "feed"
        return FeedCheck(FEED_EMPTY, _BODY_TEXT.get(body, body), details={**details, "body": body})
    if verdict == "no_candidates":
        render = str(report.get("render") or "")
        if render.startswith("blocked"):
            return FeedCheck(FEED_FAILED, f"защита сайта ({render})", details={**details, "render": render})
        return FeedCheck(FEED_EMPTY, "на странице ленты нет ссылок на статьи", details={**details, "render": render})
    if verdict == "no_posts":
        return FeedCheck(FEED_EMPTY, "в канале нет постов", details=details)
    if verdict == "collected_by_service":  # LinkedIn: посты отдаёт платный сервис, проверочный запуск не делаем
        return FeedCheck(None, "собирает внешний сервис, путь здесь не проверить", details=details)
    if verdict in ("playwright_unavailable", "unsupported_strategy"):
        return FeedCheck(None, "путь сбора здесь не проверить", details=details)
    # ok и разбор статей (no_insertable_articles, article_*): лента открылась, ссылки на ней есть.
    latest = report.get("latest_entry")
    items = report.get("candidates") or report.get("entries") or report.get("posts") or []
    top = (items[0] or {}) if items else {}
    # Дата у свежайшей статьи: у пункта меню её нет, у новости есть (у RSS дата пунктов в latest_entry).
    return FeedCheck(OK, latest_entry=datetime.fromisoformat(latest) if latest else None, details=details,
                     top_url=top.get("url") or None, top_dated=bool(top.get("published_at") or latest))


def check_nl_feed(jobs: list[dict[str, Any]]) -> FeedCheck:
    """Путь сбора через NL: итоги задач за сутки. Хоть одна задача открыла ленту: путь живой."""
    if not jobs:
        return FeedCheck(None, "задач сбора NL за сутки нет")
    statuses, known = [], []
    for job in jobs:
        stats, applied = job.get("stats") or {}, job.get("applied") or {}
        status = stats.get("listing")
        if status is None:  # RSS через NL: поля статуса нет, лента открылась, если что-то пришло или отсеялось
            opened = any(stats.get(key) for key in ("attempted", "skipped_old", "skipped_irrelevant"))
            status = "ok" if opened else "rss_empty"
            known.append(opened and not applied.get("inserted") and bool(applied.get("duplicates")))
        else:
            candidates = int(stats.get("listing_candidates") or 0)
            known.append(status == "ok" and candidates > 0 and int(stats.get("skipped_known") or 0) >= candidates)
        statuses.append(str(status))
    if "ok" in statuses:
        return FeedCheck(OK, details={"nl_jobs": len(jobs)}, all_known=all(known))
    common = Counter(statuses).most_common(1)[0][0]
    verdict = FEED_EMPTY if common in ("no_candidates", "rss_empty") else FEED_FAILED
    text = _NL_TEXT.get(common) or common
    return FeedCheck(verdict, f"на NL {text} во всех {len(jobs)} задачах за сутки",
                     details={"nl_jobs": len(jobs), "nl_status": common})


def judge(feed: FeedCheck, baseline: dict[str, Any] | None, source: dict[str, Any], now: datetime,
          top_known: bool = False) -> tuple[str, str]:
    """Вердикт и причина: поломка пути важнее молчания, застывшая лента важнее молчания. top_known: свежайшая статья
    ленты у нас уже есть (на NL: все статьи ленты знакомы), тогда молчание это тишина самого сайта."""
    threshold = threshold_days((baseline or {}).get("p90_gap_hours"), int((baseline or {}).get("gaps") or 0))
    if feed.verdict in (FEED_FAILED, FEED_EMPTY, UNKNOWN):
        return feed.verdict, feed.reason
    # Застывшая лента: свежайшая запись старше порога источника и старше срока мёртвой ленты диагностики (90 дней),
    # поэтому редкая лента застывшей не считается.
    if feed.latest_entry is not None and now - feed.latest_entry > timedelta(days=max(threshold, FEED_DEAD_DAYS)):
        newest = feed.latest_entry.astimezone(MSK)
        return FEED_FROZEN, f"свежайшая запись {newest:%d.%m.%Y}"
    last = (baseline or {}).get("last_collected_at")
    if last is None:
        created = source.get("created_at")
        if created is not None and now - created < timedelta(days=threshold):
            return OK, "заведён недавно, статей ещё нет"
        return SILENT, "ни одной статьи"
    # Календарные дни по Москве, как «N дн. назад» в колонке «Последняя загрузка» экрана.
    silent_days = (now.astimezone(MSK).date() - last.astimezone(MSK).date()).days
    if silent_days > threshold:
        if feed.verdict == OK and ((top_known and feed.top_dated) or feed.all_known):
            return OK, f"сайт молчит сам: свежайшая статья ленты уже собрана, новых {silent_days} дн. нет"
        return SILENT, f"нет новых статей {silent_days} дн., порог источника {threshold} дн."
    return OK, feed.reason


def path_of(source: dict[str, Any]) -> str:
    return "NL" if rss_parser.collected_externally(source) else "ядро"


def check_feed(source: dict[str, Any], nl_jobs: list[dict[str, Any]]) -> tuple[str, FeedCheck]:
    """Сетевая часть проверки: путь сбора и итог его проверки."""
    path = path_of(source)
    return path, (check_nl_feed(nl_jobs) if path == "NL" else check_core_feed(source))


def verdict_row(source: dict[str, Any], path: str, feed: FeedCheck, baseline: dict[str, Any] | None, now: datetime,
                known_keys: set[str]) -> dict[str, Any]:
    top_known = bool(feed.top_url) and normalize.url_key(feed.top_url) in known_keys
    verdict, reason = judge(feed, baseline, source, now, top_known=top_known)
    return {"source_id": int(source["id"]), "name": source.get("name") or "", "verdict": verdict, "reason": reason,
            "path": path, "details": {**feed.details, **({"top_url": feed.top_url} if feed.top_url else {})}}


def due(last_check: datetime | None, now: datetime) -> bool:
    """Шаг планировщика идёт раз в сутки: с SOURCE_WATCH_HOUR по Москве, если сегодня с этого часа проверки не было."""
    moment = now.astimezone(MSK)
    if moment.hour < HOUR:
        return False
    since = datetime.combine(moment.date(), time(HOUR), MSK)
    return last_check is None or last_check < since


@dataclass
class Change:
    source_id: int
    name: str
    before: str
    after: str
    reason: str
    check_id: int


def confirmed_changes(checks: list[dict[str, Any]], check_ids: list[int],
                      history: dict[int, dict[str, Any]]) -> list[Change]:
    """Смена вердикта, подтверждённая двумя проверками подряд и не объявленная раньше. До первого сообщения о
    источнике считается, что объявлен «работает»: о сломанном с первого прохода источнике скажет второй проход."""
    changes = []
    for check, check_id in zip(checks, check_ids):
        row = history.get(check["source_id"]) or {}
        last_two = list(row.get("last_two") or [])
        if len(last_two) < 2 or last_two[0] != last_two[1] or last_two[0] == UNKNOWN:
            continue
        announced = row.get("notified_verdict") or OK
        if last_two[0] != announced:
            changes.append(Change(check["source_id"], check["name"], announced, last_two[0], check["reason"], check_id))
    return changes


def describe(verdict: str, reason: str) -> str:
    """Вердикт словами с причиной: «лента не открывается: код 404»."""
    return f"{LABELS[verdict]}: {reason}" if reason else LABELS[verdict]


def message(changes: list[Change], now: datetime) -> str:
    """Сообщение админам: новые тревоги и что исправилось, по источнику в строке."""
    broken = [c for c in changes if c.after != OK]
    fixed = [c for c in changes if c.after == OK]
    lines = [f"Сторож источников, {now.astimezone(MSK):%d.%m.%Y %H:%M} МСК"]
    if broken:
        lines.append(f"Тревоги ({len(broken)}):")
        lines += [f"{i}. {c.name}: {describe(c.after, c.reason)}" for i, c in enumerate(broken, 1)]
    if fixed:
        lines.append(f"Снова работает ({len(fixed)}):")
        lines += [f"{i}. {c.name}" for i, c in enumerate(fixed, 1)]
    lines.append("Подробности: экран «Источники».")
    text = "\n".join(lines)
    return text if len(text) <= MESSAGE_LIMIT else text[:MESSAGE_LIMIT].rsplit("\n", 1)[0] + "\n…"


def notify(changes: list[Change], now: datetime) -> dict[str, Any] | None:
    """Строки ТРЕВОГА в журнал всегда; задача отправки админам: только при SOURCE_WATCH_NOTIFY_ENABLED."""
    for change in changes:
        state = "ТРЕВОГА" if change.after != OK else "исправилось"
        print(f"{state} source-watch: #{change.source_id} {change.name}: было «{LABELS[change.before]}», "
              f"стало «{describe(change.after, change.reason)}»")
    if not changes or not NOTIFY_ENABLED:
        return None
    from oiltech_digest import background_jobs

    return background_jobs.enqueue(KIND, {"text": message(changes, now)}, queue_name=lanes.NOTIFY,
                                   execution_region="external", capability=None)


@dataclass
class RunResult:
    checks: list[dict[str, Any]]
    changes: list[Change]
    job: dict[str, Any] | None = None


def run(*, now: datetime | None = None, force: bool = False, source_ids: list[int] | None = None,
        dry_run: bool = False) -> RunResult | None:
    """Проход сторожа. Не пора (шаг планировщика уже прошёл сегодня или рано): None. dry_run: без записи."""
    now = now or datetime.now(timezone.utc)
    with connection.get_connection() as conn:
        if not force and not due(source_watch_store.last_check_at(conn), now):
            return None
        sources = source_watch_store.watched_sources(conn, source_ids)
        baseline = source_watch_store.silence_baseline(conn)
        nl_jobs = source_watch_store.nl_job_stats(conn, since=now - NL_WINDOW)
    # Сеть: вне транзакции базы.
    feeds = [(source, *check_feed(source, nl_jobs.get(int(source["id"]), []))) for source in sources]
    with connection.get_connection() as conn:
        known_keys = source_watch_store.collected_url_keys(
            conn, [normalize.url_key(feed.top_url) for _, _, feed in feeds if feed.top_url])
    checks = [verdict_row(source, path, feed, baseline.get(int(source["id"])), now, known_keys)
              for source, path, feed in feeds]
    if dry_run:
        return RunResult(checks, [])
    with connection.get_connection() as conn:
        check_ids = source_watch_store.record(conn, checks, now, partial=bool(source_ids))
        history = source_watch_store.verdict_history(conn, [c["source_id"] for c in checks])
        changes = confirmed_changes(checks, check_ids, history)
        # Задача отправки до фиксации: упала постановка, не записан и проход, и следующий цикл повторит его целиком,
        # а не потеряет тревогу.
        job = notify(changes, now)
        source_watch_store.mark_notified(conn, [c.check_id for c in changes])
        conn.commit()
    return RunResult(checks, changes, job)


def send_notification(payload: dict[str, Any], heartbeat=None) -> dict[str, Any]:
    """Обработчик задачи source_watch_notify на воркере NL: тот же бот и чат, что у кода допуска."""
    from oiltech_digest import admission

    result = admission.send_notification(payload, heartbeat)
    return {KIND: True, "message_id": result.get("message_id")}
