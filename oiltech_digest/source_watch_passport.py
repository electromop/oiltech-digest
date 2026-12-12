"""Паспорт источника для второго шага сторожа вёрстки и суд по замеру страниц.

Паспорт (source_watch_passports): до трёх контрольных статей с эталоном (заголовок, дата, начало текста, длина),
снятым свежим извлечением, а не взятым из базы: в базе тексты бывают поправлены позже; у каждой версия кода разбора,
при которой эталон снят; каркас ленты и общая часть каркаса контрольных статей. План: что замерить у источника. Суд:
находки по замеру, у каждой свой вердикт, и новый паспорт. Сети здесь нет: замер делает source_watch_pages, на ядре
или на воркере NL.

- Контрольные: расхождение у одной из нескольких, когда статья узнаваема (похожи заголовок или начало текста),
  считается правкой издателя: эталон переснимается без тревоги; неузнаваемая (страница «не найдено» с кодом 200)
  считается потерей и через две проверки заменяется. Расхождение у двух и больше или у единственной: тревога. После
  выката, который меняет код разбора, эталоны переснимаются без тревоги (иначе каждый такой выкат, как правка
  заголовков 29.11 у 23 источников, давал бы ложные тревоги).
- Признаки поломки без эталона (один заголовок, одно начало текста, одна дата у разных статей) считаются по всем
  статьям, извлечённым сегодня, и контрольным, и кандидатам; пока признак есть, кандидаты в контрольные не идут.
- Опора без селекторов: шаблон адреса статей из истории источника; свежая статья: ссылка по шаблону, которой нет в
  базе и которая стоит на странице выше самой свежей собранной статьи. Тревога: две свежие мимо способа сбора, или ни
  один кандидат сбора не похож на статью источника, или селектор блока ленты не находит узлов.
- Каркас: смена подтверждается следующей проверкой и видна две проверки подряд (одно сообщение), потом новый каркас
  становится эталоном.
- Один текст у разных статей: по базе, у трёх из шести последних статей одно начало текста.
- Замер NL судится один раз: повторная ручная проверка в те же сутки берёт его прежние находки.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from difflib import SequenceMatcher
from typing import Any, NamedTuple

from oiltech_digest import config, feed_window
from oiltech_digest import source_watch_rules as rules
from oiltech_digest.ingestion import dates, normalize, public_net
from oiltech_digest.source_watch_pages import ARTICLE_STRATEGIES, LISTING_STRATEGIES

ARTICLE_DRIFT, SAME_TEXT, FEED_MISSES, LAYOUT_CHANGED = "article_drift", "same_text", "feed_misses", "layout_changed"

CONTROLS = 3
# Запасных кандидатов в плане сверх недостающих контрольных: страница может не открыться или текст не извлечься.
SPARE = 2
CONTROL_MIN_AGE_DAYS = 3  # свежую статью издатель ещё правит
# Редкому источнику тоже нужны контрольные: окно год, а берутся самые свежие из подходящих. Старая статья скорее
# пропадёт с сайта; пропавшую контрольную заменяет другая (LOST_AFTER), а неузнаваемая страница эталоном не становится.
CONTROL_MAX_AGE_DAYS = 365
CONTROL_MIN_CHARS = config.MIN_FULL_TEXT_CHARS
# Подряд неудач (страница не открылась, текст не извлёкся, статья неузнаваема), после которых контрольная заменяется.
LOST_AFTER = 2
# Правка издателя или новая страница на том же адресе: похожесть заголовка или начала текста не ниже этого.
SAME_ARTICLE = 0.5
MISSED_MIN = 2
MENU_MIN_CANDIDATES = 3
TEMPLATE_MIN_ARTICLES = 10
TEMPLATE_COVERAGE = 0.8
# Подтверждённая смена каркаса видна столько проверок подряд: так её объявит правило двух проверок.
LAYOUT_NOTICE_CHECKS = 2
LATEST_TEXTS = 6
# План проверки источнику NL уходит в задаче сбора раз в сутки с этого часа по Москве: после окна радара (00:00-02:30)
# и до суточного прохода ядра (07:00), чтобы тот судил по сегодняшнему замеру.
NL_PLAN_HOUR = 3
MSK = feed_window.MSK


@dataclass(frozen=True)
class Finding:
    verdict: str
    reason: str


class Judgement(NamedTuple):
    """Итог суда по замеру: находки, новый паспорт, подробности для строки проверки."""

    findings: list[Finding]
    passport: dict[str, Any]
    details: dict[str, Any]


def applies(source: dict[str, Any]) -> bool:
    return (source.get("parse_strategy") or "").strip() in ARTICLE_STRATEGIES


def empty(source_id: int) -> dict[str, Any]:
    return {"source_id": int(source_id), "controls": [], "layout": {}, "extraction_version": "", "judged": {}}


def load_candidates(conn, sources: list[dict[str, Any]]) -> dict[int, list[dict[str, Any]]]:
    """Кандидаты в контрольные по источникам. У RSS только статьи, текст которых сбор брал со страницы
    (full_text_status ok): у ленты с полным текстом сбор страницу не открывает, и сверять её не с чем (Минэнерго, МФТИ
    на сухом прогоне 30.11: страница без текста, а статьи из ленты целые)."""
    from oiltech_digest.db import source_watch_store

    strategies = {int(source["id"]): (source.get("parse_strategy") or "") for source in sources if applies(source)}
    rows = source_watch_store.control_candidates(conn, list(strategies), min_age_days=CONTROL_MIN_AGE_DAYS,
                                                 max_age_days=CONTROL_MAX_AGE_DAYS, min_chars=CONTROL_MIN_CHARS)
    return {source_id: [row for row in items if strategies.get(source_id) != "rss"
                        or row.get("full_text_status") == "ok"]
            for source_id, items in rows.items()}


def plan(source: dict[str, Any], passport: dict[str, Any] | None, candidates: list[dict[str, Any]]) -> dict:
    """Что замерить: ленту (у листинга и браузера) и статьи: контрольные и, если их меньше трёх, кандидатов
    с запасом."""
    controls = list((passport or {}).get("controls") or [])
    articles = [_plan_item(item) for item in controls]
    missing = CONTROLS - len(controls)
    if missing > 0:
        articles += [_plan_item(item) for item in pick_candidates(candidates, controls, missing + SPARE)]
    return {"listing": (source.get("parse_strategy") or "") in LISTING_STRATEGIES, "articles": articles}


def _iso(value: Any) -> str | None:
    moment = dates.as_utc(value)
    return moment.isoformat() if moment else None


def _plan_item(item: dict[str, Any]) -> dict[str, Any]:
    return {"url": item.get("url"), "title": item.get("title") or "", "published_at": _iso(item.get("published_at"))}


def pick_candidates(candidates: list[dict[str, Any]], controls: list[dict[str, Any]], count: int) -> list[dict]:
    """Кандидаты в контрольные: с разными заголовками и разным началом текста, из разных дней сбора. Начало текста,
    общее у двух кандидатов, не берётся вовсе: это общий блок страницы, а не статья."""
    heads = [rules.head_key(rules.head(item.get("head"))) for item in candidates]
    shared = {head for head in heads if head and heads.count(head) > 1}
    taken_titles = {rules.title_key(item.get("title")) for item in controls}
    taken_heads = {rules.head_key(item.get("head")) for item in controls}
    taken_urls = {item.get("url") for item in controls}
    taken_days: set[str] = set()
    picked = []
    for item, head in zip(candidates, heads):
        title, day = rules.title_key(item.get("title")), _collected_day(item)
        if (item.get("url") in taken_urls or not title or title in taken_titles or head in shared
                or head in taken_heads or day in taken_days):
            continue
        picked.append(item)
        taken_titles.add(title)
        taken_heads.add(head)
        taken_days.add(day)
        if len(picked) >= count:
            break
    return picked


def _collected_day(item: dict[str, Any]) -> str:
    moment = dates.as_utc(item.get("collected_at"))
    return moment.astimezone(MSK).date().isoformat() if moment else ""


def measured_keys(measurement: dict[str, Any] | None) -> list[str]:
    """Ключи адресов ленты из замера (ссылки страницы и кандидаты сбора): какие из них уже собраны, скажет база."""
    listing = (measurement or {}).get("listing") or {}
    items = (listing.get("links") or []) + (listing.get("candidates") or [])
    return [normalize.url_key(_link_url(item)) for item in items if _link_url(item)]


def _link_url(item: list[Any]) -> str:
    """Ссылка ленты в замере: [адрес, подпись, дата карточки] (так она едет из задачи NL в JSON)."""
    return str(item[0]) if item else ""


def _link_title(item: list[Any]) -> str:
    return str(item[1]) if item and len(item) > 1 else ""


def _link_date(item: list[Any]) -> datetime | None:
    return dates.as_utc(item[2]) if item and len(item) > 2 else None


def judge(source: dict[str, Any], passport: dict[str, Any] | None, measurement: dict[str, Any] | None, *,
          now: datetime, history: list[str], known_keys: set[str], texts: list[str],
          candidates: list[dict[str, Any]]) -> Judgement:
    """Находки второго шага, новый паспорт и подробности для строки проверки. Нет замера (NL ещё не прислал, замер
    упал): только правило одного текста, паспорт прежний. Замер NL, который уже судили: его прежние находки."""
    current = passport or empty(source["id"])
    new = {"source_id": int(source["id"]), "controls": list(current.get("controls") or []),
           "layout": {key: dict(value) for key, value in (current.get("layout") or {}).items()},
           "extraction_version": current.get("extraction_version") or "", "judged": dict(current.get("judged") or {})}
    findings: list[Finding] = []
    details: dict[str, Any] = {}
    job = (measurement or {}).get("job")
    if measurement and job is not None and new["judged"].get("job") == job:
        findings += [Finding(verdict, reason) for verdict, reason in new["judged"].get("findings") or []]
        details["reused_job"] = job
    elif measurement:
        found, details = _judge_measurement(new, current, measurement, history, known_keys, candidates, now)
        findings += found
        if job is not None:
            new["judged"] = {"job": job, "findings": [[item.verdict, item.reason] for item in found]}
    shared = rules.shared_head(texts)
    if shared:
        count, sample = shared
        findings.append(Finding(SAME_TEXT, f"у {count} из {len(texts)} последних статей одно начало текста: "
                                           f"«{rules.quote(sample)}»"))
    return Judgement(findings, new, details)


def _judge_measurement(new: dict[str, Any], current: dict[str, Any], measurement: dict[str, Any], history: list[str],
                       known_keys: set[str], candidates: list[dict[str, Any]], now: datetime):
    """Контрольные статьи, опора и каркас по одному замеру; меняет new (паспорт) на месте."""
    findings: list[Finding] = []
    details: dict[str, Any] = {}
    version = str(measurement.get("version") or "")
    articles = {item.get("url"): item for item in measurement.get("articles") or [] if item.get("url")}
    found, controls, persisting, controls_details = judge_controls(current, articles, version, candidates, now)
    findings += found
    new["controls"] = controls
    if version:
        new["extraction_version"] = version
    details["controls"] = controls_details
    frame = rules.common_frame(articles[url].get("skeleton") for url in persisting)
    layout = judge_layout(new["layout"], "article", frame, now)
    listing = measurement.get("listing") or {}
    if listing.get("status") == "ok":
        found, listing_details = judge_listing(listing, history, known_keys)
        findings += found
        details["listing"] = listing_details
        layout = judge_layout(new["layout"], "listing", listing.get("skeleton"), now) or layout
    elif listing:
        details["listing"] = {"status": listing.get("status")}
    if layout:
        findings.append(layout)
    return findings, details


def _etalon(fresh: dict[str, Any], version: str, base: dict[str, Any] | None = None) -> dict[str, Any]:
    """Эталон из свежего извлечения. Заголовок и дату, которых путь со страницы не даёт (у RSS их даёт лента),
    эталон берёт прежними: из прошлого эталона или из сохранённой статьи, для подписи в причине."""
    checks = list(fresh.get("checks") or ())
    base = base or {}
    return {"title": (fresh.get("title") if "title" in checks else base.get("title")) or "",
            "published_at": _iso(fresh.get("published_at") if "date" in checks else base.get("published_at")),
            "head": fresh.get("head") or "", "chars": int(fresh.get("chars") or 0), "checks": checks,
            "version": version}


def _same_article(etalon: dict[str, Any], fresh: dict[str, Any]) -> bool:
    """Та же статья на адресе, хоть и поправленная: похож заголовок или начало текста. Страница «не найдено» с кодом
    200, заглушка или чужая статья не похожи ни тем, ни другим."""
    titles = (rules.title_key(etalon.get("title")), rules.title_key(fresh.get("title")))
    heads = (etalon.get("head") or "", fresh.get("head") or "")
    return any(first and second and SequenceMatcher(None, first, second, autojunk=False).ratio() >= SAME_ARTICLE
               for first, second in (titles, heads))


# Страница открылась, а статьи на ней нет.
_CONTENT_FAILURES = frozenset({"too_short", "redirected_home", "not_found"})
_STATUS_TEXT = {"fetch_failed": "страница не открылась", "redirected_home": "увод на главную сайта",
                "too_short": "текст не извлёкся", "not_found": "поста нет в канале",
                "playwright_unavailable": "браузер недоступен", "unsupported": "адрес не разобрать",
                public_net.INTERNAL_ADDRESS: "адрес во внутренней сети"}


def _status_text(status: Any) -> str:
    value = str(status or "")
    return _STATUS_TEXT.get(value) or ("сбой разбора" if value.startswith("error:") else value or "неизвестно")


def judge_controls(passport: dict[str, Any], articles: dict[str, dict[str, Any]], version: str,
                   candidates: list[dict[str, Any]], now: datetime):
    """Контрольные статьи по замеру: находки, новый список контрольных, адреса тех, что были контрольными и сегодня
    извлеклись (по ним сверяется каркас статей), и подробности."""
    stamp = now.isoformat()
    meta = {item.get("url"): item for item in candidates}
    kept, pairs, drifted, persisting, failed = [], [], [], [], []
    rebaselined = 0
    for control in passport.get("controls") or []:
        fresh = articles.get(control.get("url"))
        if fresh is None:  # не замеряли: замер упал целиком или старая сборка NL
            kept.append(control)
            continue
        if fresh.get("status") != "ok":
            failed.append(fresh.get("status") or "?")
            _keep_failing(kept, control)
            continue
        differences = rules.control_differences(control, fresh)
        own_version = control.get("version") or passport.get("extraction_version") or ""
        if version and own_version != version:
            if not differences:  # эталон верен и при новом разборе
                control = {**control, "version": version}
            elif _same_article(control, fresh):  # выкат поменял разбор: новый эталон
                rebaselined += 1
                control = {**control, **_etalon(fresh, version, control)}
                differences = []
            else:
                failed.append("неузнаваема")
                _keep_failing(kept, control)
                continue
        persisting.append(control["url"])
        pairs.append((control, fresh))
        if differences:
            drifted.append((len(kept), control, differences))
        kept.append({**control, "failures": 0, "checked_at": stamp})
    findings: list[Finding] = []
    if drifted and (len(drifted) >= 2 or len(pairs) == 1):
        _, control, differences = drifted[0]
        findings.append(Finding(ARTICLE_DRIFT, f"у {len(drifted)} из {len(pairs)} контрольных статей: "
                                               f"{differences[0]} (статья «{rules.quote(control.get('title'), 60)}»)"))
    else:
        # Одна из нескольких разошлась, остальные сходятся: правка издателя, если статья узнаваема.
        for position, control, _ in reversed(drifted):
            fresh = articles[control["url"]]
            if _same_article(control, fresh):
                kept[position] = {**kept[position], **_etalon(fresh, version, control)}
            else:
                failed.append("неузнаваема")
                del kept[position]
                persisting.remove(control["url"])
                _keep_failing(kept, control)
    measured = list(articles.values())
    # Ни одна не извлеклась, и хоть одна страница открылась, а статьи на ней нет: тревога. Одни сетевые отказы
    # (t.me с ядра рвёт соединения через раз) тревогой не считаются: закрытый путь видят первый шаг и молчание.
    if (len(measured) >= 2 and not any(item.get("status") == "ok" for item in measured)
            and any(str(item.get("status")) in _CONTENT_FAILURES for item in measured)):
        statuses = sorted({_status_text(item.get("status")) for item in measured})
        findings.append(Finding(ARTICLE_DRIFT, f"ни одна из {len(measured)} статей не извлеклась: "
                                               f"{', '.join(statuses)}"))
    controls = {control.get("url") for control in passport.get("controls") or []}
    signs = rules.cross_signs(pairs + _candidate_pairs(articles, meta, controls))
    for kind, text in signs:
        findings.append(Finding(SAME_TEXT if kind == "text" else ARTICLE_DRIFT, text))
    # Пока разбор выдаёт одинаковое у разных статей, новые эталоны сняли бы поломку: кандидаты ждут.
    added = 0 if signs else _promote(kept, articles, meta, controls, version, stamp)
    details = {"checked": len(pairs), "differ": len(drifted), "failed": len(failed), "added": added,
               "controls": len(kept), **({"rebaselined": rebaselined} if rebaselined else {})}
    return findings, kept, persisting, details


def _keep_failing(kept: list[dict[str, Any]], control: dict[str, Any]) -> None:
    """Контрольная не открылась или неузнаваема: ещё одна неудача; после LOST_AFTER подряд её заменит другая."""
    failures = int(control.get("failures") or 0) + 1
    if failures < LOST_AFTER:
        kept.append({**control, "failures": failures})


def _candidate_pairs(articles: dict[str, dict[str, Any]], meta: dict[str, dict[str, Any]],
                     controls: set[str]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Кандидаты, извлечённые сегодня, парой (статья в базе, свежее): для признаков поломки без эталона. Контрольные
    (и выбывшие сегодня) в паре с эталоном уже есть: второй раз та же статья дала бы «один заголовок у двух»."""
    return [({**meta[url], "stored_published_at": meta[url].get("published_at")}, fresh)
            for url, fresh in articles.items()
            if url in meta and url not in controls and fresh.get("status") == "ok"]


def _promote(kept: list[dict[str, Any]], articles: dict[str, dict[str, Any]], meta: dict[str, dict[str, Any]],
             controls: set[str], version: str, stamp: str) -> int:
    """Пополнить контрольные до трёх замеренными кандидатами, у которых всё извлеклось и узнаётся сохранённая статья;
    эталон: этот замер. Бывшая контрольная (и выбывшая сегодня) обратно не идёт."""
    titles = {rules.title_key(item.get("title")) for item in kept}
    heads = {rules.head_key(item.get("head")) for item in kept}
    urls = {item.get("url") for item in kept} | controls
    added = 0
    for url, fresh in articles.items():
        if len(kept) >= CONTROLS:
            break
        title, head = rules.title_key(fresh.get("title")), rules.head_key(fresh.get("head"))
        if (url in urls or fresh.get("status") != "ok" or int(fresh.get("chars") or 0) < CONTROL_MIN_CHARS
                or url not in meta or head in heads or (title and title in titles)):
            continue
        stored = {"title": meta[url].get("title"), "head": rules.head(meta[url].get("head"))}
        if not _same_article(stored, fresh):  # на адресе уже не та статья: заглушка, «не найдено», чужой текст
            continue
        kept.append({"url": url, "article_id": meta[url].get("id"), **_etalon(fresh, version, meta[url]),
                     "stored_published_at": _iso(meta[url].get("published_at")), "chosen_at": stamp,
                     "checked_at": stamp, "failures": 0})
        urls.add(url)
        heads.add(head)
        titles.add(title)
        added += 1
    return added


def judge_listing(listing: dict[str, Any], history: list[str], known_keys: set[str]):
    """Опора без селекторов по замеру ленты: находки и подробности."""
    findings: list[Finding] = []
    candidates = [_link_url(item) for item in listing.get("candidates") or [] if _link_url(item)]
    details: dict[str, Any] = {"candidates": len(candidates)}
    if (listing.get("selector") or {}).get("listing") == 0:
        findings.append(Finding(FEED_MISSES, "селектор блока ленты не находит узлов: "
                                             "сбор берёт ссылки со всей страницы"))
    templates = rules.derive_templates(history)
    share = rules.coverage(templates, history)
    if len(history) < TEMPLATE_MIN_ARTICLES or not templates or share < TEMPLATE_COVERAGE:
        details["reference"] = "нет шаблона адреса"
        return findings, details
    like = sum(1 for url in candidates if rules.matches(templates, url))
    if len(candidates) >= MENU_MIN_CANDIDATES and like == 0:
        findings.append(Finding(FEED_MISSES, f"из {len(candidates)} кандидатов ленты ни один не похож на статьи "
                                             f"источника ({rules.describe_template(templates[0])}): "
                                             "лента отдаёт не статьи"))
    candidate_keys = {normalize.url_key(url) for url in candidates}
    page = [(normalize.url_key(_link_url(item)), item) for item in listing.get("links") or []
            if _link_url(item) and rules.matches(templates, _link_url(item))]
    first_known = next((index for index, (key, _) in enumerate(page) if key in known_keys), None)
    top = page[:first_known] if first_known is not None else page[: config.REQUEST_ARTICLE_LIMIT]
    fresh = [item for key, item in top if key not in known_keys]
    # Лента с датами (у большинства кандидатов сбора дата есть): свежая статья тоже с датой, не старше кандидатов.
    # Иначе закреплённые старые материалы над лентой сходят за пропуск (China University of Petroleum на сухом прогоне
    # 30.11: четыре материала 2025 года без даты над двенадцатью свежими).
    dated = [moment for moment in (_link_date(item) for item in listing.get("candidates") or []) if moment]
    if candidates and len(dated) * 2 >= len(candidates):
        floor = min(dated)
        fresh = [item for item in fresh if (_link_date(item) or floor - timedelta(days=1)) >= floor]
    missed = [item for item in fresh if normalize.url_key(_link_url(item)) not in candidate_keys]
    details.update({"template": rules.describe_template(templates[0]), "coverage": round(share, 2),
                    "like_articles": like, "fresh": len(fresh), "missed": len(missed)})
    if len(missed) >= MISSED_MIN:
        details["missed_urls"] = [_link_url(item) for item in missed[:5]]
        findings.append(Finding(FEED_MISSES, f"свежих статей на странице, которых способ сбора не берёт: "
                                             f"{len(missed)}, например «{rules.quote(_link_title(missed[0]), 60)}»"))
    return findings, details


def judge_layout(layout: dict[str, Any], kind: str, skeleton: list[str] | None, now: datetime) -> Finding | None:
    """Каркас ленты (kind listing) или статей (article) против эталона; меняет layout на месте. Смена: сходство ниже
    порога, подтверждённое следующей проверкой (новый каркас похож сам на себя); случайная страница смены не даёт.
    Подтверждённая смена видна LAYOUT_NOTICE_CHECKS проверок подряд, считая эту."""
    if not skeleton:
        return None
    state = layout.setdefault(kind, {})
    base, pending = state.get("skeleton"), state.get("pending")
    if not base:
        state.update(skeleton=list(skeleton), pending=None)
        return None
    score = rules.similarity(skeleton, base) or 0.0
    if score >= rules.LAYOUT_SIMILARITY:
        state.update(skeleton=list(skeleton), pending=None)
    elif pending and (rules.similarity(skeleton, pending) or 0.0) >= rules.LAYOUT_SIMILARITY:
        state.update(skeleton=list(skeleton), pending=None, changed_at=now.isoformat(), similarity=round(score, 2),
                     notice=LAYOUT_NOTICE_CHECKS)
    else:
        state["pending"] = list(skeleton)
    notice = int(state.get("notice") or 0)
    changed = dates.as_utc(state.get("changed_at"))
    if notice <= 0 or changed is None:
        return None
    state["notice"] = notice - 1
    what = "ленты" if kind == "listing" else "страниц статей"
    similar = str(state.get("similarity", 0)).replace(".", ",")
    return Finding(LAYOUT_CHANGED, f"{what} {changed.astimezone(MSK):%d.%m} (сходство с прежней {similar}); "
                                   "контрольные статьи и опора без селекторов поломки не видят")


def nl_plan_due(planned_at: datetime | None, now: datetime) -> bool:
    """План проверки источнику NL: раз в сутки, с NL_PLAN_HOUR по Москве."""
    moment = now.astimezone(MSK)
    if moment.hour < NL_PLAN_HOUR:
        return False
    since = datetime.combine(moment.date(), time(NL_PLAN_HOUR), MSK)
    planned = dates.as_utc(planned_at)
    return planned is None or planned < since


def nl_plan(source: dict[str, Any], now: datetime | None = None) -> dict[str, Any] | None:
    """План проверки для задачи сбора источника NL (поле watch), если пора; помечает, что план ушёл. Совместимая
    добавка: сборка NL без второго шага поле пропускает, и источник судится как раньше."""
    from oiltech_digest.db import connection, source_watch_store

    if not applies(source):
        return None
    now = now or datetime.now(timezone.utc)
    source_id = int(source["id"])
    with connection.get_connection() as conn:
        passport = source_watch_store.passports(conn, [source_id]).get(source_id)
        if not nl_plan_due((passport or {}).get("nl_planned_at"), now):
            return None
        candidates = load_candidates(conn, [source]).get(source_id, [])
        source_watch_store.mark_nl_planned(conn, source_id, now)
        conn.commit()
    return plan(source, passport, candidates)
