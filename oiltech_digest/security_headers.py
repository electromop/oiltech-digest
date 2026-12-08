"""Заголовки безопасности на каждом ответе платформы: сайт, кабинет, API, статика.

Встраивать платформу в рамку можно только самой платформе и веб-версии Telegram (кабинет там открывается во фрейме):
frame-ancestors в политике источников. X-Frame-Options не ставится: он не умеет разрешить одну чужую страницу, а с ним
веб-версия Telegram кабинет не покажет. Скрипты только со своего домена (и библиотека мини-приложений Telegram своей
копией), подключения только к своему API; картинки публикаций приходят с сайтов издателей (https), предпросмотр PDF во
фрейме по адресу blob:. Строгий HTTPS год, без угадывания типа файла, ссылка уходит наружу без пути."""

from __future__ import annotations

from typing import Any, Awaitable, Callable

TELEGRAM_WEB = "https://web.telegram.org"

CONTENT_SECURITY_POLICY = "; ".join([
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob: https:",
    "font-src 'self' data:",
    "connect-src 'self'",
    "frame-src 'self' blob:",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    f"frame-ancestors 'self' {TELEGRAM_WEB}",
])

HEADERS: dict[str, str] = {
    "Content-Security-Policy": CONTENT_SECURITY_POLICY,
    "Strict-Transport-Security": "max-age=31536000",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
}
_ENCODED = [(name.lower().encode("latin-1"), value.encode("latin-1")) for name, value in HEADERS.items()]

Scope = dict[str, Any]
Message = dict[str, Any]


class SecurityHeaders:
    """ASGI-слой: добавляет заголовки к началу каждого HTTP-ответа, если ответ не поставил свои."""

    def __init__(self, app: Callable[[Scope, Callable, Callable], Awaitable[None]]) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Callable, send: Callable[[Message], Awaitable[None]]) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers") or [])
                present = {name.lower() for name, _ in headers}
                headers.extend((name, value) for name, value in _ENCODED if name not in present)
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, with_headers)
