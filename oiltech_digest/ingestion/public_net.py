"""Сбор ходит только на публичные адреса: во внутреннюю сеть (частная сеть, локальный адрес, служебный адрес облака,
имя соседнего контейнера) запросов нет.

Адрес приходит со страницы чужого сайта: ссылка ленты, `<base href>`, переадресация, адрес картинки. Прямые запросы
(requests) проверяются дважды на каждом соединении, в том числе на каждой переадресации: имя сайта до соединения и адрес
уже установленного соединения до первого байта (TLS или HTTP), так что запрос не уходит, даже если имя разрешилось
иначе между двумя проверками. Браузер так не проверить: запросы его контекста судит `guard_browser` по имени сайта,
переадресацию он не видит, поэтому конечный адрес страницы проверяет разбор (`is_public_url`). Через прокси
(PROXY_URL) соединение идёт к прокси, и адрес сайта разрешает он: такие запросы здесь не проверяются.
"""

from __future__ import annotations

import ipaddress
import socket
from typing import Any, Callable
from urllib.parse import urlsplit

import requests
from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool

# Проверка встаёт в HTTPConnection._new_conn (urllib3 закреплена в requirements.txt): без него защита молча отключилась
# бы, поэтому без него модуль не грузится, и приложение не стартует.
if not callable(getattr(HTTPConnection, "_new_conn", None)):
    raise ImportError("в urllib3 нет HTTPConnection._new_conn: проверка внутренних адресов не встанет")

# NAT64: внутри адреса IPv6 лежит IPv4, судить надо его (64:ff9b::a00:5 это 10.0.0.5).
_NAT64 = ipaddress.ip_network("64:ff9b::/96")
# Статус загрузки браузером, когда страница во внутренней сети.
INTERNAL_ADDRESS = "error:internal_address"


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


def resolve(host: str, port: int) -> list[str]:
    """Адреса имени сайта; не разрешилось: пусто."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        return []
    return sorted({str(info[4][0]) for info in infos})


def all_public(addresses: list[str]) -> bool:
    """Все адреса публичные (пустой список тоже: судить не по чему)."""
    return all(is_public(address) for address in addresses)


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


def is_public_url(url: str, cache: dict[str, bool] | None = None) -> bool:
    """Адрес http(s), имя которого разрешается только в публичные адреса. Битый адрес, иная схема, неразрешимое имя:
    нет. `cache`: решения по имени и порту на один рендер страницы."""
    target = _target(url)
    if target is None:
        return False
    key = f"{target[0]}:{target[1]}"
    if cache is None or key not in cache:
        addresses = resolve(*target)
        verdict = bool(addresses) and all_public(addresses)
        if cache is None:
            return verdict
        cache[key] = verdict
    return cache[key]


def is_internal_url(url: str) -> bool:
    """Имя сайта разрешилось, и среди его адресов есть внутренний. Битый адрес и неразрешимое имя не внутренние: запрос
    с ними упадёт сам, а браузер их тоже не пустит (guard_browser)."""
    target = _target(url)
    return target is not None and not all_public(resolve(*target))


def guard_browser(context: Any) -> None:
    """Контекст браузера Playwright: запрос по http(s) во внутреннюю сеть обрывается у всех его страниц, в том числе у
    первого запроса всплывающего окна (page.route его не видит); WebSocket до сервера не доходит, сбору и печати он не
    нужен.
    Service Worker вызывающий выключает при создании контекста (service_workers="block"): его запросы мимо route.
    Иные схемы не сеть (data:, blob:) или закрыты самим браузером для страницы сайта (file:). Переадресацию route не
    видит: конечный адрес документа проверяет вызывающий (is_public_url)."""
    context.route("**/*", request_guard())
    # Обработчик не соединяет сокет с сервером: страница видит открытый сокет, сервер не получает ничего. Закрытие
    # сокета из обработчика вешает Playwright (проверено на 1.62).
    context.route_web_socket("**/*", lambda socket_route: None)


def request_guard() -> Callable[[Any], None]:
    """Обработчик route: запрос по http(s) во внутреннюю сеть обрывается, остальное идёт как есть.

    Пропущенный запрос продолжает сам Playwright (fallback, без обращения к браузеру из обработчика): он молча
    бросает запрос, чья страница уже закрыта. Обработчик, что продолжает запрос сам, при закрытии и при снятии
    браузера по сроку печатал трассу на каждый запрос в обработке."""
    verdicts: dict[str, bool] = {}

    def guard(route: Any) -> None:
        url = route.request.url
        if not url.lower().startswith(("http:", "https:")) or is_public_url(url, verdicts):
            route.fallback()
        else:
            route.abort("blockedbyclient")

    return guard


def close_guarded(browser: Any, context: Any | None) -> None:
    """Закрыть браузер с контекстом под guard_browser: сначала контекст, потом браузер.

    С началом закрытия контекста Playwright придерживает новые запросы его страниц, не отдавая их обработчику, а те,
    что уже в обработке, кончаются вместе со страницами. Браузер, закрытый сразу, оставлял запросы, пришедшие при
    закрытии, висеть до выхода из Playwright: asyncio писал «pipe closed by peer» и трассу отменённой задачи. Сбой
    закрытия контекста не мешает: браузер закрывает и его."""
    if context is not None:
        try:
            context.close()
        except Exception:  # noqa: BLE001: браузер зависший или снятый по сроку, его закрытие ниже
            pass
    browser.close()


class _PublicOnly:
    """Соединение только с публичным адресом: имя сайта проверяется до соединения (при обычном разрешении имени во
    внутреннюю сеть не уходит даже попытка соединения, и недоступный внутренний адрес не тратит повторы сбора), адрес
    уже установленного соединения до первого байта: если имя разрешилось иначе между проверками, соединение
    открылось, но закрывается до запроса."""

    host: str
    port: int

    def _new_conn(self):
        if not all_public(resolve(getattr(self, "_dns_host", self.host), self.port)):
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
