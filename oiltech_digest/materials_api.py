"""Точки раздела «Материалы», одного для сайта и Telegram: форма материала и список с местом каждого на пути."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException

from oiltech_digest import cabinet_materials, colleague_materials, interest
from oiltech_digest.api_access import require_user

router = APIRouter()


@router.post("/api/materials")
async def submit_material(request: Request, user: dict[str, Any] = Depends(require_user),
                          x_oiltech_place: str | None = Header(default=None)) -> dict[str, Any]:
    """Материал из кабинета: поля формы material (JSON), file и client_key. Форму точка читает сама, после проверки
    входа: с параметрами File и Form FastAPI прочитал бы тело до 32 МБ раньше зависимостей, и без входа тоже."""
    try:
        form = await request.form(max_files=1, max_fields=5)
    except StarletteHTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 - битая форма или обрыв загрузки: 400
        raise HTTPException(status_code=400, detail="Не удалось прочитать форму материала") from exc
    try:
        try:
            material = json.loads(str(form.get("material") or ""))
        except ValueError:
            raise HTTPException(status_code=400, detail="material: не JSON") from None
        if not isinstance(material, dict):
            raise HTTPException(status_code=400, detail="material: ожидается объект")
        upload = form.get("file")
        file = None
        if isinstance(upload, UploadFile) and (upload.filename or upload.size):
            file = (upload.filename or "", await upload.read())
        client_key = str(form.get("client_key") or "").strip() or None
    finally:
        await form.close()
    try:
        row, created = cabinet_materials.submit(user, material, file=file, client_key=client_key)
    except colleague_materials.InvalidMaterial as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except cabinet_materials.TooMany as exc:
        raise HTTPException(status_code=429, detail=exc.detail, headers={"Retry-After": str(exc.retry_after)}) from None
    if created:
        interest.record(int(user["id"]), "material_sent", interest.place_of(user, x_oiltech_place),
                        signal_id=row.get("signal_id"))
    return {"ok": True, "created": created, "material": colleague_materials.brief(row)}


@router.get("/api/materials")
def moved_list() -> None:
    """Раздел «Материалы», открытый на сайте до 30.12, просит список здесь; убрать следующим выкатом."""
    raise HTTPException(status_code=410, detail="Раздел обновился. Перезагрузите страницу")


@router.get("/api/materials/mine")
def my_materials(
    scope: str = Query("mine", pattern="^(mine|all)$"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    """Свои материалы с местом на пути «прислан, «Отбор», балл, выпуск»; scope=all (все материалы) только
    администратору (решение владельца 30.12)."""
    if scope == "all" and (user.get("role") or "user") != "admin":
        raise HTTPException(status_code=403, detail="Все материалы видит только администратор")
    rows, total = cabinet_materials.materials(int(user["id"]), everyone=scope == "all", limit=limit, offset=offset)
    return {"ok": True, "materials": rows, "total": total,
            "verdicts": [{"value": value, "label": label} for value, _short, label in colleague_materials.VERDICTS]}
