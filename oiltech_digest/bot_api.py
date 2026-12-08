"""Точки ядра для бота кабинета на внешнем узле (токен воркера, как у бота материалов): кто этот номер Telegram и
открытые поля карточки для сообщения в Telegram.

Бот живёт на NL: с ядра Telegram недоступен, а токен бота только там. В ответах только то, что можно показать в
Telegram: открытые поля карточки и числа; почты, текстов обратной связи и чужих оценок нет."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query

from oiltech_digest import cabinet_share
from oiltech_digest.api_access import external_worker_refusal
from oiltech_digest.db import profile_store, telegram_links_store

router = APIRouter()


def require_worker(authorization: str | None = Header(default=None)) -> None:
    refusal = external_worker_refusal(authorization)
    if refusal is not None:
        raise HTTPException(status_code=refusal[0], detail=refusal[1])


def linked_person(tg_user_id: int) -> dict[str, Any] | None:
    """Допущенная учётка связанного номера: номер и имя для сообщений (без почты); иначе None."""
    user = telegram_links_store.user_of_telegram(tg_user_id)
    if user is None or user.get("admitted_at") is None:
        return None
    return {"user_id": int(user["id"]), "name": profile_store.public_name(user.get("display_name")),
            "role": user.get("role") or "user"}


@router.get("/api/external-worker/cabinet/person")
def person(tg_user_id: int = Query(..., gt=0), _: None = Depends(require_worker)) -> dict[str, Any]:
    """Связан ли номер Telegram с допущенной учёткой: бот отвечает в личке только связанным."""
    found = linked_person(tg_user_id)
    return {"ok": True, "linked": found is not None, "person": found}


@router.get("/api/external-worker/cabinet/card")
def shared_card(tg_user_id: int = Query(..., gt=0), signal_id: int = Query(..., gt=0),
                _: None = Depends(require_worker)) -> dict[str, Any]:
    """Открытые поля карточки для «Отправить коллеге»: только связанному номеру и только видимой в витрине карточки."""
    if linked_person(tg_user_id) is None:
        raise HTTPException(status_code=404, detail="Номер Telegram не связан с учёткой")
    card = cabinet_share.open_fields(signal_id)
    if card is None:
        raise HTTPException(status_code=404, detail="Карточки нет в витринах")
    return {"ok": True, "card": card}
