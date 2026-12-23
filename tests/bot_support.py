"""Общее для тестов точек ядра бота кабинета (ступень 2): токен воркера, связанные учётки участника и администратора,
готовая к каналу карточка. Часы окна ленты заморожены на 29.09 12:00 МСК (фикстура issue)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from psycopg.types.json import Json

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
    """Канал сигналов включён: в него идут карточки с 65 баллов, принятые с 1 января 2026."""
    monkeypatch.setattr(cabinet_config, "SIGNAL_CHANNEL_SINCE", "2026-01-01T00:00:00+03:00")
    monkeypatch.setattr(cabinet_config, "SIGNAL_CHANNEL_MIN_SCORE", 65)
    return bot


def get(path, **params):
    return TestClient(api.app).get(path, params=params, headers=WORKER)


def post(path, body=None, **params):
    return TestClient(api.app).post(path, json=body, params=params, headers=WORKER)


def reprint_check(*, status: str = "ok", dry_run: bool = False, full_check: bool = True, errors: int = 0,
                  minutes_ago: float = 0) -> None:
    """Сверка перепечаток, поставленная minutes_ago минут назад, закончилась с этим итогом."""
    _sql("INSERT INTO background_jobs (kind, status, payload_json, result_json, created_at)"
         " VALUES ('reprint_review', %s, %s, %s, now() - make_interval(secs => %s))",
         (status, Json({"pairs": [], "dry_run": dry_run, "full_check": full_check}),
          Json({"reprint_review": True, "verdicts": [], "stats": {"checked": 0, "reprints": 0, "errors": errors}}),
          minutes_ago * 60))


def ready(article_id: int, *, band: str = "strong", score: float = 82, theme: str = DRILLING,
          reprints_checked: bool = True, **fields) -> int:
    """Карточка бизнес-ленты, готовая к каналу: принята «Отбором», «Карточка» и баллы второго вызова есть, суть и
    русский заголовок написаны (принята 10 минут назад); reprints_checked: после готовности прошла сверка перепечаток
    (её канал ждёт)."""
    values = {"score": score, "score_band": band, "theme": theme, "scores_recipe": {"agent": "signal_scores"},
              "title_ru": "Буровой подрядчик получил контракт на 40 скважин",
              "summary": ("Сервисная компания выиграла тендер на бурение 40 скважин. Работы начнутся весной. "
                          "Контракт рассчитан на два года."), **fields}
    signal_id = business(article_id, **{key: value for key, value in values.items() if key != "accepted_at"})
    _sql("UPDATE signals SET accepted_at = COALESCE(%s, now() - interval '10 minutes') WHERE id = %s",
         (fields.get("accepted_at"), signal_id))
    if reprints_checked:
        reprint_check()
    return signal_id
