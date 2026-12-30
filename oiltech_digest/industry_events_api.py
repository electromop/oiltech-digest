"""Точки раздела «Конференции»: список видят все вошедшие, ведёт его администратор; отметка «Я собираюсь» и файлы своих
мероприятий у каждой учётки свои."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from oiltech_digest import industry_event_files, industry_event_linker, industry_event_places, industry_events
from oiltech_digest.api_access import require_admin, require_user
from oiltech_digest.db import industry_event_signals, industry_event_store as store

router = APIRouter(prefix="/api/industry-events")
_NO_EVENT = "Мероприятия нет"


class EventIn(BaseModel):
    """Поля формы. Проверяет их industry_events.clean: отказ нужен словами, а не кодом поля."""

    name: str = Field(default="", max_length=2000)
    short: str | None = Field(default=None, max_length=2000)
    series: str | None = Field(default=None, max_length=2000)
    starts_on: str | None = Field(default=None, max_length=40)
    ends_on: str | None = Field(default=None, max_length=40)
    month: str | None = Field(default=None, max_length=40)
    city: str | None = Field(default=None, max_length=2000)
    country: str | None = Field(default=None, max_length=2000)
    venue: str | None = Field(default=None, max_length=2000)
    organizer: str | None = Field(default=None, max_length=2000)
    theme: str | None = Field(default=None, max_length=2000)
    site: str | None = Field(default=None, max_length=5000)
    register_url: str | None = Field(default=None, max_length=5000, alias="register")
    note: str | None = Field(default=None, max_length=5000)
    checked_on: str | None = Field(default=None, max_length=40)
    variants: list[str] = Field(default_factory=list, max_length=200)


def _shown(row: dict[str, Any], *, admin: bool, counts: dict[str, int] | None = None) -> dict[str, Any]:
    """Запись для экрана. linking: публикации ещё ищутся. Варианты написания нужны только форме администратора."""
    return {
        "id": row["id"], "name": row["name"], "short": row["short_name"], "series": row["series"],
        "starts_on": row["starts_on"], "ends_on": row["ends_on"], "month": row["month"],
        "city": row["city"], "country": row["country"], "point": industry_event_places.point(row["city"], row["country"]),
        "venue": row["venue"], "organizer": row["organizer"], "theme": row["theme"], "site": row["site_url"],
        "register": row["register_url"], "note": row["note"],
        "checked_on": row["checked_on"], "past": industry_events.is_past(row, industry_events.today()),
        "planned": bool(row.get("planned")), "linking": industry_event_linker.awaits(row),
        **(counts or {"signals": 0, "others": 0}),
        **({"variants": row["variants"]} if admin else {}),
    }


def _is_admin(user: dict[str, Any]) -> bool:
    return (user.get("role") or "user") == "admin"


@router.get("")
def list_events(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    """Все мероприятия с отметками этого человека и день, от которого экран считает «через сколько»."""
    admin, day = _is_admin(user), industry_events.today()
    rows = store.events(int(user["id"]))
    counts = industry_event_signals.counts([row["id"] for row in rows if industry_events.is_past(row, day)])
    return {"ok": True, "today": day, "can_edit": admin,
            "events": [_shown(row, admin=admin, counts=counts.get(row["id"])) for row in rows],
            "themes": industry_events.THEMES, "countries": industry_events.countries() if admin else ()}


def _save(payload: EventIn, background: BackgroundTasks, user: dict[str, Any],
          event_id: int | None = None) -> dict[str, Any]:
    try:
        values = industry_events.clean(payload.model_dump(by_alias=True), day=industry_events.today())
        saved = store.save(values, by=int(user["id"]), event_id=event_id)
    except industry_events.InvalidEvent as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except store.EventExists as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    row = store.event(saved) if saved is not None else None
    if row is None:
        raise HTTPException(status_code=404, detail=_NO_EVENT)
    if industry_event_linker.awaits(row):
        background.add_task(industry_event_linker.link_saved, row["id"])
    return {"ok": True, "event": _shown(row, admin=True)}


@router.post("")
def create_event(payload: EventIn, background: BackgroundTasks,
                 user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    return _save(payload, background, user)


@router.put("/{event_id}")
def update_event(event_id: int, payload: EventIn, background: BackgroundTasks,
                 user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    return _save(payload, background, user, event_id)


@router.delete("/{event_id}")
def delete_event(event_id: int, _: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    if not store.delete(event_id):
        raise HTTPException(status_code=404, detail=_NO_EVENT)
    return {"ok": True}


@router.get("/{event_id}/signals")
def event_signals(event_id: int, _: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    """Карточки лент, которые называют мероприятие: от сильных к слабым."""
    if store.event(event_id) is None:
        raise HTTPException(status_code=404, detail=_NO_EVENT)
    return {"ok": True, "signals": industry_event_signals.signals(event_id)}


@router.put("/{event_id}/plan")
def mark_event(event_id: int, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    """«Я собираюсь»: мероприятие появляется в «Моих» этого человека, и только у него."""
    event = store.event(event_id)
    if event is None:
        raise HTTPException(status_code=404, detail=_NO_EVENT)
    if industry_events.is_past(event, industry_events.today()):
        raise HTTPException(status_code=409, detail="Мероприятие уже прошло")
    store.mark(int(user["id"]), event_id)
    return {"ok": True, "planned": True}


@router.delete("/{event_id}/plan")
def unmark_event(event_id: int, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    store.unmark(int(user["id"]), event_id)
    return {"ok": True, "planned": False}


@router.get("/files/{ref}", response_model=None)
def event_file(ref: str, user: dict[str, Any] = Depends(require_user)) -> Response:
    """Свои мероприятия (my.ics, my.xlsx) или одно мероприятие для календаря («12.ics»)."""
    try:
        file = industry_event_files.build(ref, int(user["id"]))
    except industry_event_files.NoFile:
        raise HTTPException(status_code=404, detail="Файла нет") from None
    except industry_event_files.NothingToSave as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    plain = re.sub(r"[^A-Za-z0-9._-]", "_", file.name)
    return Response(content=file.content, media_type=file.media_type, headers={
        "Content-Disposition": f"attachment; filename=\"{plain}\"; filename*=UTF-8''{quote(file.name)}",
        "Cache-Control": "no-store"})
