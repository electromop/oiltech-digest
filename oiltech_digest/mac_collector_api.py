"""HTTP API сбора с Mac: запросы программы (по её ключу) и блок «Сбор с Mac» экрана «Источники» (только учёткам из
MAC_COLLECTOR_USER_IDS: остальным, и другим администраторам, отказ). Логика в mac_collector.py, роутер подключает api.py."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field

from oiltech_digest import mac_collector, request_guard
from oiltech_digest.api_access import require_mac_collector
from oiltech_digest.db import mac_collector_store

router = APIRouter()
# base64 длиннее страницы на треть.
_BODY_CHARS = mac_collector.MAX_PAGE_BYTES * 4 // 3 + 4


@contextmanager
def _refusals() -> Iterator[None]:
    try:
        yield
    except mac_collector.Refused as exc:
        raise HTTPException(status_code=exc.status, detail=exc.reason) from None


def program(authorization: str | None = Header(default=None),
            x_app_version: str | None = Header(default=None, max_length=40, pattern=request_guard.STORABLE)
            ) -> dict[str, Any]:
    """Программа с действующим ключом; остальным 401."""
    with _refusals():
        return mac_collector.owner_of(authorization, x_app_version)


class PlanRequest(BaseModel):
    manual: bool = False


class PageBrought(BaseModel):
    pass_id: int = Field(ge=1)
    source_id: int = Field(ge=1)
    status: int | None = Field(None, ge=100, le=599)
    final_url: str | None = Field(None, max_length=mac_collector.MAX_URL_CHARS, pattern=request_guard.STORABLE)
    body_b64: str | None = Field(None, max_length=_BODY_CHARS)


class ArticleBrought(PageBrought):
    url: str = Field(min_length=1, max_length=mac_collector.MAX_URL_CHARS, pattern=request_guard.STORABLE)


class PassRequest(BaseModel):
    pass_id: int = Field(ge=1)


@router.post("/api/mac-collector/plan")
def plan(payload: PlanRequest, key: dict[str, Any] = Depends(program)) -> dict[str, Any]:
    return jsonable_encoder(mac_collector.plan(key, manual=payload.manual))


@router.post("/api/mac-collector/listing")
def listing(payload: PageBrought, key: dict[str, Any] = Depends(program)) -> dict[str, Any]:
    with _refusals():
        got = mac_collector.page(payload.status, payload.final_url, payload.body_b64)
        return mac_collector.listing(key, payload.pass_id, payload.source_id, got)


@router.post("/api/mac-collector/article")
def article(payload: ArticleBrought, key: dict[str, Any] = Depends(program)) -> dict[str, Any]:
    with _refusals():
        got = mac_collector.page(payload.status, payload.final_url, payload.body_b64)
        return mac_collector.article(key, payload.pass_id, payload.source_id, payload.url, got)


@router.post("/api/mac-collector/finish")
def finish(payload: PassRequest, key: dict[str, Any] = Depends(program)) -> dict[str, Any]:
    with _refusals():
        return jsonable_encoder(mac_collector.finish(key, payload.pass_id))


@router.get("/api/mac-collector/status")
def status(key: dict[str, Any] = Depends(program)) -> dict[str, Any]:
    return jsonable_encoder(mac_collector.status(key))


# --- экран «Источники» --------------------------------------------------------------------------


@router.get("/api/mac-collector/overview")
def overview(user: dict[str, Any] = Depends(require_mac_collector)) -> dict[str, Any]:
    return jsonable_encoder(mac_collector.overview())


@router.post("/api/mac-collector/key")
def issue_key(user: dict[str, Any] = Depends(require_mac_collector)) -> dict[str, Any]:
    """Новый ключ программы: показывается один раз, прежний сразу перестаёт действовать."""
    return {"key": mac_collector.issue_key(int(user["id"]))}


@router.delete("/api/mac-collector/key")
def revoke_key(user: dict[str, Any] = Depends(require_mac_collector)) -> dict[str, Any]:
    if not mac_collector_store.revoke_key():
        raise HTTPException(status_code=409, detail="Действующего ключа нет")
    return {"ok": True}


class PauseRequest(BaseModel):
    paused: bool


@router.put("/api/mac-collector/paused")
def pause(payload: PauseRequest, user: dict[str, Any] = Depends(require_mac_collector)) -> dict[str, Any]:
    if not mac_collector_store.set_paused(payload.paused):
        raise HTTPException(status_code=409, detail="Сначала выдайте ключ")
    return {"ok": True}
