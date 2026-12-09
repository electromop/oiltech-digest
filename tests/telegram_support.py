"""Подпись данных запуска мини-приложения в тестах: своя пара Ed25519 вместо ключа Telegram (открытый ключ задаётся
настройкой cabinet_config.TELEGRAM_INIT_DATA_PUBLIC_KEY), строка подписи как в документации Mini Apps."""

from __future__ import annotations

import base64
import json
import time
from urllib.parse import urlencode

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from oiltech_digest import cabinet_config

KEY = Ed25519PrivateKey.generate()
OTHER_KEY = Ed25519PrivateKey.generate()
PUBLIC_HEX = KEY.public_key().public_bytes_raw().hex()
BOT_ID = 7000001
TG_USER = 4242001


def init_data(*, user_id: int = TG_USER, first_name: str = "Иван", username: str | None = "ivan_test",
              auth_date: float | None = None, start_param: str | None = None, bot_id: int = BOT_ID,
              key: Ed25519PrivateKey = KEY, after_signing: dict[str, str] | None = None) -> str:
    user = {"id": user_id, "first_name": first_name, "language_code": "ru"}
    if username:
        user["username"] = username
    fields = {
        "auth_date": str(int(time.time() if auth_date is None else auth_date)),
        "query_id": "AAHtest",
        "user": json.dumps(user, ensure_ascii=False, separators=(",", ":")),
    }
    if start_param is not None:
        fields["start_param"] = start_param
    check = f"{bot_id}:WebAppData\n" + "\n".join(f"{name}={value}" for name, value in sorted(fields.items()))
    fields["signature"] = base64.urlsafe_b64encode(key.sign(check.encode("utf-8"))).rstrip(b"=").decode("ascii")
    fields["hash"] = "0" * 64
    fields.update(after_signing or {})
    return urlencode(fields)


@pytest.fixture()
def telegram_bot(monkeypatch):
    """Вход из Telegram настроен: номер бота и открытый ключ тестовой пары."""
    monkeypatch.setattr(cabinet_config, "TELEGRAM_BOT_ID", BOT_ID)
    monkeypatch.setattr(cabinet_config, "TELEGRAM_INIT_DATA_PUBLIC_KEY", PUBLIC_HEX)
    monkeypatch.setattr(cabinet_config, "TELEGRAM_BOT_USERNAME", "oiltech_test_bot")
