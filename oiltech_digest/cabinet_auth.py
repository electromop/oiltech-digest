"""Вход в кабинет из Telegram по подписи данных запуска и связка номера Telegram с учёткой.

Кабинет в Telegram открыт только тем, кто уже есть на платформе. Вход по подписи: подпись Telegram действует
(telegram_init_data), номер связан с допущенной учёткой: токен кабинета на CABINET_SESSION_HOURS часов от времени
подписи. Номер не связан: отказ («нужна связка»). Связку начинает вошедшая сессия платформы: «Профиль», «Связать Telegram»
даёт одноразовый код (telegram_links_store.issue_link_code); код приходит в Telegram в подписанных данных запуска
(ссылка https://t.me/<бот>?startapp=link_<код>) или вводится руками, подпись для связки не старше
TELEGRAM_LINK_MAX_AGE; связка только после подтверждения человеком, увидевшим, с какой учёткой его свяжут. Пароль в Telegram не вводится: ссылка на платформу с чужими данными запуска в адресе не может
привязать чужой Telegram к учётке того, кто её открыл. Неудач с одного адреса (несошедшаяся подпись, неверный код) не
больше TELEGRAM_LOGIN_FAILURES_PER_IP_HOUR за час, неверных кодов с номера не больше TELEGRAM_LINK_FAILURES_PER_HOUR,
входов одного номера не больше TELEGRAM_LOGINS_PER_USER_HOUR."""

from __future__ import annotations

import logging
import math
import time
from datetime import datetime, timezone
from typing import Any

from oiltech_digest import admission, auth_limits, cabinet_config, telegram_init_data
from oiltech_digest.db import repository, telegram_links_store

logger = logging.getLogger(__name__)

SIGNATURE_REFUSED = "Вход из Telegram не подтверждён: закройте кабинет и откройте его заново кнопкой «Кабинет»."
NOT_CONFIGURED = "Вход из Telegram пока не настроен на платформе. Откройте платформу в браузере."
TOO_MANY = "Слишком много попыток входа из Telegram. Попробуйте через {minutes} мин."
# Путь связки показывает экран кабинета по шагам (LinkScreen), поэтому здесь одна фраза.
LINK_REQUIRED = "Кабинет в Telegram открыт только участникам платформы."
WAITS_ADMISSION = "Учётка ждёт допуска: войдите на сайте платформы и введите код допуска, затем откройте кабинет снова."
CODE_REFUSED = "Код не подошёл: он одноразовый и действует {minutes} мин. Получите новый в разделе «Профиль» на сайте платформы."
LINK_STALE = "Данные Telegram устарели: закройте кабинет, откройте его заново и введите код ещё раз."
LINKED_ELSEWHERE = ("Этот Telegram уже связан с другой учёткой платформы. Чтобы связать его с этой, сначала отвяжите "
                    "его в разделе «Профиль» той учётки.")
CONFIRM = "Проверьте, что это ваша учётка: ссылку или код из раздела «Профиль» могли прислать чужие."
PASSWORD_AGAIN = ("Введите пароль ещё раз: вход на сайт был больше {minutes} мин. назад, а код связки открывает вход "
                  "из Telegram.")
WRONG_PASSWORD = "Пароль не подошёл: введите пароль от входа на платформу ещё раз."
LINK_PREFIX = "link_"


def _code_refused() -> str:
    return CODE_REFUSED.format(minutes=max(1, cabinet_config.TELEGRAM_LINK_CODE_SECONDS // 60))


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
    """Подпись Telegram действует; иначе отказ, и несошедшаяся подпись идёт в счёт адреса."""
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
        # Пустые, устаревшие и «из будущего» данные запуска не пишутся: в лимит они не идут, и строки росли бы без
        # предела от запросов без входа.
        if exc.counted:
            telegram_links_store.record_attempt(ip, None, "bad_signature")
        raise Denied(401, SIGNATURE_REFUSED) from None


def _session(user: dict[str, Any], launch: telegram_init_data.Launch) -> dict[str, Any]:
    """Токен кабинета: срок от времени подписи, поэтому повтор той же подписи токен не продлевает."""
    signed = datetime.fromtimestamp(launch.auth_date, tz=timezone.utc)
    token = repository.create_user_session(int(user["id"]), kind="cabinet", started_at=signed)
    left = max(0, int(launch.auth_date + cabinet_config.CABINET_SESSION_HOURS * 3600 - time.time()))
    clean = {key: value for key, value in user.items() if key != "admitted_at"}
    return {"ok": True, "token": token, "expires_in": left, "start_param": launch.start_param,
            "user": {**clean, "session_kind": "cabinet"}}


def code_from_start(start_param: str | None) -> str | None:
    """Код связки из параметра запуска «link_<код>»; иначе None."""
    if not start_param or not start_param.startswith(LINK_PREFIX):
        return None
    return telegram_links_store.normalize_code(start_param[len(LINK_PREFIX):])


def _refusal(detail: str, start_param: str | None) -> dict[str, Any]:
    return {"ok": False, "link_required": True, "detail": detail, "start_param": start_param}


def login(init_data: str, ip: str | None) -> dict[str, Any]:
    """Вход по подписи: токен кабинета или отказ «нужна связка». Повтор той же подписи, пока она свежая, пускает того
    же человека: мини-приложение после перезагрузки шлёт те же данные запуска. Код связки в параметре запуска у
    несвязанного номера не связывает сразу: ответ называет учётку кода, связка после подтверждения (link с confirm).
    Номер уже связан, а код другой учётки: отказ, а не тихий вход в прежнюю."""
    launch = _verified(init_data, ip)
    logins, retry_after = telegram_links_store.logins_of(launch.tg_user_id)
    if logins >= cabinet_config.TELEGRAM_LOGINS_PER_USER_HOUR:
        raise _too_many(retry_after)
    user = telegram_links_store.user_of_telegram(launch.tg_user_id)
    code = code_from_start(launch.start_param)
    if user is None and code is not None:
        return _confirmation(launch, _code_owner(launch, code, ip), code)
    if user is not None and code is not None:
        owner = telegram_links_store.owner_of_code(code)
        if owner is not None and owner != int(user["id"]):
            raise Denied(409, LINKED_ELSEWHERE)
    if user is None or user.get("admitted_at") is None:
        telegram_links_store.record_attempt(ip, launch.tg_user_id, "link_required")
        return _refusal(LINK_REQUIRED if user is None else WAITS_ADMISSION, launch.start_param)
    telegram_links_store.record_attempt(ip, launch.tg_user_id, "ok")
    return _session(user, launch)


def link(init_data: str, code_text: str | None, ip: str | None, *, confirm: bool = False) -> dict[str, Any]:
    """Связка кодом, введённым в кабинете Telegram руками или пришедшим в параметре запуска. Без confirm: с какой
    учёткой будет связка (код не тратится); с confirm: связка и вход."""
    launch = _verified(init_data, ip)
    code = telegram_links_store.normalize_code(code_text) or code_from_start(launch.start_param)
    if code is None:
        raise Denied(400, _code_refused())
    if not confirm:
        owner = _code_owner(launch, code, ip)
        linked = telegram_links_store.user_of_telegram(launch.tg_user_id)
        if linked is not None and int(linked["id"]) != owner:
            raise Denied(409, LINKED_ELSEWHERE)
        return _confirmation(launch, owner, code)
    return _link(launch, code, ip)


def _code_checks(launch: telegram_init_data.Launch) -> None:
    """Подпись для связки свежая, неверных кодов с номера меньше предела."""
    if time.time() - launch.auth_date > cabinet_config.TELEGRAM_LINK_MAX_AGE:
        raise Denied(401, LINK_STALE)
    failures, retry_after = telegram_links_store.code_failures_of(launch.tg_user_id)
    if failures >= cabinet_config.TELEGRAM_LINK_FAILURES_PER_HOUR:
        raise _too_many(retry_after)


def _code_owner(launch: telegram_init_data.Launch, code: str, ip: str | None) -> int:
    """Учётка действующего кода без его траты; неверный код идёт в счёт номера и адреса."""
    _code_checks(launch)
    owner = telegram_links_store.owner_of_code(code)
    if owner is None:
        telegram_links_store.record_attempt(ip, launch.tg_user_id, "bad_code")
        raise Denied(400, _code_refused())
    return owner


def _masked_email(email: str) -> str:
    local, _, domain = email.partition("@")
    return f"{local[:1]}***@{domain}" if domain else "***"


def _confirmation(launch: telegram_init_data.Launch, owner: int, code: str) -> dict[str, Any]:
    """Что увидит человек перед связкой: учётка кода (имя и почта не целиком), свой Telegram и сколько материалов из
    бота перейдут к учётке."""
    user = telegram_links_store.account_of(owner)
    name = " ".join(str(user.get("display_name") or "").split())
    masked = _masked_email(str(user.get("email") or ""))
    telegram = launch.first_name + (f" (@{launch.username})" if launch.username else "")
    return {"ok": False, "link_required": True, "detail": CONFIRM, "start_param": launch.start_param,
            "code": telegram_links_store.display_code(code),
            "confirm": {"account": f"{name} ({masked})" if name else masked, "telegram": telegram,
                        "materials": telegram_links_store.unclaimed_materials(launch.tg_user_id)}}


def _link(launch: telegram_init_data.Launch, code: str, ip: str | None) -> dict[str, Any]:
    """Сначала свежесть подписи и лимит неверных кодов, потом код (одноразовый), допуск учётки и «один к одному»."""
    _code_checks(launch)
    user_id = telegram_links_store.take_link_code(code)
    if user_id is None:
        telegram_links_store.record_attempt(ip, launch.tg_user_id, "bad_code")
        raise Denied(400, _code_refused())
    if not admission.is_admitted(user_id):
        raise Denied(403, WAITS_ADMISSION)
    try:
        telegram_links_store.link(user_id, launch.tg_user_id, launch.username)
    except telegram_links_store.LinkConflict as exc:
        raise Denied(409, str(exc)) from None
    telegram_links_store.record_attempt(ip, launch.tg_user_id, "ok")
    # Новая связка видна администратору: строка в журнале ядра и колонка Telegram в «Пользователях».
    logger.info("cabinet: учётка %s связана с Telegram %s", user_id, launch.tg_user_id)
    linked = telegram_links_store.user_of_telegram(launch.tg_user_id)
    if linked is None:  # связку только что удалили параллельно (отвязка)
        raise Denied(409, _code_refused())
    return _session(linked, launch)


def issue_code(user: dict[str, Any], *, session_token: str | None = None, password: str = "",
               ip: str | None = None) -> dict[str, Any]:
    """Код связки для вошедшей учётки: код, параметр запуска, ссылка в Telegram (если имя бота задано) и срок.
    Учётка уже связана: отказ (сначала отвязать). Вход на сайт давнее TELEGRAM_LINK_FRESH_LOGIN_SECONDS: сначала пароль
    ещё раз (428), с теми же лимитами, что у входа."""
    user_id = int(user["id"])
    if telegram_links_store.link_of_user(user_id) is not None:
        raise Denied(409, telegram_links_store.USER_TAKEN)
    started = repository.session_started_at(session_token)
    fresh = started is not None and (datetime.now(timezone.utc) - started).total_seconds() < \
        cabinet_config.TELEGRAM_LINK_FRESH_LOGIN_SECONDS
    if not fresh:
        if not password:
            raise Denied(428, PASSWORD_AGAIN.format(minutes=cabinet_config.TELEGRAM_LINK_FRESH_LOGIN_SECONDS // 60))
        try:
            checked, attempt = auth_limits.authenticate(auth_limits.LOGIN, ip, str(user["email"]), password)
        except auth_limits.Refused as exc:
            raise Denied(429, exc.detail, exc.retry_after) from None
        if checked is None or int(checked["id"]) != user_id:
            raise Denied(401, WRONG_PASSWORD)
        auth_limits.finish_sign_in(attempt, auth_limits.OK)
    code = telegram_links_store.issue_link_code(user_id)
    start = f"{LINK_PREFIX}{code}"
    bot = cabinet_config.TELEGRAM_BOT_USERNAME
    return {"ok": True, "code": telegram_links_store.display_code(code), "start_param": start,
            "link": f"https://t.me/{bot}?startapp={start}" if bot else None,
            "expires_in": cabinet_config.TELEGRAM_LINK_CODE_SECONDS}
