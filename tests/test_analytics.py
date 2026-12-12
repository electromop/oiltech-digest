"""«Статистика» за период (дни по Москве): что считается, как сравнивается и что уходит в выгрузку."""

from datetime import date, datetime, time, timedelta
from io import BytesIO
from pathlib import Path
import re

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from oiltech_digest import api
from oiltech_digest.db import analytics, repository
from tests.period_stats_support import no_cbr_rate

MSK = analytics.MSK


def _exec(sql, params=()):
    with repository.get_connection() as conn:
        cur = conn.execute(sql, params)
        row = cur.fetchone() if "RETURNING" in sql else None
        conn.commit()
        return row


def _today() -> date:
    return datetime.now(MSK).date()


def _at(days_ago: int, hour: int = 12) -> datetime:
    """Момент по Москве: столько-то дней назад, в полдень: внутри своих суток при любом часе запуска."""
    return datetime.combine(_today() - timedelta(days=days_ago), time(hour), tzinfo=MSK)


def _week() -> analytics.Period:
    return analytics.period(_today() - timedelta(days=6), _today())


def _source(name="A"):
    return _exec("INSERT INTO sources (name, source_type, url, enabled) VALUES (%s, 'Media', %s, TRUE) RETURNING id",
                 (name, f"https://{name.lower()}.example"))[0]


def _article(source_id, url, collected, *, language="ru", relevant=True, score=None, published_hours_before=None,
             full_text="ok"):
    published = collected - timedelta(hours=published_hours_before) if published_hours_before else None
    article_id = _exec(
        """INSERT INTO articles (source_id, title, url, collected_at, published_at, language, full_text_status)
           VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id""",
        (source_id, url, url, collected, published, language, full_text),
    )[0]
    _exec("INSERT INTO article_cards (article_id, summary, relevant) VALUES (%s, %s, %s)",
          (article_id, "суть" if relevant else "", relevant))
    if score is not None:
        # Балл готов через 2 часа после сбора: от публикации это published_hours_before + 2.
        _exec("INSERT INTO article_scores (article_id, total_score, created_at) VALUES (%s, %s, %s)",
              (article_id, score, collected + timedelta(hours=2)))
    return article_id


def _feed_signal(article_id, *, theme="Бурение", score=0, band=None, category="business", first_seen=None):
    """Сигнал ленты статьи, принятой «Отбором»: тема «Карточки» и балл её второго вызова."""
    _exec("""INSERT INTO signals (signal_key, origin, origin_article_id, signal_category, title, theme, maturity,
                                  otbor_decision, score, score_band, first_seen_at)
             VALUES ('feed:' || %(id)s, 'feed', %(id)s, %(category)s, 't', %(theme)s, 'watch', 'accept', %(score)s,
                     %(band)s, %(first_seen)s)""",
          {"id": article_id, "theme": theme, "score": score, "band": band, "category": category,
           "first_seen": first_seen or datetime.now(MSK)})
    _exec("UPDATE articles SET selector = 'otbor' WHERE id = %s", (article_id,))
    _exec("UPDATE article_cards SET relevant = NULL WHERE article_id = %s", (article_id,))


def _signal(key, origin, *, first_seen, category=None, decision=None, theme="Бурение"):
    return _exec("""INSERT INTO signals (signal_key, origin, signal_category, title, theme, otbor_decision, first_seen_at)
                    VALUES (%s, %s, %s, 't', %s, %s, %s) RETURNING id""",
                 (key, origin, category, theme, decision, first_seen))[0]


def _user(email, *, admitted=True, society_id=None, name=None):
    return _exec("""INSERT INTO users (email, password_salt, password_hash, role, admitted_at, society_id, display_name)
                    VALUES (%s, 's', 'h', 'user', CASE WHEN %s THEN now() END, %s, %s) RETURNING id""",
                 (email, admitted, society_id, name))[0]


def _feedback(user_id, at, *, verdict=None, event="comment_added", applied=True, title=None):
    _exec("""INSERT INTO signal_feedback_events (user_id, event_type, verdict, applied, corrected_title, created_at)
             VALUES (%s, %s, %s, %s, %s, %s)""", (user_id, event, verdict, applied, title, at))


def test_feed_pipeline_sources_and_speed_count_articles_collected_in_the_period(isolated_db, monkeypatch):
    # Ступени балла сигнала как на проде: «сильный сигнал» от 61, «топ» от 74.
    monkeypatch.setattr(analytics.config, "SIGNAL_SCORE_BANDS", (74, 61, 40))
    no_cbr_rate(monkeypatch)
    src_a, src_b = _source("A"), _source("B")
    strong = _article(src_a, "https://a.example/1", _at(1), language="en", score=75, published_hours_before=4)
    _article(src_a, "https://a.example/2", _at(2), score=55)
    _article(src_b, "https://b.example/3", _at(3), relevant=False, full_text="too_short")
    _exec("INSERT INTO article_reprints (article_id, primary_id) VALUES (%s, %s)",
          (_article(src_b, "https://b.example/4", _at(1)), strong))
    _article(src_b, "https://b.example/old", _at(9), score=65)  # прошлая неделя: в период не входит

    data = analytics.period_stats(_week())

    feed = data["feed"]
    assert data["period"]["unit"] == "day" and len(data["buckets"]) == 7
    assert (feed["collected"], feed["relevant"], feed["rejected"]) == (4, 3, 1)
    assert (feed["en"], feed["full_text"], feed["strong"], feed["top"], feed["reprints"]) == (1, 3, 1, 1, 1)
    assert (feed["sources_active"], feed["sources_relevant"], feed["sources_strong"]) == (2, 2, 1)
    assert round(feed["speed_p50_hours"]) == 6  # публикация → балл: 4 ч до сбора и 2 ч обработки
    assert feed["score_thresholds"] == {"strong": 61, "top": 74}
    assert [row["source"] for row in data["sources"]] == ["A", "B"]
    assert (data["sources"][0]["collected"], data["sources"][0]["strong"]) == (2, 1)


def test_signals_arrived_shown_and_in_digest_with_the_previous_period(isolated_db, monkeypatch):
    no_cbr_rate(monkeypatch)
    _exec("INSERT INTO tags (name, enabled) VALUES ('Бурение', TRUE)")
    src = _source("A")
    shown = _article(src, "https://a.example/shown", _at(1))
    _feed_signal(shown, first_seen=_at(1))
    _exec("INSERT INTO article_marks (article_id, status) VALUES (%s, 'digest')", (shown,))
    hidden = _article(src, "https://a.example/hidden", _at(1))
    _feed_signal(hidden, first_seen=_at(2), theme="Свободная тема")
    _exec("UPDATE signals SET otbor_decision = 'reject', maturity = 'reject' WHERE origin_article_id = %s", (hidden,))
    _signal("material:1", "material", first_seen=_at(0), category="technology", decision="accept")
    _signal("radar:1", "radar", first_seen=_at(3))  # ждёт «Отбора»: пришла, но не видна
    _signal("trial:1", "radar", first_seen=_at(1))
    _exec("UPDATE signals SET selector = 'otbor_trial' WHERE signal_key = 'trial:1'")  # пробный прогон не в счёт
    _signal("material:old", "material", first_seen=_at(10), category="technology", decision="accept")

    data = analytics.period_stats(_week())

    total = data["signals"]["total"]
    assert (total["arrived"], total["feed"], total["radar"], total["material"]) == (4, 2, 1, 1)
    assert (total["technology"], total["business"]) == (1, 1)
    assert (total["digest_technology"], total["digest_business"]) == (0, 1)
    assert data["signals"]["previous"]["arrived"] == 1 and data["signals"]["previous"]["technology"] == 1
    # Ряд по дням: последний день: материал коллеги, позавчера-вчера: лента.
    assert data["signals"]["series"]["material"][-1] == 1 and data["signals"]["series"]["feed"][-2] == 1
    themes = {row["theme"]: (row["technology"], row["business"]) for row in data["themes"]}
    assert themes == {"Бурение": (1, 1)}


def test_people_verdicts_and_societies_count_only_actions_of_people(isolated_db, monkeypatch):
    no_cbr_rate(monkeypatch)
    north = _exec("INSERT INTO societies (name) VALUES ('Общество Север') RETURNING id")[0]
    ann = _user("ann@example.test", society_id=north, name="Анна")
    bob = _user("bob@example.test")
    _user("idle@example.test")
    _user("gone@example.test", admitted=False)  # без допуска и без действий: в таблице его нет
    _feedback(ann, _at(1), verdict="strong_signal")
    _feedback(ann, _at(1), verdict="reject")
    _feedback(ann, _at(2), event="added_to_digest")
    _feedback(ann, _at(2), title="Правка заголовка")  # применённая правка без оценки: не отметка
    _feedback(ann, _at(2), event="text_fit")  # итог подгонки пишет агент: не действие человека
    _feedback(bob, _at(0), title="Предложенный заголовок", applied=False)  # отметка участника: правка без оценки
    proposal = _exec("INSERT INTO feedback_actions (kind, status) VALUES ('rule_proposal', 'approved') RETURNING id")[0]
    for _ in range(2):  # две строки решения одного предложения: одно решение
        _exec("INSERT INTO feedback_actions (kind, status, parent_id, user_id, created_at) VALUES"
              " ('decision', 'approved', %s, %s, %s)", (proposal, bob, _at(1)))
    _exec("""INSERT INTO colleague_materials (kind, title, description, verdict, tg_chat_id, tg_message_id, tg_user_id,
                                              tg_author, user_id, created_at)
             VALUES ('event', 'Т', 'Описание события', 'approved', 1, 1, 1, 'Анна', %s, %s)""", (ann, _at(3)))
    _feedback(bob, _at(9), verdict="approved")  # прошлая неделя

    data = analytics.period_stats(_week())

    people = data["people"]
    rows = {row["person"]: row for row in people["rows"]}
    assert set(rows) == {"Анна (ann@example.test)", "bob@example.test", "idle@example.test"}
    ann_row = rows["Анна (ann@example.test)"]
    assert (ann_row["feedback"], ann_row["digest"], ann_row["materials"], ann_row["total"]) == (2, 1, 1, 4)
    assert ann_row["society"] == "Общество Север"
    assert (rows["bob@example.test"]["feedback"], rows["bob@example.test"]["decisions"]) == (1, 1)
    assert rows["idle@example.test"]["total"] == 0
    assert (people["worked"], people["admitted"], people["totals"]["total"]) == (2, 3, 6)
    assert (people["previous_total"], people["previous_worked"]) == (1, 1)
    # Люди по дням: Анна три дня, Боб вчера (с Анной) и сегодня: 1 + 1 + 2 + 1.
    assert people["series"]["people"][-4:] == [1, 1, 2, 1]
    verdicts = {row["verdict"]: (row["group"], row["count"]) for row in data["verdicts"]}
    assert verdicts["strong_signal"] == ("good", 1) and verdicts["reject"] == ("bad", 1)
    assert verdicts["none"] == ("none", 1) and verdicts["overrated"] == ("fix", 0)
    assert [row["verdict"] for row in data["verdicts"]][:2] == ["strong_signal", "approved"]
    assert data["societies"] == [{"society": "Общество Север", "people": 1, "actions": 4},
                                 {"society": "Без общества", "people": 1, "actions": 2}]


def test_costs_split_ai_apify_and_servers_in_rubles(isolated_db, monkeypatch):
    no_cbr_rate(monkeypatch, rate=80.0)
    monkeypatch.setattr(analytics.config, "ANALYTICS_SERVERS_RUB_MONTH", 3000.0)
    monkeypatch.setattr(analytics.config, "ANALYTICS_TARGET_AI_RUB_MONTH", 9000.0)
    rows = [("otbor", "openai", 1.5, 1), ("radar_research", "openai", 0.5, 1), ("summary", "openai", 0.25, 2),
            ("linkedin_apify", "apify", 0.1, 1), ("otbor", "openai", 7.0, 10)]  # последняя: прошлая неделя
    for stage, provider, cost, days_ago in rows:
        _exec("INSERT INTO ai_processing_runs (stage, provider, model, cost_usd, created_at) VALUES (%s, %s, 'm', %s, %s)",
              (stage, provider, cost, _at(days_ago)))

    week = _week()
    costs = analytics.period_stats(week)["costs"]

    assert (costs["ai_usd"], costs["apify_usd"], costs["apify_runs"]) == (2.25, 0.1, 1)
    assert costs["ai_rub"] == 2.25 * 80 and abs(costs["apify_rub"] - 8.0) < 1e-9
    assert abs(costs["servers_rub"] - 3000 * week.month_share()) < 1e-9
    assert abs(costs["total_rub"] - (2.35 * 80 + costs["servers_rub"])) < 1e-6
    assert abs(costs["previous_total_rub"] - (7.0 * 80 + 3000 * week.previous().month_share())) < 1e-6
    assert abs(costs["budget_rub"] - 9000 * week.month_share()) < 1e-9
    areas = {row["area"]: (row["label"], row["calls"], row["cost_usd"]) for row in costs["areas"]}
    assert areas == {"otbor": ("«Отбор»", 1, 1.5), "radar": ("Технологический радар", 1, 0.5),
                     "feed": ("Лента: суть, перевод, перепечатки", 1, 0.25)}
    assert costs["series"]["ai_rub"][-2] == 2.0 * 80 and costs["series"]["apify_rub"][-2] == 0.1 * 80


def test_one_day_goes_by_hours_and_interest_counts_places(isolated_db, monkeypatch):
    no_cbr_rate(monkeypatch)
    ann = _user("ann@example.test")
    today = _today()
    for kind, place, hour in [("open_card", "site", 9), ("open_card", "cabinet", 9), ("open_cabinet", "cabinet", 15)]:
        _exec("INSERT INTO interest_events (user_id, kind, place, created_at) VALUES (%s, %s, %s, %s)",
              (ann, kind, place, datetime.combine(today, time(hour), tzinfo=MSK)))

    data = analytics.period_stats(analytics.period(today, today))

    assert data["period"]["unit"] == "hour" and len(data["buckets"]) == 24
    interest = data["interest"]
    assert interest["places"] == {"site": 1, "cabinet": 2, "bot": 0}
    assert interest["series"]["cabinet"][9] == 1 and interest["series"]["cabinet"][15] == 1
    assert interest["kinds"][0] == {"kind": "open_card", "label": "Открыл карточку", "count": 2, "people": 1}


def test_period_bounds_and_buckets_of_long_periods():
    today = date(2026, 12, 12)
    assert analytics.period(date(2026, 12, 6), date(2027, 1, 5), today=today).until == today  # будущее обрезается
    year = analytics.period(date(2026, 1, 1), today, today=today)
    assert year.unit == "week" and year.buckets()[0] == "2025-12-29T00:00"  # неделя с понедельника
    two_years = analytics.period(date(2025, 1, 1), today, today=today)
    assert two_years.unit == "month" and two_years.buckets()[:2] == ["2025-01-01T00:00", "2025-02-01T00:00"]
    assert analytics.period(date(2026, 12, 6), today, today=today).previous() == analytics.Period(
        date(2026, 11, 29), date(2026, 12, 5))
    for since, until in [(today, date(2026, 12, 1)), (date(2027, 1, 1), date(2027, 1, 2)),
                         (date(2024, 1, 1), today), (date(2019, 1, 1), date(2019, 1, 2))]:
        try:
            analytics.period(since, until, today=today)
        except analytics.BadPeriod:
            continue
        raise AssertionError(f"период {since}..{until} должен отказать")


def _as(role):
    api.app.dependency_overrides[api.require_user] = lambda: {"id": 1, "email": "a@e.ru", "role": role}


def test_statistics_is_admin_only_and_bad_period_is_422(monkeypatch):
    """«Статистика» только администратору (в ней работа каждого и деньги): гейт на API, а не только во фронте."""
    seen = []
    monkeypatch.setattr(api.analytics, "period_stats", lambda period: seen.append(period) or {"period": {}})
    query = {"since": "2026-12-06", "until": "2026-12-12"}
    try:
        _as("user")
        client = TestClient(api.app)
        assert client.get("/api/stats/period", params=query).status_code == 403
        assert client.get("/api/stats/period/export", params=query).status_code == 403
        _as("admin")
        assert client.get("/api/stats/period", params=query).status_code == 200
        assert client.get("/api/stats/period", params={"since": "2026-12-12", "until": "2026-12-01"}).status_code == 422
        assert client.get("/api/stats/period", params={"since": "вчера", "until": "2026-12-01"}).status_code == 422
    finally:
        api.app.dependency_overrides.clear()
    assert len(seen) == 1  # до данных дошёл только администратор с верным периодом


def test_export_is_a_workbook_and_names_from_people_stay_text(isolated_db, monkeypatch):
    no_cbr_rate(monkeypatch)
    src = _source("A")
    _exec("UPDATE sources SET name = '=HYPERLINK(\"https://evil.example\",\"x\")' WHERE id = %s", (src,))
    _article(src, "https://a.example/1", _at(1))
    ann = _user("ann@example.test", name="=1+1")
    _feedback(ann, _at(1), verdict="approved")
    week = _week()
    try:
        _as("admin")
        response = TestClient(api.app).get("/api/stats/period/export",
                                           params={"since": week.since.isoformat(), "until": week.until.isoformat()})
    finally:
        api.app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert f"statistika_{week.since}_{week.until}.xlsx" in response.headers["content-disposition"]
    book = load_workbook(BytesIO(response.content))
    assert book.sheetnames == ["Сводка", "Участники", "Оценки", "Затраты", "Динамика", "Лента", "Источники", "Темы",
                               "Интерес", "Общества"]
    sources = book["Источники"]
    assert sources["A2"].value.startswith("=HYPERLINK") and sources["A2"].data_type == "s"
    people = {row[0].value: row for row in book["Участники"].iter_rows(min_row=2)}
    assert people["=1+1 (ann@example.test)"][0].data_type == "s" and people["=1+1 (ann@example.test)"][2].value == 1
    assert len(list(book["Динамика"].iter_rows(min_row=2))) == 7


def test_excluded_accounts_are_not_participants(isolated_db, monkeypatch):
    no_cbr_rate(monkeypatch)
    ann = _user("ann@example.test")
    executor = _user("executor@example.test")
    _feedback(ann, _at(1), verdict="approved")
    _feedback(executor, _at(1), verdict="approved")
    monkeypatch.setattr(analytics.config, "ANALYTICS_EXCLUDED_USER_IDS", (executor,))

    people = analytics.period_stats(_week())["people"]

    assert [row["person"] for row in people["rows"]] == ["ann@example.test"]
    assert (people["worked"], people["admitted"], people["totals"]["total"]) == (1, 1, 1)


def test_ongoing_day_is_compared_with_the_same_hours_of_the_day_before(isolated_db, monkeypatch):
    """Сегодня до полудня против вчера до полудня, а не против целых вчерашних суток."""
    no_cbr_rate(monkeypatch)

    class Noon(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 12, 12, 0, tzinfo=MSK)

    monkeypatch.setattr(analytics, "datetime", Noon)
    ann = _user("ann@example.test")
    _feedback(ann, datetime(2026, 12, 12, 9, 0, tzinfo=MSK), verdict="approved")
    _feedback(ann, datetime(2026, 12, 11, 10, 0, tzinfo=MSK), verdict="approved")
    _feedback(ann, datetime(2026, 12, 11, 15, 0, tzinfo=MSK), verdict="approved")  # после того же часа: не в счёт

    data = analytics.period_stats(analytics.period(date(2026, 12, 12), date(2026, 12, 12), today=date(2026, 12, 12)))

    assert (data["people"]["totals"]["total"], data["people"]["previous_total"]) == (1, 1)


def test_servers_by_day_add_up_to_the_period_total(isolated_db, monkeypatch):
    no_cbr_rate(monkeypatch)
    monkeypatch.setattr(analytics.config, "ANALYTICS_SERVERS_RUB_MONTH", 3100.0)
    month = analytics.period(date(2026, 11, 20), date(2026, 12, 5), today=date(2026, 12, 12))

    costs = analytics.period_stats(month)["costs"]

    assert abs(sum(costs["series"]["servers_rub"]) - costs["servers_rub"]) < 1e-6
    assert abs(costs["series"]["servers_rub"][0] - 3100 / 30) < 1e-9  # день ноября: 1/30 месячной суммы


def test_period_bounds_of_the_screen_match_the_server():
    """Границы периода на экране (PeriodPicker.tsx) те же, что у сервера: иначе экран пустит период, которому сервер
    откажет."""
    source = (Path(__file__).resolve().parents[1] / "frontend/src/features/statistics/PeriodPicker.tsx").read_text()
    assert re.search(r'const EARLIEST = "([0-9-]+)"', source).group(1) == analytics.EARLIEST.isoformat()
    assert int(re.search(r"const MAX_DAYS = (\d+)", source).group(1)) == analytics.MAX_DAYS
