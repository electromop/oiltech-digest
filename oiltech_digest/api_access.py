"""Доступ к API: кто вошёл (сессия по cookie) и только ли администратор. Отдельно от api.py, чтобы маршруты в своих
модулях (журнал ОС, #189) брали те же зависимости без циклического импорта; api.py отдаёт их под прежними именами, и
подмена в тестах (`api.app.dependency_overrides[api.require_user]`) действует на все маршруты."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import logging
import re
from typing import Any

from fastapi import Cookie, Depends, Header, HTTPException

from oiltech_digest import auth_limits, config
from oiltech_digest.db import repository

logger = logging.getLogger(__name__)

EXCHANGE_CLOSED = "Точка обмена закрыта для этого адреса"
# Ключ программы на Mac (mac_collector): приставка и 32 случайных байта.
_MAC_KEY = re.compile(r"mac_[A-Za-z0-9_-]{43}")
# Хэш токена точки обмена в настройке: SHA-256 в hex. Сам токен вместо хэша точку не откроет никому.
_TOKEN_HASH = re.compile(r"[0-9a-f]{64}")


def consumer_networks() -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    """Адреса потребителя из настройки: IP или сеть через пробел, как их читает Caddy (запятая его роняет). Хоть одна
    запись испорчена: точка закрыта всем, а в журнале предупреждение (молча пропущенная запись открыла бы точку не тому,
    кого имели в виду; Caddy с такой записью не запустится)."""
    networks = []
    for item in (config.EXCHANGE_CONSUMER_IPS or "").split():
        try:
            networks.append(ipaddress.ip_network(item, strict=False))
        except ValueError:
            logger.warning("EXCHANGE_CONSUMER_IPS: «%s» не адрес и не сеть (через пробел, без запятых), точка обмена "
                           "закрыта", item)
            return []
    return networks


def exchange_setup_problems() -> list[str]:
    """Что в настройках точки обмена не даст потребителю войти: пусто, если всё задано верно. Видны во вкладке «Журнал
    обмена» и в команде exchange-status."""
    problems = []
    networks = consumer_networks()
    if not networks:
        problems.append("нет адреса потребителя или он испорчен (EXCHANGE_CONSUMER_IPS, IP или сеть через пробел)")
    for network in networks:
        if auth_limits.is_internal_network(network):
            problems.append(f"адрес потребителя {network} внутренний: приложение не отличает его от адреса Caddy и не "
                            "пускает, нужен внешний адрес потребителя")
    if not _TOKEN_HASH.fullmatch(config.EXCHANGE_TOKEN_HASH or ""):
        problems.append("нет хэша токена (EXCHANGE_TOKEN_HASH: SHA-256 токена в hex, 64 знака, не сам токен)")
    return problems


def exchange_point_refusal(host: str | None, authorization: str | None) -> tuple[int, str] | None:
    """Почему запрос к точке обмена не пускать (код и текст) или None. Сначала адрес (настоящий адрес клиента,
    auth_limits.client_address; адрес не задан: закрыто всем), потом токен (на ядре только его SHA-256). Один отказ на
    зависимость маршрутов точки (exchange_api) и ворота тела (request_guard): они проверяют до чтения тела."""
    networks = consumer_networks()
    address = auth_limits.client_address(host)
    if not networks or address is None or not any(ipaddress.ip_address(address) in net for net in networks):
        return 403, EXCHANGE_CLOSED
    if not _TOKEN_HASH.fullmatch(config.EXCHANGE_TOKEN_HASH or ""):
        return 503, "Точка обмена не настроена: нет хэша токена (EXCHANGE_TOKEN_HASH)"
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        return 401, "Нужен токен точки обмена"
    if not hmac.compare_digest(hashlib.sha256(token.encode("utf-8")).hexdigest(), config.EXCHANGE_TOKEN_HASH):
        return 401, "Неверный токен точки обмена"
    return None


def external_worker_refusal(authorization: str | None) -> tuple[int, str] | None:
    """Почему запрос воркера NL не пускать (код и текст) или None. Один отказ на зависимость маршрутов
    (api.require_external_worker) и ворота тела (request_guard), которые проверяют токен до чтения тела."""
    if not config.EXTERNAL_WORKER_TOKEN_HASH:
        return 503, "External worker auth is not configured"
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        return 401, "External worker token required"
    if not hmac.compare_digest(hashlib.sha256(token.encode("utf-8")).hexdigest(), config.EXTERNAL_WORKER_TOKEN_HASH):
        return 401, "Invalid external worker token"
    return None


def bearer_token(authorization: str | None) -> str | None:
    """Токен из заголовка «Authorization: Bearer …» или None (нет заголовка, другая схема, пустой токен)."""
    scheme, _, token = (authorization or "").partition(" ")
    token = token.strip()
    return token if scheme.lower() == "bearer" and token else None


def mac_program_key(authorization: str | None) -> str | None:
    """Ключ программы на Mac из заголовка, если он похож на настоящий: проверка без базы, чтобы ворота тела
    (request_guard) отсекли чужой запрос до чтения страницы. Действует ли ключ, решает mac_collector.owner_of."""
    key = bearer_token(authorization)
    return key if key and _MAC_KEY.fullmatch(key) else None


def _session_user(session_token: str | None, authorization: str | None, *, visit: bool = True) -> dict[str, Any] | None:
    """Кто вошёл: токен кабинета в заголовке (мини-приложение Telegram, в его рамке кука сайта не доходит) или кука
    сайта. Заголовок есть: смотрим только его, и он принимает только сессию кабинета; кука только сессию сайта."""
    cabinet = bearer_token(authorization)
    if cabinet is not None:
        user = repository.get_user_by_session(cabinet, kind="cabinet", visit=visit)
        return None if user is None else {**user, "session_kind": "cabinet"}
    if not session_token:
        return None
    user = repository.get_user_by_session(session_token, kind="site", visit=visit)
    return None if user is None else {**user, "session_kind": "site"}


def optional_user(
    session_token: str | None = Cookie(default=None, alias=config.AUTH_COOKIE_NAME),
    authorization: str | None = Header(default=None),
) -> dict[str, Any] | None:
    """Кто вошёл, если вошёл: для ответов, где без входа видно меньше (readiness). Ошибка базы: гость, ответы с
    require_user решают доступ сами."""
    try:
        return _session_user(session_token, authorization)
    except Exception:  # noqa: BLE001 - необязательный вход не валит ответ, который нужен и без базы
        logger.warning("optional_user: сессию не проверить", exc_info=True)
        return None


def _entered(session_token: str | None, authorization: str | None, *, visit: bool) -> dict[str, Any]:
    user = _session_user(session_token, authorization, visit=visit)
    if user is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return user


def require_user(
    session_token: str | None = Cookie(default=None, alias=config.AUTH_COOKIE_NAME),
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    """Вход на каждой точке: кука сайта или токен кабинета в заголовке, наравне."""
    return _entered(session_token, authorization, visit=True)


def require_user_polling(
    session_token: str | None = Cookie(default=None, alias=config.AUTH_COOKIE_NAME),
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    """Тот же вход для запроса, который открытая вкладка шлёт сама: обращением человека он не считается."""
    return _entered(session_token, authorization, visit=False)


def require_admin(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    """Доступ только администратору (настройка тегов/скоринга/источников, пользователи)."""
    if (user.get("role") or "user") != "admin":
        raise HTTPException(status_code=403, detail="Требуются права администратора")
    return user


def _named_admin(user: dict[str, Any], named: frozenset[int]) -> bool:
    """Администратор, названный в настройке. Пустая настройка закрывает раздел всем, а не открывает администраторам."""
    return (user.get("role") or "user") == "admin" and int(user.get("id") or 0) in named


def exchange_journal_open_to(user: dict[str, Any]) -> bool:
    """Открыт ли учётке «Журнал обмена» (EXCHANGE_JOURNAL_USER_IDS)."""
    return _named_admin(user, config.EXCHANGE_JOURNAL_USER_IDS)


def mac_collector_open_to(user: dict[str, Any]) -> bool:
    """Открыт ли учётке «Сбор с Mac» (MAC_COLLECTOR_USER_IDS)."""
    return _named_admin(user, config.MAC_COLLECTOR_USER_IDS)


def require_exchange_journal(user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """Доступ к «Журналу обмена»: стоит на всём маршрутизаторе журнала (exchange_api.journal_router)."""
    if not exchange_journal_open_to(user):
        raise HTTPException(status_code=403, detail="Раздел закрыт")
    return user


def require_mac_collector(user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """Доступ к блоку «Сбор с Mac»: на каждой его точке (mac_collector_api)."""
    if not mac_collector_open_to(user):
        raise HTTPException(status_code=403, detail="Раздел закрыт")
    return user
