"""Данные запуска мини-приложения Telegram (initData): проверка подписи на ядре без токена бота.

Telegram подписывает строку данных своим ключом Ed25519: «<номер бота>:WebAppData», перевод строки, затем все поля,
кроме hash и signature, по алфавиту в виде «ключ=значение» через перевод строки; signature это base64url подписи.
Ядро проверяет её открытым ключом Telegram (cabinet_config.TELEGRAM_INIT_DATA_PUBLIC_KEY): токен бота живёт только на
внешнем узле. Свежесть по auth_date: старше предела данные не принимаются, из будущего тоже (часы клиента и сервера
расходятся на секунды, а не на минуты)."""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
import json
import re
import time
from urllib.parse import parse_qsl

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

# Данные запуска короче килобайта; длинный ввод отказывается до разбора.
MAX_LENGTH = 4096
FUTURE_TOLERANCE_SECONDS = 60
# Параметр запуска кабинета: короткое слово, данных он не несёт (номер карточки, раздел).
_START_PARAM = re.compile(r"[A-Za-z0-9_-]{1,64}")


class Refused(Exception):
    """Подпись не принята; текст для журнала, человеку отвечают общей фразой. counted: неудача идёт в лимит адреса
    (несошедшаяся или испорченная подпись); пустые данные и подпись не по часам (устарела, из будущего) это свои
    клиенты после долгой паузы, а не подбор, их лимит адреса не считает."""

    def __init__(self, message: str, *, counted: bool = True) -> None:
        super().__init__(message)
        self.counted = counted


class NotConfigured(Exception):
    """Номер бота или ключ Telegram не заданы: вход из Telegram выключен."""


@dataclass(frozen=True)
class Launch:
    tg_user_id: int
    username: str | None
    first_name: str
    start_param: str | None
    auth_date: int


def check_string(bot_id: int, fields: dict[str, str]) -> bytes:
    lines = [f"{name}={value}" for name, value in sorted(fields.items()) if name not in ("hash", "signature")]
    return (f"{bot_id}:WebAppData\n" + "\n".join(lines)).encode("utf-8")


def _fields(raw: str) -> dict[str, str]:
    if not raw or not raw.strip():
        raise Refused("пустые данные запуска", counted=False)
    if len(raw) > MAX_LENGTH:
        raise Refused("данные запуска слишком длинные")
    try:
        pairs = parse_qsl(raw, keep_blank_values=True, strict_parsing=True)
    except ValueError:
        raise Refused("данные запуска не разобрать") from None
    fields: dict[str, str] = {}
    for name, value in pairs:
        if name in fields:
            raise Refused(f"поле {name} повторяется")
        fields[name] = value
    return fields


def _signature(value: str | None) -> bytes:
    if not value:
        raise Refused("нет подписи")
    try:
        return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except (binascii.Error, ValueError):
        raise Refused("подпись не base64url") from None


def verify(raw: str, *, bot_id: int, public_key_hex: str, max_age: int, now: float | None = None) -> Launch:
    """Проверить данные запуска и вернуть, кто открыл мини-приложение. Refused: подпись не принята (пустые, поддельные,
    чужого бота, устаревшие, испорченные); NotConfigured: номер бота или ключ не заданы."""
    if not bot_id or not public_key_hex:
        raise NotConfigured("вход из Telegram не настроен: нет номера бота или ключа Telegram")
    fields = _fields(raw)
    signature = _signature(fields.get("signature"))
    try:
        key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_key_hex))
    except ValueError:
        raise NotConfigured("ключ Telegram задан неверно (нужен hex открытого ключа Ed25519)") from None
    try:
        key.verify(signature, check_string(bot_id, fields))
    except InvalidSignature:
        raise Refused("подпись не сходится") from None
    try:
        auth_date = int(fields.get("auth_date", ""))
    except ValueError:
        raise Refused("нет времени подписи") from None
    moment = time.time() if now is None else now
    if moment - auth_date > max_age:
        raise Refused("подпись устарела", counted=False)
    if auth_date - moment > FUTURE_TOLERANCE_SECONDS:
        raise Refused("время подписи впереди часов сервера", counted=False)
    try:
        user = json.loads(fields.get("user", ""))
        tg_user_id = int(user["id"])
    except (ValueError, TypeError, KeyError):
        raise Refused("нет пользователя Telegram") from None
    if tg_user_id <= 0:
        raise Refused("номер пользователя Telegram неверный")
    username = user.get("username") if isinstance(user.get("username"), str) else None
    start = fields.get("start_param")
    return Launch(
        tg_user_id=tg_user_id,
        username=(username or None) and username[:64],
        first_name=str(user.get("first_name") or "")[:128],
        start_param=start if start and _START_PARAM.fullmatch(start) else None,
        auth_date=auth_date,
    )
