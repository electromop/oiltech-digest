"""Точки учётки человека (имя, общество, тема, связка с Telegram) и списка обществ (ведёт администратор)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from oiltech_digest.api_access import require_admin, require_user
from oiltech_digest.db import profile_store

router = APIRouter()


class ProfilePatch(BaseModel):
    display_name: str | None = Field(default=None, max_length=500)
    society_id: int | None = None
    theme: str | None = Field(default=None, max_length=20)
    timezone: str | None = Field(default=None, max_length=200)


class SocietyIn(BaseModel):
    name: str = Field(max_length=500)


@router.get("/api/profile")
def get_profile(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    """Своя учётка и список обществ для выбора."""
    return {"ok": True, "profile": profile_store.profile(int(user["id"])),
            "societies": [{"id": row["id"], "name": row["name"]} for row in profile_store.societies()]}


@router.put("/api/profile")
def update_profile(payload: ProfilePatch, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    """Правка своей учётки: только переданные поля; роль и почта здесь не меняются."""
    try:
        updated = profile_store.update_profile(int(user["id"]), payload.model_dump(exclude_unset=True))
    except profile_store.InvalidProfile as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return {"ok": True, "profile": updated}


@router.get("/api/societies")
def list_societies(_: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """Справочник обществ с числом людей: экран администратора. Участнику для выбора хватает /api/profile."""
    return {"ok": True, "societies": profile_store.societies()}


@router.post("/api/societies")
def create_society(payload: SocietyIn, user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    try:
        return {"ok": True, "society": profile_store.create_society(payload.name, created_by=int(user["id"]))}
    except profile_store.InvalidProfile as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except profile_store.SocietyExists as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


@router.patch("/api/societies/{society_id}")
def rename_society(society_id: int, payload: SocietyIn, _: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    try:
        society = profile_store.rename_society(society_id, payload.name)
    except profile_store.InvalidProfile as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except profile_store.SocietyExists as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    if society is None:
        raise HTTPException(status_code=404, detail="Общества нет")
    return {"ok": True, "society": society}


@router.delete("/api/societies/{society_id}")
def delete_society(society_id: int, _: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    if not profile_store.delete_society(society_id):
        raise HTTPException(status_code=404, detail="Общества нет")
    return {"ok": True}
