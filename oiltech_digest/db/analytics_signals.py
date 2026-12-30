"""Анализ сигналов витрин за период: вкладки экрана «Статистика» («Сигналы», «Карта мира», «Взаимодействия») и
список сигналов за элементом графика.

Фильтры экрана (витрина, страна события, тема) действуют на сигналы витрин: «отобрано», «оценено», «в дайджесте» и
графики о них. Поток («пришло», источники и «Отбор») считается за период целиком: до «Отбора» у сигнала нет ни темы,
ни страны. Сигнал считается по дню первой находки, видимость та же, что у витрин (analytics). Выборка витрин
читается одним запросом и сводится в Python: условие видимости дорогое, а сигналов за период немного."""

from __future__ import annotations

import itertools
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Any

from psycopg.rows import dict_row

from oiltech_digest import colleague_materials, signal_card_filters
from oiltech_digest.db import analytics, connection, repository, showcase_cards
from oiltech_digest.ingestion.normalize import web_url
from oiltech_digest.processing.pipeline import SCORE_LABEL_BOUNDS

SHOWCASES = ("technology", "business")
STEPS = {"strong": "Сильный сигнал", "useful": "Полезный сигнал", "watch": "Наблюдать", "weak": "Слабый",
         "none": "Без балла"}
MATURITY = ("исследование", "прототип", "пилот/ОПИ", "коммерческое внедрение", "масштабное внедрение")
UNSET = "не определено"
# Связь компаний, о которой сообщил источник: общий сигнал с таким типом события. Остальное совместное упоминание.
DEAL_EVENTS = ("контракт", "сделка (M&A)", "партнёрство", "внедрение", "инвестиции")
STAGES = ("arrived", "selected", "rated", "digest")
ORIGIN_SOURCES = {"radar": "Поиск радара", "material": "Материалы коллег"}
PAGE = 30
TOP_SOURCES = 40
NETWORK_COMPANIES = 3000
NAMES_PER_SIGNAL = 6

_STREAM = f"{analytics._in_period('s.first_seen_at')} AND COALESCE(s.selector, '') <> 'otbor_trial'"
_SHOWCASE_SQL = {"technology": f"({analytics._TECH})", "business": f"({analytics._BUSINESS})"}
_VISIBLE = f"(({analytics._TECH}) OR ({analytics._BUSINESS}))"
_THEME = f"(CASE WHEN {repository.radar_topic_sql('%(unclassified)s')} THEN s.theme ELSE %(no_theme)s END)"
# Ступень балла карточки: записанная вторым вызовом «Карточки», у прежних карточек по прежней шкале, как на самой
# карточке (signal_scoring.step_word); без балла по правилу витрин.
_STEP = (f"(CASE WHEN NOT {repository.SIGNAL_SCORED_SQL} THEN 'none'"
         " WHEN s.score_band IN ('strong', 'useful', 'watch', 'weak') THEN s.score_band"
         " WHEN s.score >= %(band_strong)s THEN 'strong' WHEN s.score >= %(band_useful)s THEN 'useful'"
         " WHEN s.score >= %(band_watch)s THEN 'watch' ELSE 'weak' END)")
_MATURITY = ("(CASE WHEN s.technology_maturity IS NULL OR s.technology_maturity IN ('неприменимо', 'не определено')"
             " THEN 'не определено' ELSE s.technology_maturity END)")
_CLASS_SET = "COALESCE(s.technology_class, '') NOT IN ('', 'неприменимо', 'не определено')"
# Участники карточки: элементы списка participants_json; не список: участников нет.
_PARTICIPANTS = ("jsonb_array_elements(CASE WHEN jsonb_typeof(s.participants_json) = 'array'"
                 " THEN s.participants_json ELSE '[]'::jsonb END) p")
_MARKS = f"sfe.user_id IS NOT NULL AND {repository.FEEDBACK_IS_BLOCK_SQL}"
# Группа оценки отметки (хорошие, нейтральные, плохие, поправки), без оценки и прежние оценки; коды из словаря кода.
_GROUP = ("(CASE COALESCE(NULLIF(sfe.verdict, ''), 'none') "
          + " ".join(f"WHEN '{verdict}' THEN '{group}'" for verdict, group in analytics._VERDICT_GROUP.items())
          + " WHEN 'none' THEN 'none' ELSE 'other' END)")


class BadRequest(ValueError):
    """Параметр экрана не из справочника или элемент графика задан неверно: текст ошибки показывается человеку."""


@dataclass(frozen=True)
class Filters:
    showcase: str | None = None
    country: str | None = None
    theme: str | None = None

    @property
    def active(self) -> bool:
        return bool(self.showcase or self.country or self.theme)


@dataclass(frozen=True)
class Element:
    """Элемент графика, за которым открывается список: ровно один вид из полей."""

    stage: str | None = None
    source: int | None = None
    origin: str | None = None
    theme: str | None = None
    bucket: str | None = None
    tech_class: str | None = None
    maturity: str | None = None
    verdict_group: str | None = None
    step: str | None = None
    country: str | None = None
    company: str | None = None
    partner: str | None = None


def filters(showcase: str | None, country: str | None, theme: str | None) -> Filters:
    """Фильтры сверху экрана. Тема проверяется по базе в analysis и signals (справочник тем живёт в тегах)."""
    if showcase and showcase not in SHOWCASES:
        raise BadRequest(f"Неизвестная витрина: {showcase}")
    try:
        country = signal_card_filters.checked_country(country)
    except ValueError as exc:
        raise BadRequest(str(exc)) from None
    return Filters(showcase or None, country, (theme or "").strip() or None)


def step_sql() -> tuple[str, dict[str, int]]:
    """Ступень балла карточки s (коды STEPS) и параметры её порогов: для списков сигналов других разделов."""
    strong, useful, watch = SCORE_LABEL_BOUNDS
    return _STEP, {"band_strong": strong, "band_useful": useful, "band_watch": watch}


def _params(p: analytics.Period, f: Filters) -> dict[str, Any]:
    strong, useful, watch = SCORE_LABEL_BOUNDS
    return {"start": p.start, "end": p.end, "unit": p.unit, "unclassified": repository.SYSTEM_TAG_UNCLASSIFIED,
            "no_theme": repository.NO_THEME, "band_strong": strong, "band_useful": useful, "band_watch": watch,
            "showcase": f.showcase, "country": f.country, "theme": f.theme, "top_sources": TOP_SOURCES}


def _filtered(f: Filters, *, period: bool = True, country: bool = True) -> str:
    """Условие выборки витрин: период, витрина, страна события и тема из фильтров сверху."""
    parts = [_STREAM if period else "COALESCE(s.selector, '') <> 'otbor_trial'",
             _SHOWCASE_SQL.get(f.showcase or "", _VISIBLE)]
    if f.country and country:
        parts.append("%(country)s = ANY(s.event_countries)")
    if f.theme:
        parts.append(f"{_THEME} = %(theme)s")
    return " AND ".join(parts)


def _marked(f: Filters) -> str:
    """Карточки с отметками людей для согласия с платформой: витрина по категории карточки, а не по нынешней
    видимости («Не брать» и «Шум» администратора убирают карточку из витрин, а отметка остаётся), страна события и
    тема из фильтров. Период здесь у отметки, а не у карточки."""
    parts = ["COALESCE(s.selector, '') <> 'otbor_trial'"]
    if f.showcase:
        parts.append("s.signal_category = %(showcase)s")
    if f.country:
        parts.append("%(country)s = ANY(s.event_countries)")
    if f.theme:
        parts.append(f"{_THEME} = %(theme)s")
    return " AND ".join(parts)


def _named(key: str) -> str:
    return f"EXISTS (SELECT 1 FROM {_PARTICIPANTS} WHERE p->>'name' = %({key})s)"


def theme_names(cur) -> list[str]:
    """Темы фильтра: тематики заказчика (включённые корневые теги без «не классифицировано») и «Без темы»."""
    cur.execute("SELECT name FROM tags WHERE parent_id IS NULL AND enabled AND name <> %s ORDER BY name",
                (repository.SYSTEM_TAG_UNCLASSIFIED,))
    return [row["name"] for row in cur.fetchall()] + [repository.NO_THEME]


def _check_theme(themes: list[str], theme: str | None) -> None:
    if theme and theme not in themes:
        raise BadRequest(f"Неизвестная тема: {theme}")


def _selection_sql(where: str) -> str:
    return f"""
        SELECT s.id, {_THEME} AS theme, {analytics._bucket('s.first_seen_at')} AS bucket,
               CASE WHEN {_CLASS_SET} THEN s.technology_class END AS cls, {_MATURITY} AS maturity,
               s.event_countries AS countries, s.event_type, ({analytics._TECH}) AS tech,
               ({analytics._DIGEST}) AS digest, ({repository.SIGNAL_HAS_FEEDBACK_SQL}) AS rated,
               ARRAY(SELECT p->>'name' FROM {_PARTICIPANTS} WHERE btrim(COALESCE(p->>'name', '')) <> '') AS names
        FROM signals s
        WHERE {where}
    """


_SOURCES_SQL = f"""
    SELECT src.id AS source_id, src.name AS source, src.parse_strategy AS method, s.origin,
           count(*) AS brought,
           count(*) FILTER (WHERE s.otbor_decision = 'accept') AS accepted,
           count(*) FILTER (WHERE {_VISIBLE}) AS shown,
           count(*) FILTER (WHERE {_VISIBLE} AND {analytics._DIGEST}) AS digest
    FROM signals s
    LEFT JOIN articles a ON s.origin = 'feed' AND a.id = s.origin_article_id
    LEFT JOIN sources src ON src.id = a.source_id
    WHERE {_STREAM}
    GROUP BY 1, 2, 3, 4
    ORDER BY brought DESC, source NULLS LAST
    LIMIT %(top_sources)s
"""


def _agreement_sql(where: str) -> str:
    """Сколько карточек получили за период отметку с такой оценкой, по ступени их балла: в клетке столько же сигналов,
    сколько в списке за ней."""
    return f"""
        SELECT {_GROUP} AS grp, {_STEP} AS step, count(DISTINCT s.id) AS n
        FROM signal_feedback_events sfe
        JOIN signals s ON s.id = sfe.signal_id
        WHERE {_MARKS} AND {analytics._in_period('sfe.created_at')} AND {where}
        GROUP BY 1, 2
    """


def _verdict_group(verdict: str) -> str:
    if verdict == "none":
        return "none"
    return analytics._VERDICT_GROUP.get(verdict, "other")


def analysis(p: analytics.Period, f: Filters) -> dict[str, Any]:
    """Всё для вкладок «Сигналы», «Карта мира», «Взаимодействия» за период с фильтрами сверху (только администратору,
    как вся «Статистика»)."""
    params = _params(p, f)
    with connection.get_connection() as conn:
        conn.execute("SET LOCAL jit = off")
        cur = conn.cursor(row_factory=dict_row)
        themes = theme_names(cur)
        _check_theme(themes, f.theme)
        cur.execute(_selection_sql(_filtered(f)), params)
        rows = cur.fetchall()
        cur.execute(f"SELECT count(*) AS arrived FROM signals s WHERE {_STREAM}", params)
        arrived = int(cur.fetchone()["arrived"])
        cur.execute(_SOURCES_SQL, params)
        sources = cur.fetchall()
        cur.execute(_agreement_sql(_marked(f)), params)
        agreement = cur.fetchall()
        if f.country:
            cur.execute(f"SELECT DISTINCT unnest(s.event_countries) AS country FROM signals s "
                        f"WHERE {_filtered(f, country=False)}", params)
            options = sorted(row["country"] for row in cur.fetchall() if row["country"])
        else:
            options = sorted({country for row in rows for country in (row["countries"] or []) if country})
    return {
        "filters": {"showcase": f.showcase, "country": f.country, "theme": f.theme, "active": f.active},
        "options": {"themes": themes, "countries": options},
        "unit": p.unit,
        "buckets": p.buckets(),
        "conveyor": _conveyor(rows, arrived),
        "sources": [_source_row(row) for row in sources],
        "themes": _theme_cells(rows, p.buckets()),
        "tech": _tech_cells(rows),
        "agreement": _agreement_cells(agreement),
        "countries": _countries(rows),
        "network": _network(rows),
    }


def _conveyor(rows: list[dict], arrived: int) -> dict[str, int]:
    return {"arrived": arrived, "selected": len(rows),
            "rated": sum(1 for row in rows if row["rated"]), "digest": sum(1 for row in rows if row["digest"]),
            "technology": sum(1 for row in rows if row["tech"]),
            "business": sum(1 for row in rows if not row["tech"]),
            "no_country": sum(1 for row in rows if not row["countries"])}


def _source_row(row: dict) -> dict[str, Any]:
    label = row["source"] or ORIGIN_SOURCES.get(row["origin"]) or "Лента без источника"
    method = row["method"] if row["origin"] == "feed" else row["origin"]
    return {"source_id": row["source_id"], "origin": row["origin"], "label": label, "method": method,
            **{key: int(row[key] or 0) for key in ("brought", "accepted", "shown", "digest")}}


def _ordered(counter: Counter, last: str | None = None) -> list[str]:
    return sorted(counter, key=lambda name: (name == last, -counter[name], name))


def _theme_cells(rows: list[dict], buckets: list[str]) -> dict[str, Any]:
    totals = Counter(row["theme"] for row in rows)
    names = _ordered(totals, repository.NO_THEME)
    index, columns = {name: i for i, name in enumerate(names)}, {key: i for i, key in enumerate(buckets)}
    cells = Counter((index[row["theme"]], columns[row["bucket"]]) for row in rows if row["bucket"] in columns)
    return {"names": names, "totals": [totals[name] for name in names],
            "cells": [[t, b, n] for (t, b), n in sorted(cells.items())]}


def _tech_cells(rows: list[dict]) -> dict[str, Any]:
    pairs = Counter((row["cls"], row["maturity"]) for row in rows if row["cls"])
    totals = Counter()
    for (cls, _m), n in pairs.items():
        totals[cls] += n
    classes = _ordered(totals)
    seen = {m for (_c, m) in pairs}
    maturities = [m for m in (*MATURITY, UNSET) if m in seen]
    ci, mi = {c: i for i, c in enumerate(classes)}, {m: i for i, m in enumerate(maturities)}
    return {"classes": classes, "maturities": maturities,
            "cells": [[ci[c], mi[m], n] for (c, m), n in sorted(pairs.items(), key=lambda kv: (ci[kv[0][0]], mi[kv[0][1]]))]}


def _agreement_cells(rows: list[dict]) -> dict[str, Any]:
    return {"cells": [[row["grp"], row["step"], int(row["n"])] for row in sorted(rows, key=lambda row: (row["grp"], row["step"]))]}


def _countries(rows: list[dict]) -> list[dict[str, Any]]:
    total, tech = Counter(), Counter()
    for row in rows:
        for country in set(row["countries"] or []):
            total[country] += 1
            tech[country] += bool(row["tech"])
    return [{"country": name, "count": total[name], "technology": tech[name]} for name in _ordered(total)]


def _network(rows: list[dict]) -> dict[str, Any]:
    """Связи компаний: две компании связаны общим сигналом. Компании без партнёров в схему не идут."""
    signals, tech = Counter(), Counter()
    pairs: dict[tuple[str, str], list] = {}
    for row in rows:
        names = list(dict.fromkeys(name.strip() for name in row["names"] or [] if name and name.strip()))
        names = names[:NAMES_PER_SIGNAL]
        for name in names:
            signals[name] += 1
            tech[name] += bool(row["tech"])
        deal = row["event_type"] in DEAL_EVENTS
        for a, b in itertools.combinations(sorted(names), 2):
            entry = pairs.setdefault((a, b), [0, False])
            entry[0] += 1
            entry[1] = entry[1] or deal
    degree = Counter()
    for a, b in pairs:
        degree[a] += 1
        degree[b] += 1
    kept = sorted(degree, key=lambda name: (-degree[name], -signals[name], name))[:NETWORK_COMPANIES]
    index = {name: i for i, name in enumerate(kept)}
    links = sorted(((index[a], index[b], n, deal) for (a, b), (n, deal) in pairs.items() if a in index and b in index),
                   key=lambda link: (-link[2], link[0], link[1]))
    return {"companies": [[name, signals[name], tech[name]] for name in kept], "pairs": [list(link) for link in links],
            "total_companies": len(signals), "total_pairs": len(pairs)}


# Список за элементом графика.

_SORTS = {"new": "s.first_seen_at DESC, s.id DESC", "score": "s.score DESC NULLS LAST, s.first_seen_at DESC, s.id DESC"}


def _element_where(p: analytics.Period, f: Filters, e: Element, params: dict[str, Any], themes: list[str]) -> str:
    """Условие выборки за элементом; параметры дописываются в params. Значения только из справочников и периода."""
    kinds = [bool(e.stage), e.source is not None or bool(e.origin), bool(e.theme or e.bucket),
             bool(e.tech_class or e.maturity), bool(e.verdict_group or e.step), bool(e.country), bool(e.company)]
    if sum(kinds) != 1:
        raise BadRequest("Нужен ровно один элемент графика")
    if e.stage:
        if e.stage not in STAGES:
            raise BadRequest(f"Неизвестный этап: {e.stage}")
        extra = {"arrived": None, "selected": "", "rated": f" AND {repository.SIGNAL_HAS_FEEDBACK_SQL}",
                 "digest": f" AND {analytics._DIGEST}"}[e.stage]
        return _STREAM if extra is None else _filtered(f) + extra
    if e.source is not None:
        params["source"] = e.source
        return (f"{_STREAM} AND s.origin = 'feed' AND EXISTS (SELECT 1 FROM articles a "
                f"WHERE a.id = s.origin_article_id AND a.source_id = %(source)s)")
    if e.origin:
        if e.origin not in ORIGIN_SOURCES:
            raise BadRequest(f"Неизвестное происхождение: {e.origin}")
        params["origin"] = e.origin
        return f"{_STREAM} AND s.origin = %(origin)s"
    if e.theme or e.bucket:
        if e.theme not in themes or e.bucket not in p.buckets():
            raise BadRequest("Клетка темы вне периода или темы нет в справочнике")
        params.update(cell_theme=e.theme, bucket=e.bucket)
        return f"{_filtered(f)} AND {_THEME} = %(cell_theme)s AND {analytics._bucket('s.first_seen_at')} = %(bucket)s"
    if e.tech_class or e.maturity:
        if not e.tech_class or e.maturity not in (*MATURITY, UNSET):
            raise BadRequest("Ячейка радара технологий задана неверно")
        params.update(tech_class=e.tech_class, maturity=e.maturity)
        return f"{_filtered(f)} AND s.technology_class = %(tech_class)s AND {_MATURITY} = %(maturity)s"
    if e.verdict_group or e.step:
        if e.verdict_group not in analytics.VERDICT_GROUPS or e.step not in STEPS:
            raise BadRequest("Клетка согласия задана неверно")
        known = list(analytics._VERDICT_GROUP)
        params.update(step=e.step, known=known,
                      verdicts=[value for value, group in analytics._VERDICT_GROUP.items() if group == e.verdict_group])
        verdict = {"none": "COALESCE(sfe.verdict, '') = ''",
                   "other": "NOT (COALESCE(sfe.verdict, '') = '' OR sfe.verdict = ANY(%(known)s))"}.get(
            e.verdict_group, "sfe.verdict = ANY(%(verdicts)s)")
        return (f"{_marked(f)} AND {_STEP} = %(step)s AND EXISTS (SELECT 1 FROM signal_feedback_events "
                f"sfe WHERE sfe.signal_id = s.id AND {_MARKS} AND {analytics._in_period('sfe.created_at')} AND {verdict})")
    if e.country:
        try:
            params["in_country"] = signal_card_filters.checked_country(e.country)
        except ValueError as exc:
            raise BadRequest(str(exc)) from None
        return f"{_filtered(f)} AND %(in_country)s = ANY(s.event_countries)"
    params["company"] = e.company.strip()
    where = f"{_filtered(f)} AND {_named('company')}"
    if e.partner and e.partner.strip():
        params["partner"] = e.partner.strip()
        where += f" AND {_named('partner')}"
    return where


def _search(q: str | None, params: dict[str, Any]) -> str:
    """Поиск в списке: номер сигнала (можно со знаком «№») или слова заголовка."""
    text = (q or "").strip()
    if not text:
        return ""
    number = text.lstrip("№").strip()
    # Номер только из цифр ASCII и в пределах bigint: «²» и другие «цифры» Юникода ищутся как слова.
    if number.isascii() and number.isdigit() and len(number) <= 18:
        params["q_id"] = int(number)
        return " AND s.id = %(q_id)s"
    params["q_like"] = "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    return " AND COALESCE(NULLIF(s.title_ru, ''), s.title, '') ILIKE %(q_like)s"


def signals(p: analytics.Period, f: Filters, e: Element, *, q: str | None = None, sort: str = "new",
            offset: int = 0) -> dict[str, Any]:
    """Сигналы за элементом графика постранично (PAGE на страницу) с полями карточки для боковой панели."""
    if sort not in _SORTS:
        raise BadRequest(f"Неизвестный порядок: {sort}")
    params = _params(p, f)
    with connection.get_connection() as conn:
        conn.execute("SET LOCAL jit = off")
        cur = conn.cursor(row_factory=dict_row)
        themes = theme_names(cur)
        _check_theme(themes, f.theme)
        where = _element_where(p, f, e, params, themes) + _search(q, params)
        cur.execute(f"SELECT count(*) AS total FROM signals s WHERE {where}", params)
        total = int(cur.fetchone()["total"])
        cur.execute(f"SELECT s.id FROM signals s WHERE {where} ORDER BY {_SORTS[sort]} LIMIT %(page)s OFFSET %(offset)s",
                    {**params, "page": PAGE, "offset": max(0, int(offset))})
        ids = [int(row["id"]) for row in cur.fetchall()]
        items = _items(conn, cur, ids, params)
    return {"total": total, "offset": max(0, int(offset)), "page": PAGE, "items": items}


_VERDICT_LABELS = {value: short for value, short, _full in colleague_materials.VERDICTS}


def _cut(text: Any, limit: int) -> str:
    value = " ".join(str(text or "").split())
    return value if len(value) <= limit else value[: limit - 1].rstrip() + "…"


def _items(conn, cur, ids: list[int], params: dict[str, Any]) -> list[dict[str, Any]]:
    if not ids:
        return []
    cards = showcase_cards.read(conn, ids)
    pubs = showcase_cards.publications(conn, ids, limit=6)
    cur.execute(f"""
        SELECT s.id, CASE WHEN {analytics._TECH} THEN 'technology' WHEN {analytics._BUSINESS} THEN 'business' END
                 AS showcase,
               {_STEP} AS step, {_THEME} AS theme, ({analytics._DIGEST}) AS digest,
               ({repository.SIGNAL_HAS_FEEDBACK_SQL}) AS rated,
               to_char(s.first_seen_at AT TIME ZONE 'Europe/Moscow', 'YYYY-MM-DD') AS first_seen
        FROM signals s WHERE s.id = ANY(%(ids)s)
    """, {**params, "ids": ids})
    meta = {int(row["id"]): row for row in cur.fetchall()}
    cur.execute(f"""
        SELECT sfe.signal_id, COALESCE(NULLIF(sfe.verdict, ''), 'none') AS verdict, sfe.comment,
               to_char(sfe.created_at AT TIME ZONE 'Europe/Moscow', 'YYYY-MM-DD') AS day
        FROM signal_feedback_events sfe
        WHERE sfe.signal_id = ANY(%(ids)s) AND {_MARKS}
        ORDER BY sfe.created_at DESC
    """, {"ids": ids})
    marks: dict[int, list[dict]] = defaultdict(list)
    for row in cur.fetchall():
        if len(marks[row["signal_id"]]) < 6:
            group = _verdict_group(row["verdict"])
            marks[row["signal_id"]].append({"group": group, "label": _VERDICT_LABELS.get(row["verdict"], "Без оценки"),
                                            "comment": _cut(row["comment"], 300), "date": row["day"]})
    items = []
    for sid in ids:
        row, info = cards.get(sid), meta.get(sid)
        if not row or not info:
            continue
        status = "shown" if info["showcase"] else ("rejected" if row.get("otbor_decision") == "reject" else "outside")
        participants = row.get("participants_json") if isinstance(row.get("participants_json"), list) else []
        items.append({
            "id": sid, "title": showcase_cards.shown_title(row) or "", "showcase": info["showcase"], "status": status,
            "step": info["step"], "score": float(row["score"]) if row.get("score") is not None else None,
            "theme": info["theme"], "event_type": row.get("event_type"),
            "countries": list(row.get("event_countries") or []), "first_seen": info["first_seen"],
            "digest": bool(info["digest"]), "rated": bool(info["rated"]),
            "summary": _cut(row.get("summary") or row.get("thesis"), 700), "why": _cut(row.get("why_interesting"), 400),
            "participants": [{"name": _cut(part.get("name"), 120), "country": part.get("country") or None,
                              "quote": _cut(part.get("quote"), 240)}
                             for part in participants[:NAMES_PER_SIGNAL] if isinstance(part, dict) and part.get("name")],
            "publications": [{"title": _cut(pub.get("title_ru") or pub.get("title") or pub.get("source_url"), 200),
                              "publisher": pub.get("publisher") or None,
                              "date": _day(pub.get("published_at") or pub.get("created_at")),
                              "url": web_url(pub.get("source_url"))} for pub in pubs.get(sid, [])],
            "marks": marks.get(sid, []),
        })
    return items


def _day(value: Any) -> str | None:
    if value is None:
        return None
    return value.astimezone(analytics.MSK).date().isoformat() if hasattr(value, "astimezone") else str(value)[:10]
