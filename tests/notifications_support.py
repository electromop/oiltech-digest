"""Общее для тестов уведомлений: учётки с настоящими сессиями, часы базы, шаг планировщика командой и отметки «в дайджест»
в нужный день. Сами тесты: test_notifications_*.py (точки платформы и команда шага на тестовой базе).

Окно выпуска как на боевой: прошлый месяц закрывается в ночь на 11-е. Неразрывные пробелы ответа сравнение текстов не
замечает (plain)."""

from __future__ import annotations

from contextlib import redirect_stdout
from datetime import datetime
import io
from typing import Any

from fastapi.testclient import TestClient
import pytest

from oiltech_digest import api, cli, config, feed_window, notifications
from oiltech_digest.db import notifications_store, repository
from oiltech_digest.feed_window import MSK
from tests.digest_user_path_support import feed_signal, issue, set_card  # noqa: F401: фикстура
from tests.test_admission import _sql as sql


def plain(value: Any) -> Any:
    if isinstance(value, str):
        return value.replace("\u00a0", " ")
    if isinstance(value, list):
        return [plain(one) for one in value]
    return {key: plain(one) for key, one in value.items()} if isinstance(value, dict) else value


class Viewer:
    """Человек с настоящей сессией: роль сервер каждый раз берёт из базы."""

    def __init__(self, user_id: int) -> None:
        self.id = user_id
        self.client = TestClient(api.app)
        self.client.cookies.set(config.AUTH_COOKIE_NAME, repository.create_user_session(user_id))
        self.get, self.post, self.patch = self.client.get, self.client.post, self.client.patch

    def bell(self) -> dict[str, Any]:
        response = self.client.get("/api/notifications")
        assert response.status_code == 200, response.text
        return plain(response.json())

    def rows(self, kind: str | None = None) -> list[dict[str, Any]]:
        return [row for row in self.bell()["items"] if kind in (None, row["kind"])]

    def row(self, kind: str) -> dict[str, Any]:
        [found] = self.rows(kind)
        return found

    def act(self, action: str, ids: list[int]) -> dict[str, Any]:
        response = self.client.post(f"/api/notifications/{action}", json={"ids": ids})
        assert response.status_code == 200, response.text
        return plain(response.json())


class Bell:
    """Платформа с включённым колокольчиком: аналитик и коллега участники, третий администратор."""

    def __init__(self, platform: dict[str, Any], monkeypatch) -> None:
        self.platform, self._patch = platform, monkeypatch
        self.articles, self.signals = platform["a"], platform["s"]
        self.analyst, self.colleague, self.admin = (Viewer(platform[name].id) for name in ("analyst", "colleague", "admin"))

    def at(self, *moment: int) -> datetime:
        """Который час у базы и у окна выпуска, по Москве."""
        self.now = now = datetime(*moment, tzinfo=MSK)
        self._patch.setattr(notifications_store, "clock", lambda conn: now)
        self._patch.setattr(feed_window, "_now", lambda: now)
        return now

    def since(self, moment: str) -> None:
        self._patch.setattr(notifications, "SINCE", moment)

    def step(self) -> str:
        """Шаг планировщика той же командой, что в цикле; что он напечатал, с отказом, если команда им кончилась."""
        printed = io.StringIO()
        try:
            with redirect_stdout(printed):
                cli.main(["notifications"])
        except SystemExit as refused:
            return f"{printed.getvalue()}{refused}"
        return printed.getvalue()

    def mark(self, person: Viewer, key: str, *moment: int, status: str = "digest") -> int:
        """Отметка на карточке с экрана в этот день; номер статьи или карточки."""
        now = datetime(*moment, tzinfo=MSK)
        self._patch.setattr(feed_window, "_now", lambda: now)
        if key in self.articles:
            number, path, table, body = self.articles[key], "articles", "article", {"status": status}
        else:
            number, path, table, body = self.signals[key], "signals", "signal", {"selected_for_digest": status == "digest"}
        response = person.client.patch(f"/api/{path}/{number}", json=body)
        assert response.status_code == 200, response.text
        sql(f"UPDATE {table}_marks SET updated_at = %s WHERE {table}_id = %s", (now, number))
        return number


@pytest.fixture()
def bell(issue, monkeypatch):  # noqa: F811: фикстура
    monkeypatch.setattr(config, "FEED_ROLLOVER_DAY", 11)
    sql("UPDATE users SET admitted_at = now()")
    found = Bell(issue, monkeypatch)
    found.since("2026-08-01")
    found.at(2026, 9, 29, 12)
    return found
