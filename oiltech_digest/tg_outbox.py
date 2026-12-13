"""Очередь сообщений бота на стороне бота: сводка недели в группы, личные уведомления, исключение из канала.

Что и когда отправить, решает ядро (bot_outbox, тихие часы людей уже учтены): бот забирает очередь раз в минуту и
отвечает итогом. Сводка недели: в каждую рабочую группу картинкой с подписью и кнопками, закрепляется без звука, прошлая
сводка открепляется. Личное уведомление: копия в личный чат с ботом и личное (эфемерное) сообщение в каждой рабочей
группе, где человек состоит: эфемерное может не дойти или исчезнуть, поэтому важное всегда есть и в личке. Копия в личку
не дошла из-за сбоя Telegram: повтор, и в группы, куда личное уже дошло, второй раз не пишется. Не дошло никуда потому,
что писать некуда (бот не начат, человек не в группах): «доставить некуда», без повторов. Исключение из канала делает
канал (Channel.kick)."""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any, Callable

from oiltech_digest import tg_render
from oiltech_digest.tg_channel import COVERS
from oiltech_digest.tg_shared import is_member, send_personal

logger = logging.getLogger(__name__)

MEMBERSHIP_SECONDS = 600
_FORBIDDEN = ("403", "chat not found", "bot can't initiate", "bot was blocked", "user is deactivated")


class Outbox:
    def __init__(self, tg: Any, core: Any, *, chat_ids: list[int], bot_username: str = "",
                 telegram_error: type[Exception] = Exception, covers: Path = COVERS,
                 clock: Callable[[], float] = time.monotonic, kick: Callable[[int], str] | None = None) -> None:
        self.tg, self.core = tg, core
        self.chat_ids = sorted(chat_ids)
        self.bot_username = bot_username
        self.error = telegram_error
        self.covers = covers
        self.clock = clock
        self.kick = kick
        self.week_file_id: str | None = None
        self._members: dict[tuple[int, int], tuple[bool, float]] = {}

    def deliver(self) -> int:
        """Отправить, что ядро выдало; сколько сообщений разобрано."""
        if not self.bot_username:
            return 0
        items = self.core.outbox_claim()
        for item in items:
            try:
                status, result = self._deliver(item)
            except Exception as exc:  # noqa: BLE001 - одно сообщение не держит очередь
                logger.exception("tg_outbox_item_crashed item=%s", item.get("id"))
                status, result = "failed", {"error": type(exc).__name__}
            try:
                self.core.outbox_done(item["id"], status, result)
            except Exception as exc:  # noqa: BLE001 - ядро повторит выдачу после срока
                logger.warning("tg_outbox_ack_failed item=%s error=%s", item.get("id"), type(exc).__name__)
        return len(items)

    def _deliver(self, item: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        if item["audience"] == "person":
            return self._personal(item)
        if item["audience"] == "channel":
            if self.kick is None:
                return "failed", {"error": "канал не задан"}
            return self.kick(int((item.get("payload") or {})["tg_user_id"])), {}
        return self._summary(item)

    # --- сводка недели ------------------------------------------------------------------------------------------------

    def _summary(self, item: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        payload = item.get("payload") or {}
        posts = []
        for chat_id in self.chat_ids:
            sent = self._send_summary(chat_id, payload)
            if sent is None:
                continue
            posts.append({"chat_id": chat_id, "message_id": sent["message_id"]})
            self._quiet("pinChatMessage", chat_id=chat_id, message_id=sent["message_id"], disable_notification=True)
            for old in payload.get("unpin") or []:
                if int(old.get("chat_id") or 0) == chat_id:
                    self._quiet("unpinChatMessage", chat_id=chat_id, message_id=int(old["message_id"]))
        return ("sent" if posts else "failed"), {"posts": posts}

    def _send_summary(self, chat_id: int, payload: dict[str, Any]) -> dict[str, Any] | None:
        """Сводка картинкой с подписью; своих эмодзи Telegram не принял: та же без них; подпись длиннее предела
        картинки: текстом."""
        for custom in (True, False):
            caption = tg_render.summary_caption(payload, self.bot_username, custom=custom)
            markup = tg_render.summary_keyboard(self.bot_username, custom=custom)
            try:
                if tg_render.visible_len(caption) > tg_render.CAPTION_MAX:
                    return self.tg.call("sendMessage", chat_id=chat_id, text=caption, parse_mode="HTML",
                                        reply_markup=markup, link_preview_options={"is_disabled": True})
                params = {"chat_id": chat_id, "caption": caption, "parse_mode": "HTML", "reply_markup": markup}
                if self.week_file_id:
                    return self.tg.call("sendPhoto", photo=self.week_file_id, **params)
                sent = self.tg.upload("sendPhoto", "photo", self.covers / "week.jpg", **params)
                photos = sent.get("photo") or []
                if photos:
                    self.week_file_id = max(photos, key=lambda one: one.get("width") or 0).get("file_id")
                return sent
            except self.error as exc:
                logger.warning("tg_outbox_summary_failed chat=%s custom=%s error=%s", chat_id, custom, exc)
        return None

    # --- личные уведомления ------------------------------------------------------------------------------------------

    def _personal(self, item: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        user_id = int(item["tg_user_id"])
        text, markup = tg_render.notice_message(item, self.bot_username)
        done = {int(chat) for chat in item.get("done_groups") or []}
        result: dict[str, Any] = {"private": None, "groups": sorted(done)}
        try:
            self.tg.call("sendMessage", chat_id=user_id, text=text, parse_mode="HTML", reply_markup=markup,
                         link_preview_options={"is_disabled": True})
            result["private"] = "sent"
        except self.error as exc:
            result["private"] = "forbidden" if any(sign in str(exc) for sign in _FORBIDDEN) else "failed"
        for chat_id in self.chat_ids:
            if chat_id in done or not self._member(chat_id, user_id):
                continue
            try:
                send_personal(self.tg, self.error, chat_id=chat_id, text=text, parse_mode="HTML", reply_markup=markup,
                              link_preview_options={"is_disabled": True},
                              ephemeral_message_parameters={"receiver_user_id": user_id})
                result["groups"].append(chat_id)
            except self.error as exc:
                logger.info("tg_outbox_ephemeral_failed chat=%s error=%s", chat_id, exc)
        if result["private"] == "failed":
            return "failed", result  # копия в личку важнее личного в группе: повтор, группы уже не повторяются
        if result["private"] == "sent" or result["groups"]:
            return "sent", result
        return "undeliverable", result

    def _member(self, chat_id: int, user_id: int) -> bool:
        cached = self._members.get((chat_id, user_id))
        if cached and self.clock() - cached[1] < MEMBERSHIP_SECONDS:
            return cached[0]
        try:
            member = is_member(self.tg.call("getChatMember", chat_id=chat_id, user_id=user_id))
        except self.error:
            member = False
        self._members[(chat_id, user_id)] = (member, self.clock())
        return member

    def _quiet(self, method: str, **params: Any) -> None:
        try:
            self.tg.call(method, **params)
        except self.error as exc:  # закрепление не главное в сводке
            logger.info("tg_outbox_%s_failed error=%s", method, exc)
