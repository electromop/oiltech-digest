"""Точки ядра для бота кабинета на внешнем узле (токен воркера, как у бота материалов): кто этот номер Telegram,
открытые поля карточки для сообщения в Telegram, задачи канала сигналов и итоги по ним, кнопки оценки канала, очередь
сообщений бота и итоги по ней, личный блок по кнопкам сводки недели, события интереса и публичные сообщения бота в
группах.

Бот живёт на NL: с ядра Telegram недоступен, а токен бота только там. В ответах только то, что можно показать в
Telegram: открытые поля карточки и числа; почты, текстов обратной связи и чужих оценок нет."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field

from oiltech_digest import bot_blocks, bot_events, bot_outbox, cabinet_share, channel_feedback, signal_channel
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


# --- канал сигналов -----------------------------------------------------------------------------------------------


@router.get("/api/external-worker/channel/tasks")
def channel_tasks(limit: int = Query(5, ge=1, le=20), _: None = Depends(require_worker)) -> dict[str, Any]:
    """Что боту сделать с каналом: убрать, поправить, опубликовать посты (только открытые поля карточки)."""
    return {"ok": True, "tasks": signal_channel.tasks(limit)}


class ChannelPostDone(BaseModel):
    signal_id: int = Field(gt=0)
    op: str = Field(pattern="^(post|edit|remove)$")
    ok: bool
    chat_id: int | None = None
    message_id: int | None = Field(default=None, gt=0)
    version: str | None = Field(default=None, max_length=64)


@router.post("/api/external-worker/channel/posts")
def channel_post_done(payload: ChannelPostDone, _: None = Depends(require_worker)) -> dict[str, Any]:
    """Бот сделал с постом то, что ему дали: ядро записывает пост, правку или снятие."""
    if payload.op == "post" and payload.ok and (payload.chat_id is None or payload.message_id is None):
        raise HTTPException(status_code=422, detail="Опубликованный пост без чата и номера сообщения")
    found = signal_channel.done(payload.signal_id, payload.op, ok=payload.ok, chat_id=payload.chat_id,
                                message_id=payload.message_id, version_key=payload.version)
    if not found:
        raise HTTPException(status_code=404, detail="Такого поста нет")
    return {"ok": True}


class ChannelPress(BaseModel):
    tg_user_id: int = Field(gt=0)
    signal_id: int = Field(gt=0)
    verdict: str = Field(max_length=40)
    confirmed: bool = False  # второе касание «Шума» администратора


@router.post("/api/external-worker/channel/feedback")
def channel_press(payload: ChannelPress, _: None = Depends(require_worker)) -> dict[str, Any]:
    """Кнопка оценки под постом: отметка от связанной учётки нажавшего тем же путём, что с сайта."""
    if payload.verdict not in channel_feedback.VERDICTS:
        raise HTTPException(status_code=422, detail="Оценка не из кнопок канала")
    return channel_feedback.press(payload.tg_user_id, payload.signal_id, payload.verdict, confirmed=payload.confirmed)


# --- очередь сообщений бота ---------------------------------------------------------------------------------------


@router.post("/api/external-worker/bot/outbox/claim")
def outbox_claim(limit: int = Query(10, ge=1, le=50), _: None = Depends(require_worker)) -> dict[str, Any]:
    """Что боту отправить сейчас: сводка недели в группы, личные уведомления связанным учёткам (тихие часы соблюдены)."""
    return {"ok": True, "items": bot_outbox.claim(limit)}


class OutboxDone(BaseModel):
    status: str = Field(pattern="^(sent|failed|undeliverable)$")
    result: dict[str, Any] = Field(default_factory=dict)


@router.post("/api/external-worker/bot/outbox/{item_id}")
def outbox_done(item_id: int, payload: OutboxDone, _: None = Depends(require_worker)) -> dict[str, Any]:
    """Итог бота по сообщению очереди."""
    if not bot_outbox.finish(item_id, payload.status, payload.result):
        raise HTTPException(status_code=404, detail="Такого сообщения нет")
    return {"ok": True}


# --- личный блок и события интереса -------------------------------------------------------------------------------


@router.get("/api/external-worker/cabinet/block")
def personal_block(tg_user_id: int = Query(..., gt=0), kind: str = Query(..., pattern="^(unrated|materials)$"),
                   _: None = Depends(require_worker)) -> dict[str, Any]:
    """Личный блок по кнопке сводки недели: только связанному номеру допущенной учётки и только его данные."""
    found = linked_person(tg_user_id)
    if found is None:
        raise HTTPException(status_code=404, detail="Номер Telegram не связан с учёткой")
    block = bot_blocks.unrated(found["user_id"]) if kind == bot_blocks.UNRATED else bot_blocks.materials(found["user_id"])
    return {"ok": True, "block": block}


class BotEvent(BaseModel):
    kind: str = Field(max_length=40)
    tg_user_id: int | None = Field(default=None, gt=0)
    chat_id: int | None = None
    message_id: int | None = Field(default=None, gt=0)
    signal_id: int | None = Field(default=None, gt=0)
    count: int | None = Field(default=None, ge=0, le=1_000_000)


class BotEvents(BaseModel):
    events: list[BotEvent] = Field(default_factory=list, max_length=100)


@router.post("/api/external-worker/bot/events")
def bot_interest(payload: BotEvents, _: None = Depends(require_worker)) -> dict[str, Any]:
    """События интереса от бота: кнопки сводки и личного блока, реакции, вступление в канал и реакции канала."""
    return {"ok": True, "written": bot_events.record([event.model_dump() for event in payload.events])}


class BotMessage(BaseModel):
    chat_id: int
    message_id: int = Field(gt=0)
    kind: str = Field(max_length=40)
    ref: str | None = Field(default=None, max_length=40)


class BotMessages(BaseModel):
    messages: list[BotMessage] = Field(default_factory=list, max_length=20)


@router.post("/api/external-worker/bot/messages")
def bot_messages(payload: BotMessages, _: None = Depends(require_worker)) -> dict[str, Any]:
    """Публичные сообщения бота в группах (карточка материала): реакции на них пишутся событиями интереса."""
    return {"ok": True, "written": bot_events.register_messages([one.model_dump() for one in payload.messages])}
