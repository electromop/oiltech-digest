"""Доступ к сбору с Mac: ключ программы открывает только её запросы, блок на экране «Источники» только названной учётке."""

from __future__ import annotations

import hashlib
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from oiltech_digest import api, config, mac_collector, request_guard
from oiltech_digest.db import connection
from tests.industry_events_support import admin, clock, member, signed_in  # noqa: F401: фикстуры
from tests.mac_collector_support import FIRST, Program, add_source, feed, owner, parse_here, sql  # noqa: F401: фикстуры

ROOT = Path(__file__).resolve().parents[1]
PROGRAM = [("POST", "plan", {}), ("POST", "listing", {"pass_id": 1, "source_id": 1, "status": 200}),
           ("POST", "article", {"pass_id": 1, "source_id": 1, "status": 200, "url": "https://x.example/a"}),
           ("POST", "finish", {"pass_id": 1}), ("GET", "status", None)]
SCREEN = [("GET", "overview", None), ("POST", "key", {}), ("DELETE", "key", None), ("PUT", "paused", {"paused": True})]


def _ask(client, method, path, payload, **headers):
    return client.request(method, f"/api/mac-collector/{path}", json=payload, headers=headers).status_code


def test_program_requests_need_a_live_key(owner):
    wrong = {"Authorization": "Bearer mac_" + "x" * 43}
    for method, path, payload in PROGRAM:
        assert _ask(TestClient(api.app), method, path, payload) == 401
        assert _ask(TestClient(api.app), method, path, payload, **wrong) == 401
        # Вход владельца программы ключ не заменяет.
        assert _ask(owner, method, path, payload) == 401


def test_screen_is_only_for_the_named_account(owner, member):
    """Программа стоит на одном компьютере: остальным администраторам ни ключ, ни выключатель не нужны."""
    other = signed_in("second-chief@example.test", "admin")
    for method, path, payload in SCREEN:
        assert _ask(TestClient(api.app), method, path, payload) == 401
        assert _ask(member, method, path, payload) == 403
        assert _ask(other, method, path, payload) == 403
    shown = [client.get("/api/auth/me").json()["user"]["mac_collector"] for client in (owner, other, member)]
    assert shown == [True, False, False] and owner.get("/api/mac-collector/overview").status_code == 200


def test_empty_setting_closes_the_screen_to_everyone(owner, monkeypatch):
    monkeypatch.setattr(config, "MAC_COLLECTOR_USER_IDS", frozenset())
    assert [_ask(owner, method, path, payload) for method, path, payload in SCREEN] == [403] * len(SCREEN)


def test_every_route_of_the_screen_is_listed_here():
    """Новая точка без проверки доступа не проскочит: она либо у программы, либо в списке экрана."""
    known = {(method, f"/api/mac-collector/{path}") for method, path, _ in PROGRAM + SCREEN}
    found = {(method, route.path) for route in api.app.routes if route.path.startswith("/api/mac-collector")
             for method in route.methods - {"HEAD", "OPTIONS"}}
    assert found == known


def test_another_admin_cannot_take_the_account_by_changing_its_password(owner):
    other = signed_in("second-chief@example.test", "admin")
    assert other.patch(f"/api/users/{owner.user_id}", json={"password": "correct-horse-battery-9"}).status_code == 403


@pytest.mark.parametrize("region, patch", [
    ("auto", {"network_region": "mac"}), ("auto", {"network_region": "mac", "listing_url": "https://elsewhere.example/"}),
    ("mac", {"listing_url": "https://elsewhere.example/"}), ("mac", {"url": "https://elsewhere.example/"}),
    ("mac", {"article_link_selector": "a"}), ("mac", {"network_region": "auto"}), ("mac", {"parse_strategy": "rss"})])
def test_only_the_owner_decides_where_the_mac_goes(owner, region, patch):
    other = signed_in("second-chief@example.test", "admin")
    source_id = add_source(network_region=region)

    assert other.patch(f"/api/sources/{source_id}", json=patch).status_code == 403
    assert owner.patch(f"/api/sources/{source_id}", json=patch).status_code == 200


def test_other_admins_still_switch_the_source_and_edit_their_own(owner):
    other = signed_in("second-chief@example.test", "admin")
    mac_source, plain = add_source(), add_source("Сервер", network_region="auto", path="/server")

    assert other.patch(f"/api/sources/{mac_source}", json={"enabled": False}).status_code == 200
    assert other.patch(f"/api/sources/{plain}", json={"listing_url": "https://plain.example/"}).status_code == 200
    assert other.patch(f"/api/sources/{plain}", json={"network_region": "луна"}).status_code == 422


def test_key_opens_nothing_else(owner):
    key = owner.post("/api/mac-collector/key").json()["key"]
    stranger = TestClient(api.app)
    headers = {"Authorization": f"Bearer {key}"}
    for method, path, payload in SCREEN:
        assert _ask(stranger, method, path, payload, **headers) == 401
    assert stranger.get("/api/sources", headers=headers).status_code == 401
    assert stranger.post("/api/external-worker/claim", json={"worker_id": "x"}, headers=headers).status_code in (401, 503)


def test_key_is_shown_once_stored_as_a_hash_and_replaced_by_the_next(owner):
    first = owner.post("/api/mac-collector/key").json()["key"]
    second = owner.post("/api/mac-collector/key").json()["key"]

    assert sql("SELECT key_hash, revoked_at IS NULL FROM mac_collector_keys ORDER BY id") == [
        (hashlib.sha256(first.encode()).hexdigest(), False), (hashlib.sha256(second.encode()).hexdigest(), True)]
    assert Program(first).post("plan").status_code == 401 and Program(second).post("plan").status_code == 200
    assert first not in str(owner.get("/api/mac-collector/overview").json())


def test_revoked_key_stops_the_program_in_the_middle_of_a_pass(owner):
    program = Program(owner.post("/api/mac-collector/key").json()["key"])
    source_id = add_source()
    plan = program.plan()
    assert owner.delete("/api/mac-collector/key").status_code == 200

    assert program.listing(plan["pass_id"], source_id, feed(FIRST)).status_code == 401
    assert owner.delete("/api/mac-collector/key").status_code == 409


def test_new_key_neither_touches_the_pass_of_the_old_one_nor_waits_for_it(owner):
    add_source()
    plan = Program(owner.post("/api/mac-collector/key").json()["key"]).plan()
    fresh = Program(owner.post("/api/mac-collector/key").json()["key"])

    assert fresh.finish(plan["pass_id"]).status_code == 409
    assert fresh.plan(manual=True)["due"] is True


def test_page_is_not_read_without_a_key_and_is_limited_in_size(isolated_db):
    stranger = TestClient(api.app)
    assert stranger.post("/api/mac-collector/listing", content=b"x" * 10).status_code == 401
    program = Program(mac_collector.issue_key(None))
    source_id = add_source()
    plan = program.plan()
    big = b"x" * (mac_collector.MAX_PAGE_BYTES + 1)

    assert program.listing(plan["pass_id"], source_id, big).status_code in (413, 422)
    assert mac_collector.MAX_PAGE_BYTES * 4 // 3 + 4096 < request_guard.DEFAULT_BODY_BYTES


@pytest.mark.parametrize("body", ["не base64", "@@@@"])
def test_broken_page_is_refused(isolated_db, body):
    program = Program(mac_collector.issue_key(None))
    source_id = add_source()
    plan = program.plan()
    assert program.post("listing", pass_id=plan["pass_id"], source_id=source_id, status=200, body_b64=body).status_code == 422


def test_before_deploy_sql_is_the_schema_and_repeats(isolated_db):
    script = (ROOT / "scripts" / "sources" / "mac-collector-before-deploy.sql").read_text(encoding="utf-8")
    schema = (ROOT / "oiltech_digest" / "db" / "schema.sql").read_text(encoding="utf-8")
    block = script[script.index("-- Сбор с Mac (mac_collector.py)"):]
    assert block in schema
    with connection.get_connection() as conn:
        conn.execute(script)
        conn.commit()
