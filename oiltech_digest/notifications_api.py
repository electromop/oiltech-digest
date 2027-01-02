"""Точки колокольчика: список человека, «просмотрено», «убрать» и «вернуть». Каждая отвечает одинаково, числом и строками.

Человек видит и меняет только свои строки: учётка берётся из сессии, номера строк из тела запроса."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field

from oiltech_digest import notifications
from oiltech_digest.api_access import require_user, require_user_polling
from oiltech_digest.db import connection
from oiltech_digest.db import notifications_store as store

router = APIRouter(prefix="/api/notifications")


class Chosen(BaseModel):
    ids: list[Annotated[int, Field(ge=1, lt=2**63)]] = Field(max_length=100)


def _answer(response: Response, user: dict[str, Any]) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    return {"ok": True, **notifications.listing(user)}


def _act(action, payload: Chosen, response: Response, user: dict[str, Any]) -> dict[str, Any]:
    with connection.get_connection() as conn:
        action(conn, int(user["id"]), payload.ids)
        conn.commit()
    return _answer(response, user)


@router.get("")
def my_notifications(response: Response, user: dict[str, Any] = Depends(require_user_polling)) -> dict[str, Any]:
    return _answer(response, user)


@router.post("/seen")
def see_notifications(payload: Chosen, response: Response, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    """Список посмотрели и закрыли: номера показанных строк. Пришедшее, пока он был открыт, остаётся новым."""
    return _act(store.see, payload, response, user)


@router.post("/remove")
def remove_notifications(payload: Chosen, response: Response,
                         user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    return _act(store.remove, payload, response, user)


@router.post("/restore")
def restore_notifications(payload: Chosen, response: Response,
                          user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    return _act(store.restore, payload, response, user)
