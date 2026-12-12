"""Статистика платформы за период: экран «Статистика» и его выгрузка в Excel.

Период: дни по Москве с since по until включительно («Сегодня», последние 7 и 30 дней или любые даты). Сравнение: такой
же отрезок прямо перед периодом. Ряды по часам (один день), по дням (до 62 дней), по неделям (до 366), дальше по
месяцам.

Сначала ключевое: сколько сигналов пришло (лента, поиск радара, материалы коллег), сколько из них видно в витринах и
сколько в дайджесте; кто и сколько сделал (отметки обратной связи, «в дайджест», решения по предложениям, материалы);
какие оценки ставили; затраты в рублях. Подробно: путь статьи ленты, источники, темы отобранного, интерес (просмотры и
место), общества.

Сигнал считается по дню первой находки, как «Поступил» на витрине; «отобрано» и «в дайджесте» это нынешняя видимость
в витрине тех, кто пришёл в период, тем же условием, что у витрин. Статья ленты считается по дню сбора: по дню
публикации архивные ленты искажали бы работу периода. Тема и балл статьи берутся у публикации
(repository.publication_joins). Пороги «сильного» и «топа» по ступеням балла сигнала (SIGNAL_SCORE_BANDS)."""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from psycopg.rows import dict_row

from oiltech_digest import colleague_materials, config, feed_window, fx, interest
from oiltech_digest.db import connection, marks, profile_store, repository
from oiltech_digest.db.repository import publication_joins

TZ = "Europe/Moscow"
MSK = feed_window.MSK
MAX_DAYS = 731
EARLIEST = date(2020, 1, 1)
NO_SOCIETY = "Без общества"

ORIGINS = {"feed": "Лента", "radar": "Поиск радара", "material": "Материалы коллег"}
SHOWCASES = {"technology": "Технологический радар", "business": "Бизнес-лента"}
ACTIONS = {"feedback": "Отметки обратной связи", "digest": "«В дайджест»", "decisions": "Решения по предложениям",
           "materials": "Материалы"}
PLACES = {"site": "Сайт", "cabinet": "Кабинет", "bot": "Бот"}
VERDICT_GROUPS = {"good": "Хорошие", "neutral": "Нейтральные", "bad": "Плохие", "fix": "Поправки",
                  "none": "Без оценки", "other": "Прежние оценки"}
_VERDICT_GROUP = {
    "strong_signal": "good", "approved": "good", "watch_later": "neutral", "background_material": "neutral",
    "reject": "bad", "wrong_domain": "bad", "wrong_block": "fix", "merge_duplicate": "fix", "overrated": "fix",
}
# Куда ушли деньги ИИ: радар своей строкой (стадии radar_*), агенты своими, остальное лента (суть, перевод,
# перепечатки). Сбор LinkedIn через Apify идёт тем же учётом, но это не ИИ: своя строка затрат.
AREAS = {
    "feed": "Лента: суть, перевод, перепечатки", "radar": "Технологический радар", "otbor": "«Отбор»",
    "signal_card": "«Карточка»", "signal_scores": "Баллы «Карточки»", "feedback_mark": "Агент обратной связи",
    "feedback_weekly": "Недельное сведение правил", "text_fit": "Подгонка текста человека",
    "rule_check": "Проверка правил", "feedback_review": "Разбор обратной связи",
}
_OWN_AREAS = tuple(area for area in AREAS if area not in ("feed", "radar"))


class BadPeriod(ValueError):
    """Период нельзя посчитать: текст ошибки показывается человеку."""


@dataclass(frozen=True)
class Period:
    since: date
    until: date

    @property
    def days(self) -> int:
        return (self.until - self.since).days + 1

    @property
    def start(self) -> datetime:
        return datetime.combine(self.since, time.min, tzinfo=MSK)

    @property
    def end(self) -> datetime:
        return datetime.combine(self.until + timedelta(days=1), time.min, tzinfo=MSK)

    @property
    def unit(self) -> str:
        if self.days == 1:
            return "hour"
        if self.days <= 62:
            return "day"
        return "week" if self.days <= 366 else "month"

    def previous(self) -> Period:
        return Period(self.since - timedelta(days=self.days), self.since - timedelta(days=1))

    def buckets(self) -> list[str]:
        """Начала интервалов ряда в том виде, в каком их отдаёт база (_bucket): «ГГГГ-ММ-ДДTЧЧ:ММ» по Москве."""
        if self.unit == "hour":
            return [f"{self.since.isoformat()}T{hour:02d}:00" for hour in range(24)]
        if self.unit == "day":
            return [f"{(self.since + timedelta(days=index)).isoformat()}T00:00" for index in range(self.days)]
        if self.unit == "week":
            day, step = self.since - timedelta(days=self.since.weekday()), timedelta(days=7)
        else:
            day, step = self.since.replace(day=1), None
        keys = []
        while day <= self.until:
            keys.append(f"{day.isoformat()}T00:00")
            day = day + step if step else (day.replace(day=28) + timedelta(days=4)).replace(day=1)
        return keys

    def month_share(self) -> float:
        """Доля месячной суммы за дни периода: день весит 1/(дней в его месяце)."""
        return sum(1 / calendar.monthrange(day.year, day.month)[1]
                   for day in (self.since + timedelta(days=index) for index in range(self.days)))


def period(since: date, until: date, *, today: date | None = None) -> Period:
    """Проверенный период: конец не раньше начала, не в будущем (обрезается до сегодня), не длиннее MAX_DAYS."""
    today = today or datetime.now(MSK).date()
    if until < since:
        raise BadPeriod("Конец периода раньше начала")
    if since < EARLIEST:
        raise BadPeriod(f"Статистика есть с {EARLIEST.strftime('%d.%m.%Y')}")
    if since > today:
        raise BadPeriod("Период ещё не начался")
    until = min(until, today)
    if (until - since).days + 1 > MAX_DAYS:
        raise BadPeriod("Период длиннее двух лет")
    return Period(since, until)


def score_thresholds() -> dict[str, int]:
    """С какого балла публикация «сильный сигнал» и «топ»: нижние границы ступеней «полезный» и «сильный» балла сигнала
    (SIGNAL_SCORE_BANDS: сильный, полезный, наблюдать); бизнес-лента подписывает те же сигналы «Полезный» и
    «Сильный»."""
    strong, useful = config.SIGNAL_SCORE_BANDS[:2]
    return {"strong": useful, "top": strong}


def _bucket(column: str) -> str:
    return f"to_char(date_trunc(%(unit)s, {column} AT TIME ZONE '{TZ}'), 'YYYY-MM-DD\"T\"HH24:MI')"


def _in_period(column: str) -> str:
    return f"{column} >= %(start)s AND {column} < %(end)s"


_TECH = repository.showcase_visible_sql("technology")
_BUSINESS = repository.showcase_visible_sql("business")
_DIGEST = repository.signal_digest_sql("s")
_SIGNAL_FIELDS = ("arrived", "feed", "radar", "material", "technology", "business", "digest_technology",
                  "digest_business")


def _signals_sql(grouped: bool) -> str:
    bucket = _bucket("s.first_seen_at") + " AS bucket," if grouped else ""
    group = "GROUP BY 1" if grouped else ""
    return f"""
        SELECT {bucket}
               count(*) AS arrived,
               count(*) FILTER (WHERE s.origin = 'feed') AS feed,
               count(*) FILTER (WHERE s.origin = 'radar') AS radar,
               count(*) FILTER (WHERE s.origin = 'material') AS material,
               count(*) FILTER (WHERE {_TECH}) AS technology,
               count(*) FILTER (WHERE {_BUSINESS}) AS business,
               count(*) FILTER (WHERE ({_TECH}) AND {_DIGEST}) AS digest_technology,
               count(*) FILTER (WHERE ({_BUSINESS}) AND {_DIGEST}) AS digest_business
        FROM signals s
        WHERE {_in_period('s.first_seen_at')} AND COALESCE(s.selector, '') <> 'otbor_trial'
        {group}
    """


# Учётки, которых «Статистика» не считает участниками (config.ANALYTICS_EXCLUDED_USER_IDS): исполнители, вторые учётки.
_EXCLUDED = "%(excluded)s::bigint[]"

# Действия людей одной таблицей: отметка обратной связи (запись блока ОС, как её считают витрины) и «в дайджест» из
# журнала отметок, решение по предложению (одно на предложение, сколько бы строк решения у него ни было), материал
# со своей учёткой. Итог подгонки текста пишет агент от имени автора отметки: это не действие человека.
_ACTS_SQL = f"""
    SELECT sfe.user_id,
           CASE WHEN sfe.event_type = 'added_to_digest' THEN 'digest' ELSE 'feedback' END AS kind,
           sfe.created_at AS at,
           CASE WHEN sfe.event_type = 'added_to_digest' THEN NULL
                ELSE COALESCE(NULLIF(sfe.verdict, ''), 'none') END AS verdict
    FROM signal_feedback_events sfe
    WHERE sfe.user_id IS NOT NULL AND {_in_period('sfe.created_at')} AND NOT (sfe.user_id = ANY({_EXCLUDED}))
      AND (sfe.event_type = 'added_to_digest' OR {repository.FEEDBACK_IS_BLOCK_SQL})
    UNION ALL
    SELECT d.user_id, 'decisions', min(d.created_at), NULL
    FROM feedback_actions d
    WHERE d.kind = 'decision' AND d.user_id IS NOT NULL AND d.parent_id IS NOT NULL AND {_in_period('d.created_at')}
      AND NOT (d.user_id = ANY({_EXCLUDED}))
    GROUP BY d.user_id, d.parent_id
    UNION ALL
    SELECT m.user_id, 'materials', m.created_at, NULL
    FROM colleague_materials m
    WHERE m.user_id IS NOT NULL AND {_in_period('m.created_at')} AND NOT (m.user_id = ANY({_EXCLUDED}))
"""
_ACT_COUNTS = ", ".join(f"count(a.kind) FILTER (WHERE a.kind = '{kind}') AS {kind}" for kind in ACTIONS)
_PEOPLE_SQL = f"""
    WITH acts AS ({_ACTS_SQL})
    SELECT u.id AS user_id, {profile_store.admin_author_sql('u')} AS person, so.name AS society,
           {_ACT_COUNTS}, count(a.kind) AS total
    FROM users u
    LEFT JOIN acts a ON a.user_id = u.id
    LEFT JOIN societies so ON so.id = u.society_id
    WHERE (u.admitted_at IS NOT NULL OR a.user_id IS NOT NULL) AND NOT (u.id = ANY({_EXCLUDED}))
    GROUP BY u.id, so.name
    ORDER BY total DESC, person
"""
_ACT_SERIES_SQL = f"""
    WITH acts AS ({_ACTS_SQL})
    SELECT {_bucket('a.at')} AS bucket, {_ACT_COUNTS}, count(DISTINCT a.user_id) AS people
    FROM acts a
    GROUP BY 1
"""
_ACT_TOTAL_SQL = f"WITH acts AS ({_ACTS_SQL}) SELECT count(*) AS total, count(DISTINCT user_id) AS people FROM acts"
_VERDICTS_SQL = f"WITH acts AS ({_ACTS_SQL}) SELECT verdict, count(*) AS n FROM acts WHERE kind = 'feedback' GROUP BY 1"
_SOCIETIES_SQL = f"""
    WITH acts AS ({_ACTS_SQL})
    SELECT COALESCE(so.name, %(no_society)s) AS society, count(DISTINCT a.user_id) AS people, count(*) AS actions
    FROM acts a
    JOIN users u ON u.id = a.user_id
    LEFT JOIN societies so ON so.id = u.society_id
    GROUP BY 1
    ORDER BY 3 DESC, 1
"""

_AREA_SQL = (
    "CASE WHEN r.stage LIKE 'radar\\_%%' THEN 'radar'"
    " WHEN r.stage = ANY(%(own_areas)s::text[]) THEN r.stage ELSE 'feed' END"
)
_COST_AREAS_SQL = f"""
    SELECT {_AREA_SQL} AS area, count(*) AS calls, COALESCE(sum(r.cost_usd), 0) AS cost_usd
    FROM ai_processing_runs r
    WHERE {_in_period('r.created_at')} AND r.provider IS DISTINCT FROM 'apify'
    GROUP BY 1
    ORDER BY 3 DESC, 1
"""


def _cost_sql(grouped: bool) -> str:
    bucket = _bucket("r.created_at") + " AS bucket," if grouped else ""
    group = "GROUP BY 1" if grouped else ""
    return f"""
        SELECT {bucket}
               COALESCE(sum(r.cost_usd) FILTER (WHERE r.provider IS DISTINCT FROM 'apify'), 0) AS ai_usd,
               COALESCE(sum(r.cost_usd) FILTER (WHERE r.provider = 'apify'), 0) AS apify_usd,
               count(*) FILTER (WHERE r.provider = 'apify') AS apify_runs
        FROM ai_processing_runs r
        WHERE {_in_period('r.created_at')}
        {group}
    """


# Время до сигнала: от публикации до готового балла. Только свежие публикации (не старше 30 дней к сбору): архивная
# лента, впервые собранная, дала бы «сигнал через полгода», хотя платформа тут ни при чём.
_SPEED_FILTER = (
    "a.published_at IS NOT NULL AND pub.scored_at >= a.published_at "
    "AND a.collected_at - a.published_at < interval '30 days'"
)
_SPEED_HOURS = "extract(epoch FROM pub.scored_at - a.published_at) / 3600"
_ARTICLE_JOINS = f"""
    LEFT JOIN article_cards c ON c.article_id = a.id
    LEFT JOIN LATERAL (SELECT {feed_window.relevance_sql('a', 'c')} AS relevant) rel ON TRUE
    {publication_joins('a')}
"""
FEED_FIELDS = ("collected", "relevant", "rejected", "summarized", "scored", "strong", "top", "digest_selected", "en",
               "full_text", "hidden", "reprints", "sources_active", "sources_relevant", "sources_strong")
_FEED_SQL = f"""
    SELECT count(*) AS collected,
           count(*) FILTER (WHERE rel.relevant IS TRUE) AS relevant,
           count(*) FILTER (WHERE rel.relevant IS FALSE) AS rejected,
           count(*) FILTER (WHERE rel.relevant IS TRUE AND COALESCE(c.summary, '') <> '') AS summarized,
           count(*) FILTER (WHERE pub.total_score IS NOT NULL) AS scored,
           count(*) FILTER (WHERE pub.total_score >= %(strong_from)s) AS strong,
           count(*) FILTER (WHERE pub.total_score >= %(top_from)s) AS top,
           count(*) FILTER (WHERE {marks.article_marked_sql('a.id', 'digest')} OR c.status = 'digest') AS digest_selected,
           count(*) FILTER (WHERE a.language = 'en') AS en,
           count(*) FILTER (WHERE a.full_text_status = 'ok') AS full_text,
           count(*) FILTER (WHERE a.pending_deletion) AS hidden,
           count(*) FILTER (WHERE EXISTS (SELECT 1 FROM article_reprints r WHERE r.article_id = a.id)) AS reprints,
           count(DISTINCT a.source_id) AS sources_active,
           count(DISTINCT a.source_id) FILTER (WHERE rel.relevant IS TRUE) AS sources_relevant,
           count(DISTINCT a.source_id) FILTER (WHERE pub.total_score >= %(strong_from)s) AS sources_strong,
           percentile_cont(0.5) WITHIN GROUP (ORDER BY {_SPEED_HOURS}) FILTER (WHERE {_SPEED_FILTER}) AS speed_p50_hours,
           percentile_cont(0.9) WITHIN GROUP (ORDER BY {_SPEED_HOURS}) FILTER (WHERE {_SPEED_FILTER}) AS speed_p90_hours
    FROM articles a
    {_ARTICLE_JOINS}
    WHERE {_in_period('a.collected_at')}
"""
_SOURCES_SQL = f"""
    SELECT a.source_id, src.name AS source, count(*) AS collected,
           count(*) FILTER (WHERE rel.relevant IS TRUE) AS relevant,
           count(*) FILTER (WHERE pub.total_score >= %(strong_from)s) AS strong
    FROM articles a
    JOIN sources src ON src.id = a.source_id
    {_ARTICLE_JOINS}
    WHERE {_in_period('a.collected_at')}
    GROUP BY 1, 2
    HAVING count(*) FILTER (WHERE rel.relevant IS TRUE) > 0
    ORDER BY strong DESC, relevant DESC, source
    LIMIT %(top)s
"""
# Тема отобранного: тема «Карточки» из тематик заказчика, остальное («не классифицировано», ранние карточки со
# свободной темой, пусто) одной строкой «Без темы», как на витрине.
_THEMES_SQL = f"""
    SELECT CASE WHEN {repository.radar_topic_sql("%(unclassified)s")} THEN s.theme ELSE %(no_theme)s END AS theme,
           count(*) FILTER (WHERE {_TECH}) AS technology,
           count(*) FILTER (WHERE {_BUSINESS}) AS business
    FROM signals s
    WHERE {_in_period('s.first_seen_at')} AND (({_TECH}) OR ({_BUSINESS}))
    GROUP BY 1
"""
_PLACES_SQL = f"""
    SELECT {_bucket('created_at')} AS bucket, place, count(*) AS n
    FROM interest_events
    WHERE {_in_period('created_at')}
    GROUP BY 1, 2
"""
_INTEREST_KINDS_SQL = f"""
    SELECT kind, count(*) AS n, count(DISTINCT COALESCE(user_id::text, 'tg' || tg_user_id::text)) AS people
    FROM interest_events
    WHERE {_in_period('created_at')}
    GROUP BY 1
    ORDER BY 2 DESC, 1
"""


def _plain(value: Any) -> Any:
    return float(value) if isinstance(value, Decimal) else value


def _rows(cur, sql: str, params: dict[str, Any]) -> list[dict[str, Any]]:
    cur.execute(sql, params)
    return [{key: _plain(value) for key, value in row.items()} for row in cur.fetchall()]


def _one(cur, sql: str, params: dict[str, Any]) -> dict[str, Any]:
    rows = _rows(cur, sql, params)
    return rows[0] if rows else {}


def _series(rows: list[dict[str, Any]], keys: list[str], fields: tuple[str, ...] | list[str],
            cast=int) -> dict[str, list]:
    by_bucket = {row["bucket"]: row for row in rows}
    return {field: [cast(by_bucket.get(key, {}).get(field) or 0) for key in keys] for field in fields}


def _ints(row: dict[str, Any], fields: tuple[str, ...]) -> dict[str, int]:
    return {field: int(row.get(field) or 0) for field in fields}


def _verdicts(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Все оценки формы по порядку формы (нули тоже), затем «без оценки» и прежние оценки, если такие были."""
    counts = {row["verdict"]: int(row["n"]) for row in rows}
    result = [{"verdict": value, "label": short, "group": _VERDICT_GROUP[value], "count": counts.pop(value, 0)}
              for value, short, _full in colleague_materials.VERDICTS]
    result.append({"verdict": "none", "label": "Без оценки", "group": "none", "count": counts.pop("none", 0)})
    result += [{"verdict": value, "label": value, "group": "other", "count": count}
               for value, count in sorted(counts.items())]
    return result


TOP_SOURCES = 10


def period_stats(p: Period) -> dict[str, Any]:
    """Всё для экрана «Статистика» за период одним ответом (только администратору: в нём работа каждого человека и
    деньги). Период, который ещё идёт, сравнивается с прошлым отрезком до того же часа: «сегодня до обеда» против
    «вчера до обеда», а не против целых суток."""
    now = datetime.now(MSK)
    today = now.date()
    keys = p.buckets()
    previous = p.previous()
    elapsed = min(p.end, max(now, p.start)) - p.start
    thresholds = score_thresholds()
    params = {"start": p.start, "end": p.end, "unit": p.unit, "strong_from": thresholds["strong"],
              "top_from": thresholds["top"], "top": TOP_SOURCES, "no_society": NO_SOCIETY,
              "unclassified": repository.SYSTEM_TAG_UNCLASSIFIED, "no_theme": repository.NO_THEME,
              "excluded": list(config.ANALYTICS_EXCLUDED_USER_IDS), "own_areas": list(_OWN_AREAS)}
    before = {**params, "start": previous.start, "end": previous.start + elapsed}
    with connection.get_connection() as conn:
        # Видимость витрин планировщик переоценивает, и JIT съедает время запроса (как у витрин).
        conn.execute("SET LOCAL jit = off")
        cur = conn.cursor(row_factory=dict_row)
        signal_series = _series(_rows(cur, _signals_sql(True), params), keys, _SIGNAL_FIELDS)
        signals_before = _ints(_one(cur, _signals_sql(False), before), _SIGNAL_FIELDS)
        people_rows = _rows(cur, _PEOPLE_SQL, params)
        act_series = _series(_rows(cur, _ACT_SERIES_SQL, params), keys, (*ACTIONS, "people"))
        acts_before = _one(cur, _ACT_TOTAL_SQL, before)
        verdict_rows = _rows(cur, _VERDICTS_SQL, params)
        societies = _rows(cur, _SOCIETIES_SQL, params)
        cost_series = _series(_rows(cur, _cost_sql(True), params), keys, ("ai_usd", "apify_usd"), float)
        cost_total = _one(cur, _cost_sql(False), params)
        cost_before = _one(cur, _cost_sql(False), before)
        areas = _rows(cur, _COST_AREAS_SQL, params)
        feed = _one(cur, _FEED_SQL, params)
        sources = _rows(cur, _SOURCES_SQL, params)
        themes = _rows(cur, _THEMES_SQL, params)
        place_rows = _rows(cur, _PLACES_SQL, params)
        interest_kinds = _rows(cur, _INTEREST_KINDS_SQL, params)
        counts = _one(cur, f"""
            SELECT (SELECT count(*) FROM users WHERE admitted_at IS NOT NULL AND NOT (id = ANY({_EXCLUDED}))) AS admitted,
                   (SELECT count(*) FROM sources WHERE enabled AND archived_at IS NULL) AS sources_enabled,
                   (SELECT count(*) FROM background_jobs WHERE kind = 'digest_export' AND status = 'ok'
                      AND {_in_period('created_at')}) AS digest_exports
        """, params)

    rows = [{**row, **_ints(row, (*ACTIONS, "total"))} for row in people_rows]
    totals = {kind: sum(row[kind] for row in rows) for kind in (*ACTIONS, "total")}
    places_by_bucket = {}
    for row in place_rows:
        places_by_bucket.setdefault(row["bucket"], {"bucket": row["bucket"]})[row["place"]] = row["n"]
    place_series = _series(list(places_by_bucket.values()), keys, tuple(PLACES))
    return {
        "period": {"since": p.since.isoformat(), "until": p.until.isoformat(), "days": p.days, "unit": p.unit,
                   "previous": {"since": previous.since.isoformat(), "until": previous.until.isoformat()},
                   "today": today.isoformat(), "timezone": TZ},
        "buckets": keys,
        "signals": {"total": {field: sum(values) for field, values in signal_series.items()},
                    "previous": signals_before, "series": signal_series},
        "people": {"rows": rows, "totals": totals,
                   "worked": sum(1 for row in rows if row["total"]),
                   "admitted": int(counts.get("admitted") or 0),
                   "previous_total": int(acts_before.get("total") or 0),
                   "previous_worked": int(acts_before.get("people") or 0),
                   "series": act_series},
        "verdicts": _verdicts(verdict_rows),
        "costs": _costs(p, previous, today, keys, cost_series, cost_total, cost_before, areas),
        "feed": {**_ints(feed, FEED_FIELDS), "speed_p50_hours": feed.get("speed_p50_hours"),
                 "speed_p90_hours": feed.get("speed_p90_hours"),
                 "digest_exports": int(counts.get("digest_exports") or 0),
                 "sources_enabled": int(counts.get("sources_enabled") or 0),
                 "score_thresholds": thresholds,
                 "targets": {"sources": config.ANALYTICS_TARGET_SOURCES,
                             "articles_month": config.ANALYTICS_TARGET_ARTICLES_MONTH}},
        "sources": [{**row, **_ints(row, ("collected", "relevant", "strong"))} for row in sources],
        "themes": sorted(({"theme": row["theme"], **_ints(row, ("technology", "business"))} for row in themes),
                         key=lambda row: (row["theme"] == repository.NO_THEME,
                                          -(row["technology"] + row["business"]), row["theme"])),
        "interest": {"launch_date": _iso(interest.launch_date()),
                     "kinds": [{"kind": row["kind"], "label": interest.KINDS.get(row["kind"], row["kind"]),
                                "count": int(row["n"]), "people": int(row["people"])} for row in interest_kinds],
                     "places": {place: sum(values) for place, values in place_series.items()},
                     "series": place_series},
        "societies": [{**row, **_ints(row, ("people", "actions"))} for row in societies],
        "labels": {"origins": ORIGINS, "showcases": SHOWCASES, "actions": ACTIONS, "places": PLACES,
                   "verdict_groups": VERDICT_GROUPS},
    }


def _iso(value: date | None) -> str | None:
    return value.isoformat() if value else None


def _costs(p: Period, previous: Period, today: date, keys: list[str], series: dict[str, list],
           total: dict[str, Any], before: dict[str, Any], areas: list[dict[str, Any]]) -> dict[str, Any]:
    """Затраты в рублях по курсу ЦБ на последний день периода (у текущего на сегодня); серверы и бюджет ИИ долей
    месячных сумм из настроек за дни периода. Серверы считаются целыми днями у обоих отрезков сравнения: прибавка к
    обоим одна, а сумма по дням графика совпадает с итогом."""
    rate = fx.usd_rub(min(p.until, today), today=today)
    rate_before = fx.usd_rub(previous.until, today=today)
    usd_rub, usd_rub_before = float(rate["rate"]), float(rate_before["rate"])
    ai_usd, apify_usd = float(total.get("ai_usd") or 0), float(total.get("apify_usd") or 0)
    monthly = config.ANALYTICS_SERVERS_RUB_MONTH
    servers_rub = monthly * p.month_share()
    servers_before = monthly * previous.month_share()
    before_rub = (float(before.get("ai_usd") or 0) + float(before.get("apify_usd") or 0)) * usd_rub_before
    return {
        "rate": {"usd_rub": usd_rub, "date": rate["date"], "source": rate["source"]},
        "ai_usd": ai_usd, "ai_rub": ai_usd * usd_rub,
        "apify_usd": apify_usd, "apify_rub": apify_usd * usd_rub, "apify_runs": int(total.get("apify_runs") or 0),
        "servers_rub": servers_rub,
        "total_rub": (ai_usd + apify_usd) * usd_rub + servers_rub,
        "previous_total_rub": before_rub + servers_before,
        "budget_rub": config.ANALYTICS_TARGET_AI_RUB_MONTH * p.month_share(),
        "areas": [{"area": row["area"], "label": AREAS.get(row["area"], row["area"]), "calls": int(row["calls"]),
                   "cost_usd": float(row["cost_usd"]), "cost_rub": float(row["cost_usd"]) * usd_rub}
                  for row in areas],
        "series": {"ai_rub": [value * usd_rub for value in series["ai_usd"]],
                   "apify_rub": [value * usd_rub for value in series["apify_usd"]],
                   "servers_rub": _servers_series(p, keys, monthly)},
    }


def _servers_series(p: Period, keys: list[str], monthly: float) -> list[float]:
    """Серверы по интервалам ряда: доля месячной суммы за дни периода внутри интервала (у часа одна 24-я дня)."""
    if not monthly:
        return [0.0] * len(keys)
    if p.unit == "hour":
        return [monthly / calendar.monthrange(p.since.year, p.since.month)[1] / 24] * len(keys)
    starts = [date.fromisoformat(key[:10]) for key in keys]
    ends = [*starts[1:], p.until + timedelta(days=1)]
    result = []
    for start, end in zip(starts, ends):
        first, last = max(start, p.since), min(end - timedelta(days=1), p.until)
        days = (last - first).days + 1
        result.append(sum(monthly / calendar.monthrange(day.year, day.month)[1]
                          for day in (first + timedelta(days=index) for index in range(max(days, 0)))))
    return result
