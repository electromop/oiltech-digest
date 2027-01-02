"""Общее для тестов сбора с Mac: источники, выдуманные страницы и программа, которая ходит к ядру по ключу."""

from __future__ import annotations

import base64
import json

from fastapi.testclient import TestClient
import pytest

from oiltech_digest import api, config, mac_collector
from oiltech_digest.db import connection
from oiltech_digest.ingestion import page_process



@pytest.fixture()
def parse_here(monkeypatch):
    """Разбор страниц без отдельного процесса: тесты прохода проверяют не его (test_page_process.py), а запуск стоит полсекунды."""
    def ask(task, body):
        sent = json.loads(json.dumps({**task, "body": base64.b64encode(body).decode()}, default=page_process._iso))
        return json.loads(json.dumps(page_process._work(sent), default=page_process._iso))
    monkeypatch.setattr(page_process, "_ask", ask)


@pytest.fixture()
def owner(admin, parse_here, monkeypatch):
    """Администратор, которому открыт «Сбор с Mac»: его номер в настройке."""
    monkeypatch.setattr(config, "MAC_COLLECTOR_USER_IDS", frozenset({admin.user_id}))
    return admin


SITE = "https://journal.example"
TEXT = ("The operator drilled the well in twelve days and reported a stable flow of the reservoir fluid. "
        "The new completion design cut the time of the operation by a third compared with offset wells. ") * 4


def sql(query, params=()):
    with connection.get_connection() as conn:
        cur = conn.execute(query, params)
        rows = cur.fetchall() if cur.description else None
        conn.commit()
        return rows


def add_source(name="Журнал", *, path="/latest", site=SITE, **fields):
    row = {"name": name, "source_type": "Journal", "url": site, "listing_url": site + path, "parse_strategy": "request",
           "network_region": "mac", "enabled": True, "listing_selector": ".card", "article_link_selector": "a",
           "article_date_selector": ".day", "category": "Международные", "collect_since": None, **fields}
    keys = ", ".join(row)
    return int(sql(f"INSERT INTO sources ({keys}) VALUES ({', '.join(['%s'] * len(row))}) RETURNING id",
                   tuple(row.values()))[0][0])


def feed(*articles, site=SITE):
    """Страница ленты: карточки (адрес, заголовок, дата)."""
    cards = "".join(f'<div class="card"><a href="{site}{path}">{title}</a><span class="day">{day}</span></div>'
                    for path, title, day in articles)
    return f"<html><body><h1>Latest</h1>{cards}</body></html>"


def story(title, text=TEXT):
    return (f'<html><head><meta property="og:title" content="{title}"></head><body><article><h1>{title}</h1>'
            f"<p>{title}. {text}</p></article></body></html>")


FIRST = ("/first-well", "Operator Completes the First Autonomous Well in the Basin", "December 28, 2026")
SECOND = ("/second-well", "Service Company Tests a New Downhole Tool in Deep Wells", "December 29, 2026")


class Program:
    """Программа на Mac глазами ядра: ключ в заголовке, страницы в base64."""

    def __init__(self, key: str) -> None:
        self.client = TestClient(api.app)
        self.client.headers.update({"Authorization": f"Bearer {key}", "X-App-Version": "1.0"})

    def post(self, path, **payload):
        return self.client.post(f"/api/mac-collector/{path}", json=payload)

    def plan(self, manual=False):
        response = self.post("plan", manual=manual)
        assert response.status_code == 200, response.text
        return response.json()

    def listing(self, pass_id, source_id, html=None, status=200):
        return self.post("listing", pass_id=pass_id, source_id=source_id, **_page(html, status))

    def article(self, pass_id, source_id, url, html=None, status=200):
        return self.post("article", pass_id=pass_id, source_id=source_id, url=url, **_page(html, status))

    def finish(self, pass_id):
        return self.post("finish", pass_id=pass_id)


def _page(html, status):
    body = html.encode() if isinstance(html, str) else html
    return {"status": status, "final_url": None, "body_b64": base64.b64encode(body).decode() if body else None}


def program():
    return Program(mac_collector.issue_key(None))


def age_feeds(hours):
    sql("UPDATE mac_collector_feeds SET checked_at = checked_at - make_interval(hours => %s)", (hours,))
    sql("UPDATE mac_collector_passes SET started_at = started_at - make_interval(hours => %s), "
        "touched_at = touched_at - make_interval(hours => %s)", (hours, hours))
