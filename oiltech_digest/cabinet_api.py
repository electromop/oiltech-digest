"""Точки кабинета: вход из Telegram по подписи, связка с учёткой, выход, отвязка.

Пути под /api/auth/: у них предел тела входа (64 КБ) в Caddy и в приложении (request_guard). Ответ входа тот же, что у
сайта (session_info.payload), и в нём токен кабинета: мини-приложение держит его только в памяти и шлёт в заголовке
«Authorization: Bearer …»; куку вход из Telegram не ставит."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field

from oiltech_digest import auth_limits, cabinet_auth, session_info
from oiltech_digest.api_access import bearer_token, require_admin, require_user
from oiltech_digest.db import repository, telegram_links_store

router = APIRouter()


class TelegramLogin(BaseModel):
    init_data: str = Field(default="", max_length=8192)


class TelegramLink(TelegramLogin):
    email: str = Field(max_length=320)
    password: str = Field(max_length=1024)


class TelegramAdmit(TelegramLink):
    code: str = Field(max_length=32)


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


@router.post("/api/auth/telegram/link")
def telegram_link(payload: TelegramLink, request: Request) -> dict[str, Any]:
    """Связка номера Telegram с учёткой почтой и паролем; учётке без допуска «нужен код допуска»."""
    try:
        return _answer(cabinet_auth.link(payload.init_data, payload.email, payload.password, _client_ip(request)))
    except cabinet_auth.Denied as exc:
        raise _http(exc) from None


@router.post("/api/auth/telegram/admit")
def telegram_admit(payload: TelegramAdmit, request: Request) -> dict[str, Any]:
    """Шаг кода допуска при связке: допуск, связка и вход."""
    try:
        return _answer(cabinet_auth.link(payload.init_data, payload.email, payload.password, _client_ip(request),
                                         code=payload.code))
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
