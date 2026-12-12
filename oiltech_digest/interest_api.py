"""Точка событий интереса: пачка от клиента (просмотры и «Отправить коллеге»)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from oiltech_digest import interest
from oiltech_digest.api_access import require_user

router = APIRouter()


class InterestEvent(BaseModel):
    kind: str = Field(max_length=40)
    signal_id: int | None = None


class InterestBatch(BaseModel):
    events: list[InterestEvent] = Field(default_factory=list, max_length=200)


@router.post("/api/interest/events")
def record_events(payload: InterestBatch, user: dict[str, Any] = Depends(require_user),
                  x_oiltech_place: str | None = Header(default=None)) -> dict[str, Any]:
    """Просмотры и «Отправить коллеге» пачкой. Чужие виды отбрасываются, сверх частоты 429."""
    try:
        written = interest.record_batch(int(user["id"]), interest.place_of(user, x_oiltech_place),
                                        [event.model_dump() for event in payload.events])
    except interest.TooMany as exc:
        raise HTTPException(status_code=429, detail="Слишком много событий, повторите позже",
                            headers={"Retry-After": str(exc.retry_after)}) from None
    return {"ok": True, "written": written}
