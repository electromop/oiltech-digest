"""Точки кабинета: вход из Telegram по подписи, код связки для вошедшей сессии, связка кодом, выход, отвязка.

Пути под /api/auth/: у них предел тела входа (64 КБ) в Caddy и в приложении (request_guard). Ответ входа тот же, что у
сайта (session_info.payload), и в нём токен кабинета: мини-приложение держит его только в памяти и шлёт в заголовке
«Authorization: Bearer …»; куку вход из Telegram не ставит. Пароль в Telegram не вводится: связку начинает вошедшая
сессия платформы кодом (cabinet_auth)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field

from oiltech_digest import auth_limits, cabinet_auth, config, session_info
from oiltech_digest.api_access import bearer_token, require_admin, require_user
from oiltech_digest.db import repository, telegram_links_store

router = APIRouter()


class TelegramLogin(BaseModel):
    init_data: str = Field(default="", max_length=8192)


class TelegramLink(TelegramLogin):
    code: str = Field(default="", max_length=32)
    # Без подтверждения сервер только называет учётку кода и Telegram; связывает ответ «Да» на экране кабинета.
    confirm: bool = False


def _client_ip(request: Request) -> str | None:
    return auth_limits.client_address(request.client.host if request.client else None)


def _http(exc: cabinet_auth.Denied) -> HTTPException:
    headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
    return HTTPException(status_code=exc.status, detail=exc.detail, headers=headers)


def _answer(result: dict[str, Any]) -> dict[str, Any]:
    if not result.get("token"):
        return result
    return {**session_info.payload(result["user"]), "token": result["token"], "expires_in": result["expires_in"],
            "start_param": result.get("start_param")}


@router.post("/api/auth/telegram")
def telegram_login(payload: TelegramLogin, request: Request) -> dict[str, Any]:
    """Вход по подписи Telegram: токен кабинета или «нужна связка» (link_required)."""
    try:
        return _answer(cabinet_auth.login(payload.init_data, _client_ip(request)))
    except cabinet_auth.Denied as exc:
        raise _http(exc) from None


class LinkCodeRequest(BaseModel):
    # Пароль ещё раз, если вход на сайт был давно (ответ 428).
    password: str = Field(default="", max_length=256)


@router.post("/api/auth/telegram/link-code")
def telegram_link_code(
    request: Request,
    payload: LinkCodeRequest | None = None,
    user: dict[str, Any] = Depends(require_user),
    session_token: str | None = Cookie(default=None, alias=config.AUTH_COOKIE_NAME),
) -> dict[str, Any]:
    """Одноразовый код связки Telegram для вошедшей учётки: код, ссылка в Telegram и срок. Уже связана: 409. Вход на
    сайт давний: сначала пароль ещё раз (428)."""
    try:
        return cabinet_auth.issue_code(user, session_token=session_token,
                                       password=payload.password if payload else "", ip=_client_ip(request))
    except cabinet_auth.Denied as exc:
        raise _http(exc) from None


@router.post("/api/auth/telegram/link")
def telegram_link(payload: TelegramLink, request: Request) -> dict[str, Any]:
    """Связка номера Telegram с учёткой кодом из «Профиля» (введён руками или пришёл в параметре запуска): сначала с какой
    учёткой будет связка, после подтверждения связка и вход."""
    try:
        return _answer(cabinet_auth.link(payload.init_data, payload.code, _client_ip(request), confirm=payload.confirm))
    except cabinet_auth.Denied as exc:
        raise _http(exc) from None


@router.post("/api/auth/telegram/logout")
def telegram_logout(authorization: str | None = Header(default=None)) -> dict[str, Any]:
    """Выход из кабинета: сессия кабинета из заголовка закрывается."""
    token = bearer_token(authorization)
    if token:
        telegram_links_store.close_cabinet_session(token)
    return {"ok": True}


@router.delete("/api/auth/telegram")
def telegram_unlink_self(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    """Отвязать свой Telegram: связка и все сессии кабинета закрываются, сессии сайта остаются."""
    return {"ok": True, "unlinked": telegram_links_store.unlink(int(user["id"]))}


@router.delete("/api/users/{user_id}/telegram")
def telegram_unlink_user(user_id: int, _: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """Администратор отвязывает Telegram любой учётки (потерянный телефон)."""
    if repository.get_user_by_id(user_id) is None:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    return {"ok": True, "unlinked": telegram_links_store.unlink(user_id)}
