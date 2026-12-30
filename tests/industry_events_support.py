"""Общее для тестов раздела «Конференции»: люди, записи мероприятий, публикации с карточками в лентах и часы раздела."""

from __future__ import annotations

from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient

from oiltech_digest import admission, api, industry_events
from oiltech_digest.db import connection, repository

PASSWORD = "Kx7#pLm2qRt9"
TODAY = date(2026, 12, 30)


def sql(query, params=()):
    with connection.get_connection() as conn:
        cur = conn.execute(query, params)
        rows = cur.fetchall() if cur.description else None
        conn.commit()
        return rows


def signed_in(email, role="user"):
    user = repository.create_user(email, PASSWORD, role)
    admission.admit(int(user["id"]))
    client = TestClient(api.app)
    assert client.post("/api/auth/login", json={"email": email, "password": PASSWORD}).status_code == 200
    client.user_id = int(user["id"])
    return client


@pytest.fixture()
def clock(monkeypatch):
    """День раздела по Москве: 30.12.2026, тест может его сдвинуть."""
    now = {"day": TODAY}
    monkeypatch.setattr(industry_events, "today", lambda: now["day"])
    return now


@pytest.fixture()
def admin(isolated_db, clock):
    return signed_in("chief@example.test", "admin")


@pytest.fixture()
def member(isolated_db, clock):
    return signed_in("member@example.test")


def fields(**changes):
    """Поля записи, как их шлёт форма администратора."""
    return {"name": "Буровая неделя 2027", "short": "Буровая неделя", "series": "Буровая неделя",
            "starts_on": "2027-04-12", "ends_on": "2027-04-15", "month": None, "city": "Москва", "country": "Россия",
            "venue": "Павильон 2", "organizer": "Оргкомитет", "theme": "Бурение", "site": "https://expo.example/",
            "register": "https://expo.example/ticket", "note": None, "checked_on": "2026-12-29",
            "variants": ["Буровая неделя"], **changes}


def add(client, **changes):
    response = client.post("/api/industry-events", json=fields(**changes))
    assert response.status_code == 200, response.text
    return response.json()["event"]


def listed(client):
    response = client.get("/api/industry-events")
    assert response.status_code == 200, response.text
    return {event["name"]: event for event in response.json()["events"]}


PAST = {"name": "ADIPEC 2026", "short": "ADIPEC", "series": "ADIPEC", "starts_on": "2026-11-02", "ends_on": "2026-11-05",
        "city": "Абу-Даби", "country": "ОАЭ", "theme": "Вся отрасль", "register": None, "variants": ["ADIPEC"]}


def publish(title, *, body="", day=date(2026, 11, 3), source="Отраслевой вестник", score=80, band="strong",
            category="business", shown=True):
    """Статья ленты и её карточка: принята «Отбором» и видна в ленте или отклонена. Номер карточки."""
    at = datetime(day.year, day.month, day.day, 9, tzinfo=timezone.utc)
    known = sql("SELECT id FROM sources WHERE name = %s", (source,))
    [(source_id,)] = known or sql("INSERT INTO sources (name, source_type, url, enabled) VALUES (%s, 'Media', %s, TRUE)"
                                  " RETURNING id", (source, f"https://{abs(hash(source))}.example"))
    [(article_id,)] = sql(
        "INSERT INTO articles (source_id, title, url, collected_at, published_at, raw_text, language, selector)"
        " VALUES (%s, %s, %s, %s, %s, %s, 'ru', 'otbor') RETURNING id",
        (source_id, title, f"https://news.example/{abs(hash((title, body, day)))}", at, at, body))
    sql("INSERT INTO article_cards (article_id, summary) VALUES (%s, 'суть')", (article_id,))
    [(signal_id,)] = sql(
        """INSERT INTO signals (signal_key, origin, origin_article_id, signal_category, title, summary, theme, maturity,
                                otbor_decision, score, score_band, first_seen_at)
           VALUES (%s, 'feed', %s, %s, %s, %s, 'Бурение', 'watch', %s, %s, %s, %s) RETURNING id""",
        (f"feed:{article_id}", article_id, category, title, f"Суть: {title}", "accept" if shown else "reject", score, band, at))
    return int(signal_id)


def reprint(title, *, of, body="", day=date(2026, 11, 4)):
    """Перепечатка: статья ленты без своей карточки, её публикация стоит в карточке of."""
    at = datetime(day.year, day.month, day.day, 9, tzinfo=timezone.utc)
    [(source_id,)] = sql("SELECT id FROM sources LIMIT 1")
    url = f"https://news.example/reprint-{abs(hash((title, body, day)))}"
    [(article_id,)] = sql(
        "INSERT INTO articles (source_id, title, url, collected_at, published_at, raw_text, language, selector)"
        " VALUES (%s, %s, %s, %s, %s, %s, 'ru', 'otbor') RETURNING id", (source_id, title, url, at, at, body))
    sql("INSERT INTO signal_evidence (signal_id, article_id, source_url, title, published_at) VALUES (%s, %s, %s, %s, %s)",
        (of, article_id, url, title, at))
    return int(article_id)


def story(title, *, summary="", day=date(2026, 11, 6)):
    """Рассказ коллеги боту, без ссылки: своей публикации у карточки нет."""
    at = datetime(day.year, day.month, day.day, 9, tzinfo=timezone.utc)
    [(signal_id,)] = sql(
        """INSERT INTO signals (signal_key, origin, selector, signal_category, title, summary, theme, maturity, otbor_decision,
                                score, score_band, first_seen_at)
           VALUES (%s, 'material', 'otbor', 'business', %s, %s, 'Бурение', 'watch', 'accept', 70, 'strong', %s) RETURNING id""",
        (f"material:{abs(hash(title))}", title, summary, at))
    return int(signal_id)


def evidence(title, *, fact="", publisher="Rig Journal", day=date(2026, 11, 3)):
    """Находка поиска: публикация не из ленты, её карточка принята и видна в радаре. Номер карточки."""
    at = datetime(day.year, day.month, day.day, 9, tzinfo=timezone.utc)
    [(signal_id,)] = sql(
        """INSERT INTO signals (signal_key, origin, signal_category, title, summary, theme, maturity, otbor_decision, score,
                                score_band, first_seen_at)
           VALUES (%s, 'radar', 'technology', %s, 'суть', 'Бурение', 'watch', 'accept', 72, 'strong', %s) RETURNING id""",
        (f"radar:{abs(hash((title, fact)))}", title, at))
    sql("""INSERT INTO signal_evidence (signal_id, source_url, title, publisher, published_at, extracted_fact)
           VALUES (%s, %s, %s, %s, %s, %s)""",
        (signal_id, f"https://rig.example/{abs(hash((title, fact)))}", title, publisher, at, fact))
    return int(signal_id)
