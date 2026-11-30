"""Паспорт источника для второго шага сторожа вёрстки и суд по замеру страниц.

Паспорт (source_watch_passports): до трёх контрольных статей с эталоном (заголовок, дата, начало текста, длина),
снятым свежим извлечением, а не взятым из базы: в базе тексты бывают поправлены позже; версия кода извлечения, при
которой эталоны сняты; каркас ленты и общая часть каркаса контрольных статей. План: что замерить у источника. Суд:
находки по замеру, у каждой свой вердикт, и новый паспорт. Сети здесь нет: замер делает source_watch_pages, на ядре
или на воркере NL.

- Контрольные: расхождение у одной из нескольких считается правкой издателя (эталон переснимается без тревоги), у двух
  и больше или у единственной: тревога. После выката, который меняет код извлечения, эталоны переснимаются без
  тревоги (иначе каждый такой выкат, как правка заголовков 29.11 у 23 источников, давал бы ложные тревоги);
  признаки поломки без эталона (один заголовок, одно начало текста, одна дата у разных статей) действуют всегда.
- Опора без селекторов: шаблон адреса статей из истории источника; свежая статья: ссылка по шаблону, которой нет в
  базе, выше самой свежей собранной статьи на странице или с датой карточки за последние трое суток. Тревога: две
  свежие мимо способа сбора, или ни один кандидат сбора не похож на статью источника, или селектор блока ленты не
  находит узлов.
- Каркас: смена подтверждается следующей проверкой; подтверждённая смена видна сутки с лишним (две проверки подряд:
  одно сообщение), потом новый каркас становится эталоном.
- Один текст у разных статей: по базе, у трёх из шести последних статей одно начало текста.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from typing import Any

from oiltech_digest import config, feed_window
from oiltech_digest import source_watch_rules as rules
from oiltech_digest.ingestion import dates, normalize
from oiltech_digest.source_watch_pages import ARTICLE_STRATEGIES, LISTING_STRATEGIES

ARTICLE_DRIFT, SAME_TEXT, FEED_MISSES, LAYOUT_CHANGED = "article_drift", "same_text", "feed_misses", "layout_changed"

CONTROLS = 3
# Запасных кандидатов в плане сверх недостающих контрольных: страница может не открыться или текст не извлечься.
SPARE = 2
CONTROL_MIN_AGE_DAYS = 3  # свежую статью издатель ещё правит
CONTROL_MAX_AGE_DAYS = 365  # редкому источнику тоже нужны контрольные; берутся самые свежие из подходящих
CONTROL_MIN_CHARS = config.MIN_FULL_TEXT_CHARS
# Подряд неудач (страница не открылась, текст не извлёкся), после которых контрольная статья заменяется другой.
LOST_AFTER = 2
MISSED_MIN = 2
# Свежая по дате: ссылка ленты с датой карточки (как её видит сбор) не старше стольких суток. Так видна свежая статья
# и под блоком уже собранных (закреплённые, «главное»), где правило «выше самой свежей собранной» её не замечает.
FRESH_DAYS = 3
MENU_MIN_CANDIDATES = 3
TEMPLATE_MIN_ARTICLES = 10
TEMPLATE_COVERAGE = 0.8
# Подтверждённая смена каркаса видна две суточные проверки подряд: так её объявит правило двух проверок.
LAYOUT_NOTICE = timedelta(hours=30)
LATEST_TEXTS = 6
# План проверки источнику NL уходит в задаче сбора раз в сутки с этого часа по Москве: после окна радара (00:00-02:30)
# и до суточного прохода ядра (07:00), чтобы тот судил по сегодняшнему замеру.
NL_PLAN_HOUR = 3
MSK = feed_window.MSK


@dataclass(frozen=True)
class Finding:
    verdict: str
    reason: str


def applies(source: dict[str, Any]) -> bool:
    return (source.get("parse_strategy") or "").strip() in ARTICLE_STRATEGIES


def empty(source_id: int) -> dict[str, Any]:
    return {"source_id": int(source_id), "controls": [], "layout": {}, "extraction_version": ""}


def plan(source: dict[str, Any], passport: dict[str, Any] | None, candidates: list[dict[str, Any]]) -> dict:
    """Что замерить: ленту (у листинга и браузера) и статьи: контрольные и, если их меньше трёх, кандидатов
    с запасом."""
    controls = list((passport or {}).get("controls") or [])
    articles = [_plan_item(item) for item in controls]
    missing = CONTROLS - len(controls)
    if missing > 0:
        articles += [_plan_item(item) for item in pick_candidates(candidates, controls, missing + SPARE)]
    return {"listing": (source.get("parse_strategy") or "") in LISTING_STRATEGIES, "articles": articles}


def _plan_item(item: dict[str, Any]) -> dict[str, Any]:
    moment = dates.as_utc(item.get("published_at"))
    return {"url": item.get("url"), "title": item.get("title") or "",
            "published_at": moment.isoformat() if moment else None}


def pick_candidates(candidates: list[dict[str, Any]], controls: list[dict[str, Any]], count: int) -> list[dict]:
    """Кандидаты в контрольные: с разными заголовками и разным началом текста, из разных дней сбора. Начало текста,
    общее у двух кандидатов, не берётся вовсе: это общий блок страницы, а не статья."""
    heads = [rules.head(item.get("head"), rules.SHARED_HEAD_CHARS) for item in candidates]
    shared = {value for value in heads if value and heads.count(value) > 1}
    taken_titles = {rules.title_key(item.get("title")) for item in controls}
    taken_heads = {(item.get("head") or "")[: rules.SHARED_HEAD_CHARS] for item in controls}
    taken_urls = {item.get("url") for item in controls}
    taken_days: set[str] = set()
    picked = []
    for item, value in zip(candidates, heads):
        title, day = rules.title_key(item.get("title")), _collected_day(item)
        if (item.get("url") in taken_urls or not title or title in taken_titles or value in shared
                or value in taken_heads or day in taken_days):
            continue
        picked.append(item)
        taken_titles.add(title)
        taken_heads.add(value)
        taken_days.add(day)
        if len(picked) >= count:
            break
    return picked


def _collected_day(item: dict[str, Any]) -> str:
    moment = dates.as_utc(item.get("collected_at"))
    return moment.astimezone(MSK).date().isoformat() if moment else ""


def judge(source: dict[str, Any], passport: dict[str, Any] | None, measurement: dict[str, Any] | None, *,
          now: datetime, history: list[str], known_keys: set[str], texts: list[str],
          candidates: list[dict[str, Any]]) -> tuple[list[Finding], dict[str, Any], dict[str, Any]]:
    """Находки второго шага, новый паспорт и подробности для строки проверки. Нет замера (NL ещё не прислал, замер
    упал): только правило одного текста, паспорт прежний."""
    current = passport or empty(source["id"])
    new = {"source_id": int(source["id"]), "controls": list(current.get("controls") or []),
           "layout": {key: dict(value) for key, value in (current.get("layout") or {}).items()},
           "extraction_version": current.get("extraction_version") or ""}
    findings: list[Finding] = []
    details: dict[str, Any] = {}
    if measurement:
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
            found, listing_details = judge_listing(listing, history, known_keys, now)
            findings += found
            details["listing"] = listing_details
            layout = judge_layout(new["layout"], "listing", listing.get("skeleton"), now) or layout
        elif listing:
            details["listing"] = {"status": listing.get("status")}
        if layout:
            findings.append(layout)
    shared = rules.shared_head(texts)
    if shared:
        count, sample = shared
        findings.append(Finding(SAME_TEXT, f"у {count} из {len(texts)} последних статей одно начало текста: "
                                           f"«{rules.quote(sample)}»"))
    return findings, new, details


def _iso(value: Any) -> str | None:
    moment = dates.as_utc(value)
    return moment.isoformat() if moment else None


def _etalon(fresh: dict[str, Any], base: dict[str, Any] | None = None) -> dict[str, Any]:
    """Эталон из свежего извлечения. Заголовок и дату, которых путь со страницы не даёт (у RSS их даёт лента),
    эталон берёт прежними: из прошлого эталона или из сохранённой статьи, для подписи в причине."""
    checks = list(fresh.get("checks") or ())
    base = base or {}
    return {"title": (fresh.get("title") if "title" in checks else base.get("title")) or "",
            "published_at": _iso(fresh.get("published_at") if "date" in checks else base.get("published_at")),
            "head": fresh.get("head") or "", "chars": int(fresh.get("chars") or 0), "checks": checks}


def judge_controls(passport: dict[str, Any], articles: dict[str, dict[str, Any]], version: str,
                   candidates: list[dict[str, Any]], now: datetime):
    """Контрольные статьи по замеру: находки, новый список контрольных, адреса тех, что были контрольными и сегодня
    извлеклись (по ним сверяется каркас статей), и подробности."""
    stamp = now.isoformat()
    version_changed = bool(version) and passport.get("extraction_version") not in ("", None, version)
    kept, pairs, drifted, persisting, failed = [], [], [], [], []
    for control in passport.get("controls") or []:
        fresh = articles.get(control.get("url"))
        if fresh is None:  # не замеряли: замер упал целиком или старая сборка NL
            kept.append(control)
            continue
        if fresh.get("status") != "ok":
            failed.append(fresh.get("status") or "?")
            failures = int(control.get("failures") or 0) + 1
            if failures < LOST_AFTER:
                kept.append({**control, "failures": failures})
            continue
        persisting.append(control["url"])
        pairs.append((control, fresh))
        differences = rules.control_differences(control, fresh)
        updated = {**control, "failures": 0, "checked_at": stamp}
        if differences and version_changed:
            updated = {**updated, **_etalon(fresh, control)}
        elif differences:
            drifted.append((len(kept), control, differences))
        kept.append(updated)
    findings: list[Finding] = []
    if drifted and (len(drifted) >= 2 or len(pairs) == 1):
        _, control, differences = drifted[0]
        findings.append(Finding(ARTICLE_DRIFT, f"у {len(drifted)} из {len(pairs)} контрольных статей: "
                                               f"{differences[0]} (статья «{rules.quote(control.get('title'), 60)}»)"))
    else:
        # Одна из нескольких разошлась, остальные сходятся: правка издателя, эталон переснимается.
        for position, control, _ in drifted:
            kept[position] = {**kept[position], **_etalon(articles[control["url"]], control)}
    measured = [item for item in articles.values()]
    if len(measured) >= 2 and not any(item.get("status") == "ok" for item in measured):
        statuses = sorted({_status_text(item.get("status")) for item in measured})
        findings.append(Finding(ARTICLE_DRIFT, f"ни одна из {len(measured)} статей не извлеклась: "
                                               f"{', '.join(statuses)}"))
    for kind, text in rules.cross_signs(pairs):
        findings.append(Finding(SAME_TEXT if kind == "text" else ARTICLE_DRIFT, text))
    added = _promote(kept, articles, candidates, stamp)
    details = {"checked": len(pairs), "differ": len(drifted), "failed": len(failed), "added": added,
               "controls": len(kept), **({"rebaselined": True} if version_changed else {})}
    return findings, kept, persisting, details


_STATUS_TEXT = {"fetch_failed": "страница не открылась", "redirected_home": "увод на главную сайта",
                "too_short": "текст не извлёкся", "not_found": "поста нет в канале",
                "playwright_unavailable": "браузер недоступен", "unsupported": "адрес не разобрать"}


def _status_text(status: Any) -> str:
    value = str(status or "")
    return _STATUS_TEXT.get(value) or ("сбой разбора" if value.startswith("error:") else value or "неизвестно")


def _promote(kept: list[dict[str, Any]], articles: dict[str, dict[str, Any]], candidates: list[dict[str, Any]],
             stamp: str) -> int:
    """Пополнить контрольные до трёх замеренными кандидатами, у которых всё извлеклось; эталон: этот замер."""
    meta = {item.get("url"): item for item in candidates}
    titles = {rules.title_key(item.get("title")) for item in kept}
    heads = {(item.get("head") or "")[: rules.SHARED_HEAD_CHARS] for item in kept}
    urls = {item.get("url") for item in kept}
    added = 0
    for url, fresh in articles.items():
        if len(kept) >= CONTROLS:
            break
        title, value = rules.title_key(fresh.get("title")), (fresh.get("head") or "")[: rules.SHARED_HEAD_CHARS]
        if (url in urls or fresh.get("status") != "ok" or int(fresh.get("chars") or 0) < CONTROL_MIN_CHARS
                or url not in meta or value in heads or (title and title in titles)):
            continue
        kept.append({"url": url, "article_id": meta[url].get("id"), **_etalon(fresh, meta[url]), "chosen_at": stamp,
                     "checked_at": stamp, "failures": 0})
        urls.add(url)
        heads.add(value)
        titles.add(title)
        added += 1
    return added


def judge_listing(listing: dict[str, Any], history: list[str], known_keys: set[str], now: datetime | None = None):
    """Опора без селекторов по замеру ленты: находки и подробности."""
    findings: list[Finding] = []
    candidates = [item[0] for item in listing.get("candidates") or [] if item and item[0]]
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
    page = [(normalize.url_key(item[0]), item) for item in listing.get("links") or []
            if item and item[0] and rules.matches(templates, item[0])]
    first_known = next((index for index, (key, _) in enumerate(page) if key in known_keys), None)
    top = {key for key, _ in (page[:first_known] if first_known is not None else page[: config.REQUEST_ARTICLE_LIMIT])}
    fresh = [item for key, item in page if key not in known_keys and (key in top or _recent(item, now))]
    missed = [item for item in fresh if normalize.url_key(item[0]) not in candidate_keys]
    details.update({"template": rules.describe_template(templates[0]), "coverage": round(share, 2),
                    "like_articles": like, "fresh": len(fresh), "missed": len(missed)})
    if len(missed) >= MISSED_MIN:
        details["missed_urls"] = [item[0] for item in missed[:5]]
        findings.append(Finding(FEED_MISSES, f"свежих статей на странице, которых способ сбора не берёт: "
                                             f"{len(missed)}, например «{rules.quote(missed[0][1], 60)}»"))
    return findings, details


def _recent(item: list[Any], now: datetime | None) -> bool:
    moment = dates.as_utc(item[2] if len(item) > 2 else None)
    return bool(now and moment and now - timedelta(days=FRESH_DAYS) <= moment <= now + timedelta(days=1))


def judge_layout(layout: dict[str, Any], kind: str, skeleton: list[str] | None, now: datetime) -> Finding | None:
    """Каркас ленты (kind listing) или статей (article) против эталона; меняет layout на месте. Смена: сходство ниже
    порога, подтверждённое следующей проверкой (новый каркас похож сам на себя); случайная страница смены не даёт."""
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
        state.update(skeleton=list(skeleton), pending=None, changed_at=now.isoformat(), similarity=round(score, 2))
    else:
        state["pending"] = list(skeleton)
    changed = dates.as_utc(state.get("changed_at"))
    if changed is None or now - changed >= LAYOUT_NOTICE:
        return None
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
        candidates = source_watch_store.control_candidates(
            conn, [source_id], min_age_days=CONTROL_MIN_AGE_DAYS, max_age_days=CONTROL_MAX_AGE_DAYS,
            min_chars=CONTROL_MIN_CHARS).get(source_id, [])
        source_watch_store.mark_nl_planned(conn, source_id, now)
        conn.commit()
    return plan(source, passport, candidates)
