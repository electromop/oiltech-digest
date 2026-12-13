"""Сбор не ходит во внутреннюю сеть по адресу со страницы чужого сайта: ссылка ленты, `<base href>`, переадресация,
адрес картинки. Соединение с внутренним адресом закрывается до первого байта запроса; браузер обрывает такие запросы
по имени сайта, а страницу, на которую его увела переадресация, разбор отбрасывает.

Сеть: только свои серверы на 127.0.0.1, они и есть «внутренняя сеть». Имена сайтов разрешаются подменой getaddrinfo."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import socket
import subprocess
import sys
import threading

import pytest

from oiltech_digest.ingestion import http_client, public_net, source_diagnostics
from oiltech_digest.processing import digest
from tests.test_playwright_parser import ROOT, chromium  # noqa: F401: фикстура

PUBLIC_IP = "93.184.216.34"


@pytest.mark.parametrize("address, public", [
    ("93.184.216.34", True), ("2001:4860:4860::8888", True),
    ("10.0.0.5", False), ("172.16.0.1", False), ("192.168.1.1", False), ("127.0.0.1", False),
    ("169.254.169.254", False), ("0.0.0.0", False), ("100.64.0.1", False), ("224.0.0.1", False),
    ("::1", False), ("fe80::1", False), ("fc00::1", False), ("::ffff:10.0.0.5", False), ("64:ff9b::a00:5", False),
    ("app", False), ("", False),
])
def test_public_address(address, public):
    assert public_net.is_public(address) is public


class _Site:
    """Свой сервер на 127.0.0.1: отдаёт страницу или переадресует; считает запросы."""

    def __init__(self, redirect_to: str | None = None, on_request=None) -> None:
        self.requests = 0
        site = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802: имя задаёт http.server
                site.requests += 1
                if on_request is not None:
                    on_request()
                if redirect_to:
                    self.send_response(302)
                    self.send_header("Location", redirect_to)
                    self.end_headers()
                    return
                body = b"<html><body><p>internal page</p></body></html>"
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/news"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture()
def site():
    started: list[_Site] = []

    def start(redirect_to: str | None = None, on_request=None) -> _Site:
        started.append(_Site(redirect_to, on_request))
        return started[-1]

    yield start
    for item in started:
        item.server.shutdown()
        item.server.server_close()


def test_collection_does_not_connect_to_an_internal_address(site):
    inside = site()

    assert http_client.fetch(inside.url) is None
    assert http_client.probe(inside.url) is None
    result, content = source_diagnostics.probe_url(inside.url)
    assert (result.status, content) == ("ERR", None)
    assert digest._fetch_docx_image(inside.url) is None
    assert inside.requests == 0


def test_redirect_into_the_internal_network_is_not_followed(site, monkeypatch):
    """Сайт издателя переадресует во внутреннюю сеть: второго соединения нет. Оба сервера на 127.0.0.1, поэтому сайт
    считается публичным только до своего ответа: его соединение проходит обе проверки, а по переадресации нет."""
    answered = {"site": False}
    real = public_net.is_public
    monkeypatch.setattr(public_net, "is_public",
                        lambda address: (address == "127.0.0.1" and not answered["site"]) or real(address))
    inside = site()
    outside = site(redirect_to=inside.url, on_request=lambda: answered.update(site=True))

    assert http_client.fetch(outside.url) is None
    assert (outside.requests, inside.requests) == (1, 0)


def test_internal_address_is_refused_before_any_connection(site, monkeypatch):
    """Внутренний адрес не получает даже попытки соединения, и недоступный внутренний адрес не тратит повторы сбора."""
    connects: list[object] = []
    real_connect = socket.socket.connect

    def connect(sock, address):
        connects.append(address)
        return real_connect(sock, address)

    monkeypatch.setattr(socket.socket, "connect", connect)

    assert http_client.fetch("http://169.254.169.254/latest/meta-data/") is None
    assert http_client.fetch(site().url) is None
    assert connects == []


def test_public_url_resolves_the_name_and_judges_every_address(monkeypatch):
    answers = {"site.example": [PUBLIC_IP], "inside.example": ["10.0.0.5"], "mixed.example": [PUBLIC_IP, "10.0.0.5"]}

    def resolve(host, port, *args, **kwargs):
        if host not in answers:
            raise socket.gaierror("no such name")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port)) for ip in answers[host]]

    monkeypatch.setattr(public_net.socket, "getaddrinfo", resolve)

    assert public_net.is_public_url("https://site.example/news") is True
    assert public_net.is_public_url("https://inside.example/news") is False
    assert public_net.is_public_url("https://mixed.example/news") is False
    assert public_net.is_public_url("https://unknown.example/news") is False
    for url in ("http://127.0.0.1:8000/api/health", "http://[bad", "ftp://site.example/feed", "file:///etc/passwd"):
        assert public_net.is_public_url(url) is False
    # Внутренним браузер сбора считает только разрешившееся имя: сбой DNS он сообщит своей ошибкой.
    names = ("inside.example", "mixed.example")
    assert [public_net.is_internal_url(f"https://{name}/news") for name in names] == [True, True]
    assert [public_net.is_internal_url(url) for url in ("https://site.example/news", "https://unknown.example/news",
                                                       "http://[bad")] == [False, False, False]


def test_browser_requests_into_the_internal_network_are_aborted(monkeypatch):
    monkeypatch.setattr(public_net, "is_public_url", lambda url, cache=None: "site.example" in url)
    done: list[tuple[str, str]] = []

    class Route:
        def __init__(self, url: str) -> None:
            self.request = type("Request", (), {"url": url})()

        def fallback(self) -> None:  # дальше запрос продолжит сам Playwright
            done.append(("go on", self.request.url))

        def abort(self, reason: str) -> None:
            done.append((reason, self.request.url))

    guard = public_net.request_guard()
    guard(Route("https://site.example/news"))
    guard(Route("http://10.0.0.5/admin"))
    guard(Route("data:image/png;base64,iVBORw0KGgo="))  # картинка внутри страницы: не сеть

    assert done == [("go on", "https://site.example/news"), ("blockedbyclient", "http://10.0.0.5/admin"),
                    ("go on", "data:image/png;base64,iVBORw0KGgo=")]


# Настоящий Chromium: обработчик запросов и проверку конечного адреса подделка вызова не проверит.
GUARD_CHILD = r"""
import json, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from oiltech_digest.ingestion import playwright_parser as pp, public_net

hits = {"inside": 0}


class Inside(BaseHTTPRequestHandler):
    def do_GET(self):
        hits["inside"] += 1
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(b"<html><body><p>secret of the internal network</p></body></html>")

    def log_message(self, *args):
        pass


PAGES = {
    "/news": lambda: f'<p>site page</p><img src="{inside}/pixel.png">',
    # Страница сама уходит после загрузки: на публичный адрес, который переадресует внутрь.
    "/later": lambda: ('<p>site page later</p>'
                       f'<script>setTimeout(function () {{ location = "{site}/moved"; }}, 300)</script>'),
    "/ws": lambda: f'<p>site page ws</p><script>new WebSocket("{inside.replace("http", "ws")}/ws")</script>',
    "/popup": lambda: f'<p>site page popup</p><script>window.open("{inside}/popup")</script>',
}


class Site(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/moved":
            self.send_response(302)
            self.send_header("Location", inside + "/secret")
            self.end_headers()
            return
        body = f"<!doctype html><html><body>{PAGES[self.path]()}</body></html>".encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


inside_server = ThreadingHTTPServer(("127.0.0.1", 0), Inside)
site_server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
for server in (inside_server, site_server):
    threading.Thread(target=server.serve_forever, daemon=True).start()
# Оба сервера на 127.0.0.1; публичным считается только адрес сайта, «внутренний» сервер зовётся по имени localhost.
inside = f"http://localhost:{inside_server.server_address[1]}"
site = f"http://127.0.0.1:{site_server.server_address[1]}"
public_net.is_public_url = lambda url, cache=None: url.startswith(site)
public_net.is_internal_url = lambda url: not url.startswith(site)

page = pp.fetch_rendered(site + "/news", timeout_ms=10000, settle_ms=1000)
inside_after_page = hits["inside"]
moved = pp.fetch_rendered(site + "/moved", timeout_ms=10000, settle_ms=0)
moved_status = pp.last_fetch_status()
later = pp.fetch_rendered(site + "/later", timeout_ms=10000, settle_ms=1500)
later_status = pp.last_fetch_status()
before_side = hits["inside"]
pp.fetch_rendered(site + "/ws", timeout_ms=10000, settle_ms=1000)
pp.fetch_rendered(site + "/popup", timeout_ms=10000, settle_ms=1000)
print(json.dumps({"page": (page or b"").decode(), "inside_after_page": inside_after_page,
                  "moved": (moved or b"").decode(), "moved_status": moved_status,
                  "later": (later or b"").decode(), "later_status": later_status,
                  "side_requests": hits["inside"] - before_side}), flush=True)
"""


def test_browser_does_not_load_the_internal_network_and_drops_a_page_it_was_redirected_to(chromium):  # noqa: F811
    child = subprocess.run([sys.executable, "-c", GUARD_CHILD], cwd=str(ROOT), capture_output=True, text=True,
                           env={**os.environ, "PROXY_URL": "", "PROXY_HOST_OVERRIDES": ""}, timeout=120)
    rows = [json.loads(line) for line in child.stdout.splitlines() if line.startswith("{")]
    assert rows, child.stderr[-2000:]
    result = rows[-1]

    assert "site page" in result["page"]
    assert result["inside_after_page"] == 0, "картинка из внутренней сети загрузилась"
    assert "secret" not in result["moved"] and result["moved_status"] == "error:internal_address"
    assert "secret" not in result["later"] and result["later_status"] == "error:internal_address"
    assert result["side_requests"] == 0, "WebSocket или всплывающее окно достучались до внутренней сети"


# Страница шлёт запросы без перерыва (свой сайт и «внутренняя сеть»), а проверка адреса идёт с задержкой, как
# разрешение имени на сервере: закрытие браузера застаёт запросы в обработке. Браузер, закрытый мимо контекста, с
# обработчиком, что сам продолжает запрос, оставлял их висеть до выхода из Playwright: asyncio писал трассу отменённой
# задачи и «pipe closed by peer». Во время закрытия запрос во внутреннюю сеть не уходит, закрытие не ждёт срока рендера.
FLOOD_CHILD = r"""
import io, json, logging, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from oiltech_digest.ingestion import playwright_parser as pp, public_net

hits = {"inside": 0}


class Inside(BaseHTTPRequestHandler):
    def do_GET(self):
        hits["inside"] += 1
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args):
        pass


class Site(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/ping"):
            time.sleep(0.05)
            body, kind = b"ok", "text/plain"
        else:
            script = ("let n = 0; setInterval(function () { for (let i = 0; i < %d; i++) "
                      "{ fetch('/ping?' + n++).catch(function () {}); } "
                      "fetch('%s/x?' + n++).catch(function () {}); }, %d)" % (BURST, inside, TICK_MS))
            body = f"<!doctype html><html><body><p>site page flood</p><script>{script}</script></body></html>".encode()
            kind = "text/html; charset=utf-8"
        try:
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.end_headers()
            self.wfile.write(body)
        except OSError:
            pass

    def log_message(self, *args):
        pass


class Keep(logging.Handler):
    def emit(self, record):
        records.append(record.getMessage()[:120])


BURST, TICK_MS, CHECK_SECONDS = 1, 10, 0.005
inside_server = ThreadingHTTPServer(("127.0.0.1", 0), Inside)
site_server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
for server in (inside_server, site_server):
    threading.Thread(target=server.serve_forever, daemon=True).start()
inside = f"http://localhost:{inside_server.server_address[1]}"
site = f"http://127.0.0.1:{site_server.server_address[1]}"


def slow_check(url, cache=None):
    time.sleep(CHECK_SECONDS)
    return url.startswith(site)


public_net.is_public_url = slow_check
public_net.is_internal_url = lambda url: not url.startswith(site)
records = []
asyncio_log = logging.getLogger("asyncio")
asyncio_log.addHandler(Keep(logging.WARNING))
asyncio_log.propagate = False
# Ошибку слушателя Playwright печатает в stderr («Error occurred in event listener» и трассу): копим всё.
real_stderr, sys.stderr = sys.stderr, io.StringIO()
pages, statuses, seconds = 0, [], []
for _ in range(3):
    started = time.monotonic()
    page = pp.fetch_rendered(site + "/flood", timeout_ms=10000, settle_ms=300)
    seconds.append(round(time.monotonic() - started, 1))
    statuses.append(pp.last_fetch_status())
    pages += bool(page and b"site page flood" in page)
printed, sys.stderr = sys.stderr.getvalue(), real_stderr
print(json.dumps({"pages": pages, "statuses": statuses, "seconds": seconds, "asyncio": records[:3],
                  "asyncio_count": len(records), "stderr": printed[:1500], "inside": hits["inside"]}), flush=True)
"""


def test_browser_under_a_flood_of_requests_closes_quietly_and_keeps_the_guard(chromium):  # noqa: F811
    child = subprocess.run([sys.executable, "-c", FLOOD_CHILD], cwd=str(ROOT), capture_output=True, text=True,
                           env={**os.environ, "PROXY_URL": "", "PROXY_HOST_OVERRIDES": ""}, timeout=300)
    rows = [json.loads(line) for line in child.stdout.splitlines() if line.startswith("{")]
    assert rows, child.stderr[-2000:]
    result = rows[-1]

    assert result["pages"] == 3, result
    assert result["inside"] == 0, "запрос во внутреннюю сеть прошёл под потоком"
    assert result["asyncio_count"] == 0, result["asyncio"]
    assert "Traceback" not in result["stderr"] and "Error occurred" not in result["stderr"], result["stderr"]
    # Срок рендера здесь 40 с: закрытие, что висит до него, тест ловит, а не принимает за успех.
    assert max(result["seconds"]) < 20, result["seconds"]


def test_guarded_browser_closes_its_context_first_and_a_failed_context_close_does_not_stop_it():
    calls: list[str] = []

    class Context:
        def __init__(self, fails: bool) -> None:
            self.fails = fails

        def close(self) -> None:
            calls.append("context")
            if self.fails:
                raise RuntimeError("браузер снят по сроку")

    class Browser:
        def close(self) -> None:
            calls.append("browser")

    public_net.close_guarded(Browser(), Context(fails=False))
    public_net.close_guarded(Browser(), Context(fails=True))
    public_net.close_guarded(Browser(), None)  # контекст не успел создаться

    assert calls == ["context", "browser", "context", "browser", "browser"]
