"""Проверка программы «Добор новостей» без платформы и без настоящих сайтов: подставные сервер и сайт на этом Mac.

    sh build.sh /tmp/collector trial && python3 check.py "/tmp/collector/Добор новостей.app"

Сборка пробная: обычная адрес платформы из окружения не берёт. Тестам сервера программа не видна (они идут и не на Mac), поэтому её поведение проверяет этот скрипт: после правки
программы собрать её (build.sh) и запустить его. Только стандартная библиотека."""

from __future__ import annotations

import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time

KEY = "mac_" + "k" * 43


class Server:
    """Подставной сервер: отвечает функцией и помнит запросы."""

    def __init__(self, answer):
        self.seen = []
        seen = self.seen

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.reply(None)

            def do_POST(self):
                self.reply(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))

            def reply(self, payload):
                seen.append({"path": self.path, "payload": payload, "headers": dict(self.headers), "at": time.monotonic()})
                status, body, headers = answer(self.path, payload)
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.http.server_port
        threading.Thread(target=self.http.serve_forever, daemon=True).start()


def scenario(app, feeds, pages, *, wanted=(), article_stop=False, broken=(), due=True, code=200, vpn="1", pause=0.0,
             stop_after=None):
    """Один запуск тихого прохода: что увидела платформа, что увидел сайт, строка журнала и код выхода. `feeds`: номер,
    сайт и путь ленты; `pages`: ответы сайта; `wanted`: какие статьи попросит платформа; `broken`: на что она упадёт;
    `stop_after`: через сколько секунд систему попросят её снять."""
    site = Server(lambda path, _: pages.get(path, (404, b"no", {})))

    def plan():
        ready = [{"id": i, "name": f"Лента {i}", "host": host, "url": f"http://{host}:{site.port}{path}"}
                 for i, host, path in feeds]
        return {"due": due, "reason": None if due else "Все ленты уже собраны", "pass_id": 7 if due else None,
                "next_at": None if due else "2026-12-31T10:00:00+00:00", "user_agent": "OilTechDigest/1.0",
                "pause_seconds": pause, "sources": ready if due else []}

    def listing(payload):
        refused = payload.get("status") in (403, None)
        asked = [{"url": f"https://site.example{path}", "fetch": f"http://127.0.0.1:{site.port}{path}"} for path in wanted]
        return {"stop": refused, "trouble": "сайт отказал" if refused else None, "articles": [] if refused else asked}

    def article(payload):
        new = {"title": "Новость", "url": payload["url"], "source": "Лента 1", "published_at": None,
               "collected_at": "2026-12-30T10:00:00+00:00", "state": "waiting"}
        return {"outcome": "fetch_failed" if article_stop else "added", "stop": article_stop,
                "article": None if article_stop else new}

    def answer(path, payload):
        if code != 200:
            return code, json.dumps({"detail": "Ключ не подходит или отозван"}).encode(), {}
        name = path.rsplit("/", 1)[-1]
        if name in broken:
            return 503, b"upstream is down", {}
        refusals = sum(pages.get(path, (404,))[0] == 403 for _, _, path in feeds)
        body = {"plan": plan, "listing": lambda: listing(payload), "article": lambda: article(payload),
                "finish": lambda: {"added": len(wanted), "feeds": len(feeds), "failed": refusals}}[name]()
        return 200, json.dumps(body).encode(), {"Content-Type": "application/json"}

    platform = Server(answer)
    with tempfile.TemporaryDirectory() as folder:
        log = Path(folder) / "log"
        settings = {"COLLECTOR_PLATFORM": f"http://127.0.0.1:{platform.port}", "COLLECTOR_KEY": KEY, "COLLECTOR_VPN": vpn,
                    "COLLECTOR_LOG": str(log)}
        running = subprocess.Popen([f"{app}/Contents/MacOS/collector", "--auto"], stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, env={**os.environ, **settings})
        if stop_after is not None:
            time.sleep(stop_after)
            running.terminate()
        code_of_exit = running.wait(timeout=60)
        text = log.read_text(encoding="utf-8") if log.exists() else ""
    day, _, rest = text.strip().partition(" ")
    clock, _, line = rest.partition(" ")
    assert not text or (len(day), len(clock)) == (10, 5), f"в журнале нет даты: {text!r}"
    return platform.seen, site.seen, line, code_of_exit


def page(text):
    return 200, f"<html>{text} 中国 новость</html>".encode(), {"Content-Type": "text/html"}


def main(app):
    here, checks = "127.0.0.1", []

    def check(name, fine):
        checks.append(bool(fine))
        print("верно " if fine else "ОШИБКА", name)

    def paths(seen):
        return [one["path"].rsplit("/", 1)[-1] for one in seen]

    calls, seen, log, code = scenario(app, [(1, here, "/a")], {"/a": page("лента"), "/one": page("раз"), "/two": page("два")},
                                      wanted=("/one", "/two"), pause=0.4)
    brought = [base64.b64decode(call["payload"]["body_b64"]) for call in calls[1:4]]
    check("обычный проход: план, лента, две статьи, конец",
          paths(calls) == ["plan", "listing", "article", "article", "finish"] and code == 0)
    check("страницы доходят до платформы байт в байт", brought == [page(text)[1] for text in ("лента", "раз", "два")])
    check("платформа видит адрес статьи, а открывается адрес данных", calls[2]["payload"]["url"] == "https://site.example/one")
    check("ключ и версия в каждом запросе",
          all(c["headers"]["Authorization"] == f"Bearer {KEY}" and c["headers"].get("X-App-Version") for c in calls))
    check("сайт видит честное имя, язык и ни одной куки",
          all(s["headers"]["User-Agent"] == "OilTechDigest/1.0" and s["headers"].get("Accept-Language")
              and "Cookie" not in s["headers"] for s in seen))
    check("сайту ключ не уходит", not any("Authorization" in s["headers"] for s in seen))
    check("между страницами сайта пауза", all(b["at"] - a["at"] >= 0.35 for a, b in zip(seen, seen[1:])))
    check("итог в журнале", log == "2 новые статьи, лент 1")

    calls, seen, log, code = scenario(app, [(1, here, "/a"), (2, here, "/b"), (3, "localhost", "/c")],
                                      {"/a": (403, b"blocked", {}), "/b": page("б"), "/c": page("в")})
    check("сайт отказал: вторая его лента не открывается, чужая открывается", paths(seen) == ["a", "c"])
    check("отказ передан как есть", calls[1]["payload"]["status"] == 403 and paths(calls)[-1] == "finish")
    check("отказ виден в журнале", log == "0 новых статей, лент 3, не открылось 1")

    calls, seen, log, code = scenario(app, [(1, here, "/a"), (2, here, "/b")],
                                      {"/a": page("лента"), "/b": page("б"), "/one": (429, b"", {})},
                                      wanted=("/one", "/two"), article_stop=True)
    check("сайт отказал на статье: дальше его страницы не открываются", paths(seen) == ["a", "one"])

    calls, seen, log, code = scenario(app, [(1, here, "/a"), (2, here, "/b")],
                                      {"/a": page("лента"), "/b": page("б"), "/one": page("раз")}, wanted=("/one",),
                                      broken=("article",))
    check("платформа упала посреди сбора: проход закрыт, дальше сайты не открываются",
          paths(calls) == ["plan", "listing", "article", "finish"] and paths(seen) == ["a", "one"] and code == 1)
    check("в журнале причина", log == "не получилось: Платформа ответила кодом 503")

    calls, seen, log, code = scenario(app, [(1, here, "/a"), (2, here, "/b")], {"/a": page("лента"), "/b": page("б")},
                                      pause=5.0, stop_after=2.0)
    check("сняли посреди сбора: проход закрыт", paths(calls) == ["plan", "listing", "finish"] and paths(seen) == ["a"])

    calls, seen, log, code = scenario(app, [(1, here, "/a")], {"/a": (302, b"", {"Location": "http://10.0.0.1/admin"})})
    check("переадресация в домашнюю сеть не выполняется", calls[1]["payload"]["status"] == 302)

    other = Server(lambda path, _: page("чужой сайт"))
    calls, seen, log, code = scenario(app, [(1, here, "/a")], {"/a": (302, b"", {"Location": f"http://localhost:{other.port}/x"})})
    check("переадресация на чужой сайт не выполняется", calls[1]["payload"]["status"] == 302 and other.seen == [])

    calls, seen, log, code = scenario(app, [(1, here, "/a")], {"/a": (302, b"", {"Location": "/b"}), "/b": page("лента")})
    check("переадресация внутри сайта выполняется", calls[1]["payload"]["status"] == 200 and paths(seen) == ["a", "b"])

    calls, seen, log, code = scenario(app, [(1, here, "/a")], {"/a": (200, b"x" * 1_500_000, {})})
    sent = calls[1]["payload"]
    check("слишком большая страница не отправляется", sent.get("body_b64") is None and sent["status"] == 200)

    calls, seen, log, code = scenario(app, [(1, here, "/a")], {}, due=False)
    check("рано: сайты не открываются, журнал молчит", seen == [] and len(calls) == 1 and log == "")

    calls, seen, log, code = scenario(app, [(1, here, "/a")], {}, vpn="0")
    check("VPN выключен: ни одного запроса", calls == [] and seen == [] and "VPN выключен" in log)

    calls, seen, log, code = scenario(app, [(1, here, "/a")], {}, code=401)
    check("ключ отозван: причина в журнале, сайты не открываются", seen == [] and code == 1 and "Ключ не подходит" in log)
    return 0 if all(checks) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
