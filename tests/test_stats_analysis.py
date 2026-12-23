"""Вкладки «Сигналы», «Карта мира», «Взаимодействия» экрана «Статистика» и список сигналов за элементом графика."""

from datetime import date, datetime, time, timedelta
import json

import pytest
from fastapi.testclient import TestClient

from oiltech_digest import api, api_access, config
from oiltech_digest.db import analytics, analytics_signals as stats, repository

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
    return datetime.combine(_today() - timedelta(days=days_ago), time(hour), tzinfo=MSK)


def _week() -> analytics.Period:
    return analytics.period(_today() - timedelta(days=6), _today())


def _user(email):
    return _exec("""INSERT INTO users (email, password_salt, password_hash, role, admitted_at)
                    VALUES (%s, 's', 'h', 'user', now()) RETURNING id""", (email,))[0]


def _card(key, *, category="technology", days_ago=1, theme="Бурение", countries=("Россия",), people=(),
          event="контракт", cls=None, maturity=None, score=0, band=None, decision="accept", origin="material"):
    participants = [{"name": name, "country": "Россия", "quote": f"{name} подписала договор"} for name in people]
    return _exec(
        """INSERT INTO signals (signal_key, origin, signal_category, title, title_ru, theme, otbor_decision, first_seen_at,
                                event_countries, participants_json, event_type, technology_class, technology_maturity,
                                score, score_band, summary, why_interesting)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s, %s, 'суть', 'почему важно')
           RETURNING id""",
        (key, origin, category, f"title {key}", f"карточка {key}", theme, decision, _at(days_ago), list(countries),
         json.dumps(participants), event, cls, maturity, score, band),
    )[0]


def _mark(user_id, signal_id, verdict, *, days_ago=0, comment="ок"):
    _exec("""INSERT INTO signal_feedback_events (user_id, signal_id, event_type, verdict, comment, applied, created_at)
             VALUES (%s, %s, 'comment_added', %s, %s, TRUE, %s)""", (user_id, signal_id, verdict, comment, _at(days_ago)))


@pytest.fixture()
def cards(isolated_db):
    """Три карточки витрин за неделю, одна ждёт «Отбора», одна старше недели; две отметки людей и одна на старой."""
    _exec("INSERT INTO tags (name, enabled) VALUES ('Бурение', TRUE), ('Добыча', TRUE)")
    a = _card("A", people=("Alpha", "Beta"), cls="робототехника", maturity="пилот/ОПИ", score=82, band="strong",
              days_ago=1)
    b = _card("B", category="business", theme="Добыча", countries=("Бразилия",), people=("Alpha", "Gamma"),
              event="исследование", score=50, band="watch", days_ago=2)
    c = _card("C", countries=(), people=("Beta", "Alpha"), event="внедрение", cls="робототехника", days_ago=3)
    pending = _card("D", origin="radar", decision=None, days_ago=1)
    old = _card("E", score=70, band="useful", days_ago=10)
    # Убранная из витрин: «Не брать» администратора уводит карточку, а отметка остаётся в согласии.
    removed = _card("F", score=85, band="strong", decision="reject", days_ago=20)
    _exec("INSERT INTO signal_marks (signal_id, status) VALUES (%s, 'digest')", (b,))
    user = _user("u1@example.ru")
    _mark(user, a, "strong_signal")
    _mark(user, a, "approved")  # вторая хорошая отметка той же карточки: в клетке сигнал считается один раз
    _mark(user, b, "reject")
    _mark(user, old, "overrated")
    _mark(user, removed, "reject")
    return {"a": a, "b": b, "c": c, "d": pending, "e": old, "f": removed, "user": user}


def test_analysis_counts_showcase_cards_and_the_whole_stream(cards):
    data = stats.analysis(_week(), stats.Filters())

    assert data["conveyor"] == {"arrived": 4, "selected": 3, "rated": 2, "digest": 1, "technology": 2, "business": 1,
                                "no_country": 1}
    assert data["themes"]["names"] == ["Бурение", "Добыча"] and data["themes"]["totals"] == [2, 1]
    assert sum(n for _t, _b, n in data["themes"]["cells"]) == 3
    assert data["tech"] == {"classes": ["робототехника"], "maturities": ["пилот/ОПИ", "не определено"],
                            "cells": [[0, 0, 1], [0, 1, 1]]}
    # Отметка на старой и на убранной из витрин карточке тоже в счёте согласия: период у отметки, а не у карточки.
    assert {(g, s): n for g, s, n in data["agreement"]["cells"]} == {("good", "strong"): 1, ("bad", "watch"): 1,
                                                                     ("fix", "useful"): 1, ("bad", "strong"): 1}
    assert data["countries"] == [{"country": "Бразилия", "count": 1, "technology": 0},
                                 {"country": "Россия", "count": 1, "technology": 1}]
    network = data["network"]
    assert network["companies"][0] == ["Alpha", 3, 2]
    names = [name for name, _n, _t in network["companies"]]
    links = {(names[a], names[b]): (n, deal) for a, b, n, deal in network["pairs"]}
    assert links == {("Alpha", "Beta"): (2, True), ("Alpha", "Gamma"): (1, False)}
    assert data["options"]["countries"] == ["Бразилия", "Россия"]
    assert data["options"]["themes"][-1] == repository.NO_THEME and "Бурение" in data["options"]["themes"]


def test_card_scored_before_otbor_keeps_the_step_of_its_own_scale(isolated_db, monkeypatch):
    """Балл без ступени поставлен по прежней шкале: в «Статистике» та же ступень, что на карточке, и сдвиг границ её не
    двигает."""
    monkeypatch.setattr(config, "SIGNAL_SCORE_BANDS", (70, 65, 50))
    _mark(_user("u1@example.ru"), _card("old", score=72, decision=None), "approved")

    assert stats.analysis(_week(), stats.Filters())["agreement"]["cells"] == [["good", "useful", 1]]


def test_filters_narrow_showcase_cards_but_not_the_stream(cards):
    tech = stats.analysis(_week(), stats.Filters(showcase="technology"))
    assert (tech["conveyor"]["arrived"], tech["conveyor"]["selected"], tech["conveyor"]["business"]) == (4, 2, 0)
    russia = stats.analysis(_week(), stats.Filters(country="Россия"))
    assert russia["conveyor"]["selected"] == 1
    assert russia["options"]["countries"] == ["Бразилия", "Россия"]  # выбор страны не сужает сам себя
    business = stats.analysis(_week(), stats.Filters(showcase="business"))
    assert business["agreement"]["cells"] == [["bad", "watch", 1]]  # витрина согласия по категории карточки
    mining = stats.analysis(_week(), stats.Filters(theme="Добыча"))
    assert mining["conveyor"]["selected"] == 1 and mining["network"]["pairs"] == [[0, 1, 1, False]]
    with pytest.raises(stats.BadRequest):
        stats.analysis(_week(), stats.Filters(theme="Нет такой темы"))
    with pytest.raises(stats.BadRequest):
        stats.filters("radar", None, None)
    with pytest.raises(stats.BadRequest):
        stats.filters(None, "Атлантида", None)


def test_sources_count_the_stream_by_source_and_origin(isolated_db):
    src = _exec("INSERT INTO sources (name, source_type, url, enabled, parse_strategy) "
                "VALUES ('Alpha Media', 'Media', 'https://a.example', TRUE, 'rss') RETURNING id")[0]
    for index, decision in enumerate(("accept", "reject")):
        article = _exec("INSERT INTO articles (source_id, title, url, collected_at, selector) "
                        "VALUES (%s, 't', %s, %s, 'otbor') RETURNING id", (src, f"https://a.example/{index}", _at(1)))[0]
        _exec("INSERT INTO article_cards (article_id, summary) VALUES (%s, 'суть')", (article,))
        _exec("""INSERT INTO signals (signal_key, origin, origin_article_id, signal_category, title, theme, maturity,
                                      otbor_decision, first_seen_at)
                 VALUES (%s, 'feed', %s, 'business', 't', 'Бурение', %s, %s, %s)""",
              (f"feed:{article}", article, "watch" if decision == "accept" else "reject", decision, _at(1)))
    _card("R", origin="radar", decision=None)
    _card("M", category="business")

    rows = {row["label"]: row for row in stats.analysis(_week(), stats.Filters())["sources"]}

    assert (rows["Alpha Media"]["brought"], rows["Alpha Media"]["accepted"], rows["Alpha Media"]["method"]) == (2, 1, "rss")
    assert (rows["Поиск радара"]["brought"], rows["Поиск радара"]["accepted"], rows["Поиск радара"]["method"]) == (1, 0, "radar")
    assert (rows["Материалы коллег"]["shown"], rows["Материалы коллег"]["source_id"]) == (1, None)


def _ids(element, **kwargs):
    return [item["id"] for item in stats.signals(_week(), stats.Filters(), element, **kwargs)["items"]]


def test_signals_behind_each_kind_of_element(cards):
    a, b, c = cards["a"], cards["b"], cards["c"]
    assert _ids(stats.Element(stage="selected")) == [a, b, c]
    assert len(_ids(stats.Element(stage="arrived"))) == 4
    assert _ids(stats.Element(stage="rated")) == [a, b] and _ids(stats.Element(stage="digest")) == [b]
    day_of_a = f"{(_today() - timedelta(days=1)).isoformat()}T00:00"
    assert _ids(stats.Element(theme="Бурение", bucket=day_of_a)) == [a]
    assert _ids(stats.Element(tech_class="робототехника", maturity="не определено")) == [c]
    assert _ids(stats.Element(verdict_group="good", step="strong")) == [a]
    assert _ids(stats.Element(verdict_group="fix", step="useful")) == [cards["e"]]
    assert _ids(stats.Element(verdict_group="bad", step="strong")) == [cards["f"]]
    assert _ids(stats.Element(country="Бразилия")) == [b]
    assert _ids(stats.Element(company="Alpha")) == [a, b, c]
    assert _ids(stats.Element(company="Alpha", partner="Beta")) == [a, c]
    assert _ids(stats.Element(stage="selected"), q=f"№{a}") == [a]
    assert _ids(stats.Element(stage="selected"), q="карточка B") == [b]
    assert _ids(stats.Element(stage="selected"), q="%") == []  # знак шаблона ищется как текст
    assert _ids(stats.Element(stage="selected"), q="²") == []  # «цифра» Юникода не номер, а слово
    assert _ids(stats.Element(stage="selected"), q="9" * 40) == []  # длинное число не номер
    assert _ids(stats.Element(stage="selected"), sort="score") == [a, b, c]
    page = stats.signals(_week(), stats.Filters(), stats.Element(stage="selected"), offset=2)
    assert (page["total"], [item["id"] for item in page["items"]]) == (3, [c])
    source = _exec("INSERT INTO sources (name, source_type, url, enabled) VALUES ('S', 'Media', 'https://s.example', TRUE) "
                   "RETURNING id")[0]
    assert _ids(stats.Element(source=source)) == []
    assert len(_ids(stats.Element(origin="radar"))) == 1


def test_signal_card_fields_keep_people_out_and_links_safe(cards):
    a = cards["a"]
    _exec("""INSERT INTO signal_evidence (signal_id, source_url, title, publisher, published_at)
             VALUES (%s, 'javascript:alert(1)', 'плохая ссылка', 'X', %s), (%s, 'https://e.example/1', 'новость', 'Y', %s)""",
          (a, _at(1), a, _at(2)))
    _exec("""INSERT INTO signal_feedback_events (user_id, signal_id, event_type, corrected_title, applied, created_at)
             VALUES (%s, %s, 'comment_added', 'Исправленный заголовок', TRUE, %s)""", (cards["user"], a, _at(0)))

    item = stats.signals(_week(), stats.Filters(), stats.Element(company="Beta"))["items"][0]

    assert item["id"] == a and item["title"] == "Исправленный заголовок"
    assert (item["showcase"], item["status"], item["step"], item["theme"]) == ("technology", "shown", "strong", "Бурение")
    assert item["participants"][0] == {"name": "Alpha", "country": "Россия", "quote": "Alpha подписала договор"}
    assert {pub["url"] for pub in item["publications"]} == {None, "https://e.example/1"}
    assert item["marks"] and all(set(mark) == {"group", "label", "comment", "date"} for mark in item["marks"])


@pytest.mark.parametrize("element", [
    stats.Element(),
    stats.Element(stage="selected", company="Alpha"),
    stats.Element(stage="unknown"),
    stats.Element(theme="Бурение", bucket="2001-01-01T00:00"),
    stats.Element(tech_class="робототехника", maturity="зрелая"),
    stats.Element(verdict_group="bad", step="excellent"),
    stats.Element(origin="feed"),
    stats.Element(country="Атлантида"),
])
def test_wrong_elements_are_refused(cards, element):
    with pytest.raises(stats.BadRequest):
        stats.signals(_week(), stats.Filters(), element)


def _as(role):
    api.app.dependency_overrides[api_access.require_user] = lambda: {"id": 1, "email": "a@e.ru", "role": role}


def test_analysis_is_admin_only_and_wrong_values_are_422(monkeypatch):
    seen = []
    monkeypatch.setattr(stats, "analysis", lambda period, filters: seen.append(filters) or {"ok": True})
    monkeypatch.setattr(stats, "signals", lambda period, filters, element, **kw: seen.append(element) or {"items": []})
    week = {"since": "2026-12-06", "until": "2026-12-12"}
    client = TestClient(api.app)
    try:
        assert client.get("/api/stats/analysis", params=week).status_code == 401
        _as("user")
        assert client.get("/api/stats/analysis", params=week).status_code == 403
        assert client.get("/api/stats/analysis/signals", params={**week, "stage": "selected"}).status_code == 403
        _as("admin")
        assert client.get("/api/stats/analysis", params={**week, "showcase": "technology"}).status_code == 200
        assert client.get("/api/stats/analysis/signals", params={**week, "company": "Alpha"}).status_code == 200
        assert client.get("/api/stats/analysis", params={**week, "showcase": "radar"}).status_code == 422
        assert client.get("/api/stats/analysis", params={**week, "country": "USA"}).status_code == 422
        assert client.get("/api/stats/analysis/signals", params={**week, "stage": "selected", "sort": "worst"}).status_code == 422
        assert client.get("/api/stats/analysis/signals", params={**week, "stage": "selected", "offset": -1}).status_code == 422
    finally:
        api.app.dependency_overrides.clear()
    assert [type(value).__name__ for value in seen] == ["Filters", "Element"]
