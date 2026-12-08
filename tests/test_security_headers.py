"""Заголовки безопасности на каждом ответе: встраивать в рамку можно только самой платформе и веб-версии Telegram,
строгий HTTPS, без угадывания типа, политика источников скриптов."""

from fastapi.testclient import TestClient

from oiltech_digest import api, security_headers


def _headers(response):
    return {name.lower(): value for name, value in response.headers.items()}


def test_every_answer_carries_the_security_headers():
    client = TestClient(api.app)
    for response in (client.get("/api/auth/options"), client.get("/api/auth/me"),
                     client.post("/api/auth/login", content=b"x" * 70_000,
                                 headers={"Content-Type": "application/json"})):
        headers = _headers(response)
        assert headers["content-security-policy"] == security_headers.CONTENT_SECURITY_POLICY, response.status_code
        assert headers["strict-transport-security"] == "max-age=31536000"
        assert headers["x-content-type-options"] == "nosniff"
        assert headers["referrer-policy"] == "strict-origin-when-cross-origin"
        assert "x-frame-options" not in headers


def test_policy_lets_only_the_platform_and_telegram_web_frame_it_and_scripts_only_from_itself():
    policy = dict(part.split(" ", 1) for part in security_headers.CONTENT_SECURITY_POLICY.split("; "))
    assert policy["frame-ancestors"] == "'self' https://web.telegram.org"
    assert policy["script-src"] == "'self'"
    assert policy["connect-src"] == "'self'"
    assert policy["object-src"] == "'none'"
    assert "unsafe-eval" not in security_headers.CONTENT_SECURITY_POLICY


def test_refusal_before_the_database_carries_them_too():
    # Неверный вид ссылки отказывается до базы: тест не трогает никакую базу.
    response = TestClient(api.app).get("/api/downloads/short")
    assert response.status_code == 404
    assert _headers(response)["x-content-type-options"] == "nosniff"
