"""Вход в кабинет из Telegram: по подписи данных запуска и связка номера Telegram с учёткой.

Вход по подписи: подпись Telegram действует (telegram_init_data), номер связан с допущенной учёткой: токен кабинета на
CABINET_SESSION_HOURS часов. Номер не связан или учётка ждёт допуска: «нужна связка», и человек входит почтой и
паролем. Связка: та же подпись и пароль учётки с теми же лимитами попыток, что у входа на сайт (auth_limits); учётке
без допуска «нужен код допуска», связка заводится после кода. Неудачных подписей с одного адреса не больше
TELEGRAM_LOGIN_FAILURES_PER_IP_HOUR за час, входов одного номера не больше TELEGRAM_LOGINS_PER_USER_HOUR."""

from __future__ import annotations

import logging
import math
from typing import Any

from oiltech_digest import admission, auth_limits, cabinet_config, telegram_init_data
from oiltech_digest.db import repository, telegram_links_store

logger = logging.getLogger(__name__)

SIGNATURE_REFUSED = "Вход из Telegram не подтверждён: закройте кабинет и откройте его заново кнопкой «Кабинет»."
NOT_CONFIGURED = "Вход из Telegram пока не настроен на платформе. Откройте платформу в браузере."
TOO_MANY = "Слишком много попыток входа из Telegram. Попробуйте через {minutes} мин."
LINK_REQUIRED = "Свяжите Telegram с учёткой платформы: войдите почтой и паролем один раз, дальше без пароля."
WAITS_ADMISSION = "Учётка ждёт допуска: войдите почтой и паролем, затем введите код допуска."
BAD_PASSWORD = "Неверный email или пароль"


class Denied(Exception):
    """Отказ входа: код ответа, текст для человека, через сколько секунд повторить (для 429)."""

    def __init__(self, status: int, detail: str, retry_after: int | None = None) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail
        self.retry_after = retry_after


def _too_many(seconds: float) -> Denied:
    wait = max(1, math.ceil(seconds))
    return Denied(429, TOO_MANY.format(minutes=max(1, math.ceil(wait / 60))), wait)


def _verified(init_data: str, ip: str | None) -> telegram_init_data.Launch:
    """Подпись Telegram действует; иначе отказ, и неудача идёт в счёт адреса."""
    if ip is not None:
        failures, retry_after = telegram_links_store.failures_from(ip)
        if failures >= cabinet_config.TELEGRAM_LOGIN_FAILURES_PER_IP_HOUR:
            raise _too_many(retry_after)
    try:
        return telegram_init_data.verify(
            init_data, bot_id=cabinet_config.TELEGRAM_BOT_ID,
            public_key_hex=cabinet_config.TELEGRAM_INIT_DATA_PUBLIC_KEY,
            max_age=cabinet_config.TELEGRAM_INIT_DATA_MAX_AGE,
        )
    except telegram_init_data.NotConfigured as exc:
        logger.warning("cabinet: %s", exc)
        raise Denied(503, NOT_CONFIGURED) from None
    except telegram_init_data.Refused as exc:
        logger.info("cabinet: подпись Telegram не принята: %s", exc)
        telegram_links_store.record_attempt(ip, None, "bad_signature")
        raise Denied(401, SIGNATURE_REFUSED) from None


def _session(user: dict[str, Any], start_param: str | None) -> dict[str, Any]:
    token = repository.create_user_session(int(user["id"]), kind="cabinet")
    clean = {key: value for key, value in user.items() if key != "admitted_at"}
    return {"ok": True, "token": token, "expires_in": cabinet_config.CABINET_SESSION_HOURS * 3600,
            "start_param": start_param, "user": {**clean, "session_kind": "cabinet"}}


def login(init_data: str, ip: str | None) -> dict[str, Any]:
    """Вход по подписи: токен кабинета или «нужна связка». Повтор той же подписи, пока она свежая, пускает того же
    человека: мини-приложение после перезагрузки шлёт те же данные запуска."""
    launch = _verified(init_data, ip)
    logins, retry_after = telegram_links_store.logins_of(launch.tg_user_id)
    if logins >= cabinet_config.TELEGRAM_LOGINS_PER_USER_HOUR:
        raise _too_many(retry_after)
    user = telegram_links_store.user_of_telegram(launch.tg_user_id)
    if user is None or user.get("admitted_at") is None:
        telegram_links_store.record_attempt(ip, launch.tg_user_id, "link_required")
        return {"ok": False, "link_required": True, "start_param": launch.start_param,
                "detail": LINK_REQUIRED if user is None else WAITS_ADMISSION}
    telegram_links_store.record_attempt(ip, launch.tg_user_id, "ok")
    return _session(user, launch.start_param)


def link(init_data: str, email: str, password: str, ip: str | None, code: str | None = None) -> dict[str, Any]:
    """Связать номер Telegram с учёткой и войти. Сначала подпись (без неё пароль не проверяется), затем пароль с лимитами
    входа на сайт, затем допуск (без него «нужен код допуска», с кодом: допуск), затем «один к одному»."""
    launch = _verified(init_data, ip)
    kind = auth_limits.ADMIT if code is not None else auth_limits.LOGIN
    try:
        user, attempt = auth_limits.authenticate(kind, ip, email, password)
    except auth_limits.Refused as exc:
        raise Denied(429, exc.detail, exc.retry_after) from None
    if user is None:
        raise Denied(401, BAD_PASSWORD)
    user_id = int(user["id"])
    if code is not None:
        try:
            admission.redeem(user_id, code)
        except admission.AdmissionRefused as exc:
            auth_limits.finish_sign_in(attempt, auth_limits.BAD_CODE)
            raise Denied(400, str(exc)) from None
    elif not admission.is_admitted(user_id):
        auth_limits.finish_sign_in(attempt, auth_limits.OK)
        return {"ok": False, "admission_required": True, "detail": admission.request_code(user)}
    auth_limits.finish_sign_in(attempt, auth_limits.OK)
    try:
        telegram_links_store.link(user_id, launch.tg_user_id, launch.username)
    except telegram_links_store.LinkConflict as exc:
        raise Denied(409, str(exc)) from None
    telegram_links_store.record_attempt(ip, launch.tg_user_id, "ok")
    linked = telegram_links_store.user_of_telegram(launch.tg_user_id)
    return _session(linked or user, launch.start_param)
