"""Точки выпусков кабинета и одноразовых ссылок скачивания."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from oiltech_digest import downloads, interest
from oiltech_digest.api_access import optional_user, require_user

router = APIRouter()
_TOKEN = re.compile(r"[A-Za-z0-9_-]{20,100}")


class DownloadRequest(BaseModel):
    kind: str = Field(max_length=40)
    ref: str = Field(max_length=40)


@router.get("/api/cabinet/issues")
def closed_issues(_: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    """Выпуски закрытых месяцев для вкладки «Выпуски»."""
    return {"ok": True, "issues": downloads.closed_issues()}


@router.post("/api/downloads")
def create_download(payload: DownloadRequest, user: dict[str, Any] = Depends(require_user),
                    x_oiltech_place: str | None = Header(default=None)) -> dict[str, Any]:
    """Одноразовая ссылка на файл для этого человека: 5 минут, один раз."""
    try:
        link = downloads.create(user, payload.kind, payload.ref)
    except downloads.NotFound:
        raise HTTPException(status_code=404, detail="Файла нет") from None
    except downloads.TooMany as exc:
        raise HTTPException(status_code=429, detail="Слишком много скачиваний за час, повторите позже",
                            headers={"Retry-After": str(exc.retry_after)}) from None
    interest.record(int(user["id"]), "file_download", interest.place_of(user, x_oiltech_place))
    return {"ok": True, **link}


@router.get("/api/downloads/{token}", response_model=None)
def download(token: str, viewer: dict[str, Any] | None = Depends(optional_user)) -> Response:
    """Файл по одноразовой ссылке: без входа (системное окно Telegram заголовок не передаёт), со входом только своему."""
    if not _TOKEN.fullmatch(token):
        raise HTTPException(status_code=404, detail="Ссылки нет")
    try:
        owner, kind, ref = downloads.claim(token, int(viewer["id"]) if viewer else None)
    except downloads.Refused as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from None
    try:
        file = downloads.build(kind, ref, owner)
    except RuntimeError as exc:
        downloads.release(token)
        raise HTTPException(status_code=503, detail=str(exc)) from None
    except downloads.NotFound:
        raise HTTPException(status_code=404, detail="Файла нет") from None
    ascii_name = re.sub(r"[^A-Za-z0-9._-]", "_", file.name)
    return Response(content=file.content, media_type=file.media_type, headers={
        "Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(file.name)}",
        "Access-Control-Allow-Origin": downloads.TELEGRAM_WEB,
        "Cache-Control": "no-store",
    })
