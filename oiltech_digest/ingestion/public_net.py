"""Сбор ходит только на публичные адреса: во внутреннюю сеть (частная сеть, локальный адрес, служебный адрес облака,
имя соседнего контейнера) соединение не открывается.

Адрес приходит со страницы чужого сайта: ссылка ленты, `<base href>`, переадресация, адрес картинки. Поэтому
проверяется адрес, с которым соединение уже установлено, до первого байта запроса (TLS или HTTP): проверку не обходят
ни переадресация, ни поддомен, ни имя сайта, которое разрешается во внутренний адрес, в том числе после проверки.
Браузер так не проверить: его запросы судит page.route по имени сайта (`browser_guard`), а конечный адрес страницы
после переадресаций проверяет разбор (`public_url`). Через прокси (PROXY_URL) соединение идёт к прокси, и адрес
сайта разрешает он: такие запросы здесь не проверяются.
"""

from __future__ import annotations

import ipaddress
import socket
from typing import Any, Callable
from urllib.parse import urlsplit

import requests
from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool

# NAT64: внутри адреса IPv6 лежит IPv4, судить надо его (64:ff9b::a00:5 это 10.0.0.5).
_NAT64 = ipaddress.ip_network("64:ff9b::/96")


class InternalAddress(Exception):
    """Адрес сайта во внутренней сети: соединение закрыто до запроса. Не ошибка сети: повторять запрос незачем."""


def is_public(address: str) -> bool:
    """Публичный адрес: глобальный и не групповой. Адрес с зоной (fe80::1%eth0) и не адрес: внутренний."""
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return False
    if parsed.version == 6 and parsed in _NAT64:
        parsed = ipaddress.ip_address(int(parsed) & 0xFFFFFFFF)
    return parsed.is_global and not parsed.is_multicast


def _target(url: str) -> tuple[str, int] | None:
    """Имя сайта и порт адреса http(s); битый адрес или иная схема: None."""
    try:
        parts = urlsplit(url)
        host, port = parts.hostname, parts.port
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not host:
        return None
    return host, port or (443 if parts.scheme == "https" else 80)


def _addresses(host: str, port: int) -> list[str]:
    """Адреса имени; не разрешилось: пусто."""
    try:
        return [str(info[4][0]) for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]
    except (OSError, UnicodeError):
        return []


def public_url(url: str, cache: dict[str, bool] | None = None) -> bool:
    """Адрес http(s), имя которого разрешается только в публичные адреса. Битый адрес, иная схема, неразрешимое имя:
    нет. `cache`: решения по имени и порту на один рендер страницы."""
    target = _target(url)
    if target is None:
        return False
    key = f"{target[0]}:{target[1]}"
    if cache is not None and key in cache:
        return cache[key]
    addresses = _addresses(*target)
    verdict = bool(addresses) and all(is_public(address) for address in addresses)
    if cache is not None:
        cache[key] = verdict
    return verdict


def internal_url(url: str) -> bool:
    """Имя сайта разрешилось, и среди его адресов есть внутренний. Битый адрес и неразрешимое имя не внутренние: запрос
    с ними упадёт сам, а обработчик браузера их тоже не пустит."""
    target = _target(url)
    addresses = _addresses(*target) if target else []
    return bool(addresses) and not all(is_public(address) for address in addresses)


def browser_guard() -> Callable[[Any], None]:
    """Обработчик page.route: запрос браузера (документ, картинка, скрипт) по http(s) во внутреннюю сеть обрывается.
    Иные схемы не сеть (data:, blob:) или закрыты самим браузером для страницы сайта (file:). Переадресацию page.route
    не видит: конечный адрес документа проверяет вызывающий (public_url)."""
    verdicts: dict[str, bool] = {}

    def guard(route: Any) -> None:
        url = route.request.url
        if not url.lower().startswith(("http:", "https:")) or public_url(url, verdicts):
            route.continue_()
        else:
            route.abort("blockedbyclient")

    return guard


class _PublicOnly:
    """Соединение только с публичным адресом: имя сайта проверяется до соединения (во внутреннюю сеть не уходит даже
    попытка соединения, и недоступный внутренний адрес не тратит повторы сбора), адрес уже установленного соединения
    до первого байта (имя могло разрешиться иначе между двумя проверками)."""

    host: str
    port: int

    def _new_conn(self):
        if not all(is_public(address) for address in _addresses(getattr(self, "_dns_host", self.host), self.port)):
            raise InternalAddress(f"{self.host}: адрес сайта во внутренней сети")
        sock = super()._new_conn()
        try:
            address = str(sock.getpeername()[0])
        except OSError:
            address = ""
        if not is_public(address):
            sock.close()
            raise InternalAddress(f"{self.host}: адрес сайта во внутренней сети")
        return sock


class _PublicHTTPConnection(_PublicOnly, HTTPConnection):
    pass


class _PublicHTTPSConnection(_PublicOnly, HTTPSConnection):
    pass


class _PublicHTTPPool(HTTPConnectionPool):
    ConnectionCls = _PublicHTTPConnection


class _PublicHTTPSPool(HTTPSConnectionPool):
    ConnectionCls = _PublicHTTPSConnection


class PublicAdapter(requests.adapters.HTTPAdapter):
    """Адаптер requests: прямые соединения только с публичными адресами, в том числе на каждой переадресации."""

    def init_poolmanager(self, *args: Any, **kwargs: Any) -> None:
        super().init_poolmanager(*args, **kwargs)
        self.poolmanager.pool_classes_by_scheme = {"http": _PublicHTTPPool, "https": _PublicHTTPSPool}


def session(adapter: PublicAdapter | None = None) -> requests.Session:
    """Сессия requests, которая ходит только на публичные адреса (http и https)."""
    result = requests.Session()
    adapter = adapter or PublicAdapter()
    result.mount("http://", adapter)
    result.mount("https://", adapter)
    return result
