"""Общее для тестов точек ядра бота кабинета (ступень 2): токен воркера, связанные учётки участника и администратора,
готовая к каналу карточка. Часы окна ленты заморожены на 29.09 12:00 МСК (фикстура issue)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from oiltech_digest import api, cabinet_config, config
from tests.digest_user_path_support import issue  # noqa: F401: фикстура
from tests.os_journal_support import business
from tests.test_admission import _sql

WORKER = {"Authorization": "Bearer worker-token"}
MEMBER_TG, ADMIN_TG = 4242, 4343
DRILLING = "Бурение и строительство скважин"


@pytest.fixture()
def bot(issue, monkeypatch):
    """Бот говорит с ядром токеном воркера; участник и администратор связали Telegram и допущены."""
    monkeypatch.setattr(config, "EXTERNAL_WORKER_TOKEN_HASH", api._sha256_hex("worker-token"))
    _sql("UPDATE users SET admitted_at = now(), display_name = 'Мария' WHERE id = %s", (issue["colleague"].id,))
    _sql("UPDATE users SET admitted_at = now() WHERE id = %s", (issue["admin"].id,))
    _sql("INSERT INTO telegram_links (user_id, tg_user_id) VALUES (%s, %s), (%s, %s)",
         (issue["colleague"].id, MEMBER_TG, issue["admin"].id, ADMIN_TG))
    return issue


@pytest.fixture()
def channel(bot, monkeypatch):
    """Канал сигналов включён: в него идут карточки, принятые с 1 января 2026."""
    monkeypatch.setattr(cabinet_config, "SIGNAL_CHANNEL_SINCE", "2026-01-01T00:00:00+03:00")
    return bot


def get(path, **params):
    return TestClient(api.app).get(path, params=params, headers=WORKER)


def post(path, body=None, **params):
    return TestClient(api.app).post(path, json=body, params=params, headers=WORKER)


def ready(article_id: int, *, band: str = "strong", score: float = 82, theme: str = DRILLING, **fields) -> int:
    """Карточка бизнес-ленты, готовая к каналу: принята «Отбором», «Карточка» и баллы второго вызова есть, суть и
    русский заголовок написаны."""
    values = {"score": score, "score_band": band, "theme": theme, "scores_recipe": {"agent": "signal_scores"},
              "title_ru": "Буровой подрядчик получил контракт на 40 скважин",
              "summary": ("Сервисная компания выиграла тендер на бурение 40 скважин. Работы начнутся весной. "
                          "Контракт рассчитан на два года."), **fields}
    signal_id = business(article_id, **{key: value for key, value in values.items() if key != "accepted_at"})
    _sql("UPDATE signals SET accepted_at = COALESCE(%s, now()) WHERE id = %s", (fields.get("accepted_at"), signal_id))
    return signal_id
