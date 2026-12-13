"""Канал сигналов на стороне бота: посты, кнопки оценки, заявки на вступление и реакции.

Что публиковать, править и убирать, решает ядро (signal_channel): бот забирает задачи раз в минуту и отвечает, что
сделал. Пост: картинка статьи (её скачивает сам Telegram по адресу) или обложка темы; картинку уже 400 px или вытянутую
сильнее 3:1 бот тут же меняет на обложку, как печать выпуска. Убрать пост старше 48 часов Telegram не даёт: тогда бот
оставляет вместо подписи «Карточка снята с платформы» и снимает кнопки. Кнопка оценки пишет отметку от учётки нажавшего
через ядро; ответ: всплывающая строка и личное сообщение нажавшему. Заявку на вступление бот одобряет только связанной
учётке, остальным отказывает и пишет, как связать. Реакции на посты анонимны: в ядро уходит их число у поста."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from oiltech_digest import tg_render

logger = logging.getLogger(__name__)

COVERS = Path(__file__).resolve().parent / "processing" / "assets" / "channel"
MIN_WIDTH, MAX_RATIO = 400, 3.0
_GONE = ("message to delete not found", "message to edit not found", "message can't be deleted",
         "message can't be edited")


def _fine(sizes: list[dict[str, Any]]) -> bool:
    """Картинка годится в пост: не уже MIN_WIDTH и не вытянута сильнее MAX_RATIO (по большей версии у Telegram)."""
    if not sizes:
        return False
    best = max(sizes, key=lambda size: int(size.get("width") or 0))
    width, height = int(best.get("width") or 0), int(best.get("height") or 0)
    return width >= MIN_WIDTH and height > 0 and max(width / height, height / width) <= MAX_RATIO


class Channel:
    def __init__(self, tg: Any, core: Any, *, chat_id: int | None, bot_username: str = "", cabinet_url: str = "",
                 telegram_error: type[Exception] = Exception, covers: Path = COVERS) -> None:
        self.tg, self.core = tg, core
        self.chat_id = chat_id
        self.bot_username = bot_username
        self.cabinet_url = cabinet_url
        self.error = telegram_error
        self.covers = covers
        self.file_ids: dict[str, str] = {}

    # --- посты --------------------------------------------------------------------------------------------------------

    def sync(self) -> int:
        """Сделать, что ядро велит с постами; сколько задач разобрано. Канал не задан: ничего."""
        if not self.chat_id or not self.bot_username:
            return 0
        tasks = self.core.channel_tasks()
        for task in tasks:
            try:
                getattr(self, f"_{task['op']}")(task)
            except self.error as exc:
                logger.warning("tg_channel_task_failed signal=%s op=%s error=%s", task.get("signal_id"), task["op"], exc)
                if task["op"] == "post":
                    self.core.channel_done(task["signal_id"], "post", ok=False)
        return len(tasks)

    def _cover(self, code: str | None) -> tuple[str, Path | None]:
        name = code if code and (self.covers / f"{code}.jpg").exists() else "general"
        return name, (None if name in self.file_ids else self.covers / f"{name}.jpg")

    def _send_cover(self, code: str | None, **params: Any) -> dict[str, Any]:
        name, path = self._cover(code)
        sent = (self.tg.call("sendPhoto", photo=self.file_ids[name], **params) if path is None
                else self.tg.upload("sendPhoto", "photo", path, **params))
        self.file_ids.setdefault(name, max(sent.get("photo") or [{}], key=lambda one: one.get("width") or 0)
                                 .get("file_id", ""))
        return sent

    def _post(self, task: dict[str, Any]) -> None:
        card = task["post"]
        params = {"chat_id": self.chat_id, "caption": tg_render.channel_caption(card, self.bot_username),
                  "parse_mode": "HTML", "reply_markup": tg_render.channel_keyboard(card["id"], self.bot_username)}
        sent = None
        if card.get("image_url"):
            try:
                sent = self.tg.call("sendPhoto", photo=card["image_url"], **params)
            except self.error as exc:
                logger.info("tg_channel_own_picture_refused signal=%s error=%s", card["id"], exc)
            if sent and not _fine(sent.get("photo") or []):
                self._swap_to_cover(sent["message_id"], card)
        if sent is None:
            sent = self._send_cover(card.get("theme_code"), **params)
        self.core.channel_done(card["id"], "post", ok=True, chat_id=self.chat_id, message_id=sent["message_id"],
                               version=task["version"])

    def _swap_to_cover(self, message_id: int, card: dict[str, Any]) -> None:
        name, path = self._cover(card.get("theme_code"))
        caption = tg_render.channel_caption(card, self.bot_username)
        media = {"type": "photo", "media": self.file_ids.get(name) or f"attach://{name}", "caption": caption,
                 "parse_mode": "HTML"}
        markup = tg_render.channel_keyboard(card["id"], self.bot_username)
        try:
            if path is None:
                self.tg.call("editMessageMedia", chat_id=self.chat_id, message_id=message_id, media=media,
                             reply_markup=markup)
            else:
                self.tg.upload("editMessageMedia", name, path, chat_id=self.chat_id, message_id=message_id,
                               media=media, reply_markup=markup)
        except self.error as exc:  # картинка статьи осталась: пост есть, это важнее вида
            logger.warning("tg_channel_cover_swap_failed signal=%s error=%s", card["id"], exc)

    def _edit(self, task: dict[str, Any]) -> None:
        card = task["post"]
        try:
            self.tg.call("editMessageCaption", chat_id=task["chat_id"], message_id=task["message_id"],
                         caption=tg_render.channel_caption(card, self.bot_username), parse_mode="HTML",
                         reply_markup=tg_render.channel_keyboard(card["id"], self.bot_username))
        except self.error as exc:
            if "message is not modified" not in str(exc):
                if any(sign in str(exc) for sign in _GONE):  # пост убрали руками: больше не править
                    self.core.channel_done(task["signal_id"], "remove", ok=True)
                    return
                raise
        self.core.channel_done(task["signal_id"], "edit", ok=True, version=task["version"])

    def _remove(self, task: dict[str, Any]) -> None:
        try:
            self.tg.call("deleteMessage", chat_id=task["chat_id"], message_id=task["message_id"])
        except self.error as exc:
            if "message to delete not found" not in str(exc):
                # Старше 48 часов Telegram удалить не даёт: подпись «снята» и без кнопок.
                self.tg.call("editMessageCaption", chat_id=task["chat_id"], message_id=task["message_id"],
                             caption=tg_render.REMOVED_CAPTION, reply_markup={"inline_keyboard": []})
        self.core.channel_done(task["signal_id"], "remove", ok=True)

    # --- люди ---------------------------------------------------------------------------------------------------------

    def on_press(self, query: dict[str, Any]) -> None:
        """Кнопка оценки под постом: отметка через ядро, ответ нажавшему лично."""
        _, signal, code = str(query.get("data") or "").split(":", 2)
        verdict = tg_render.PRESS_CODES.get(code)
        user = query.get("from") or {}
        if verdict is None or not signal.isdigit():
            self._ack(query)
            return
        try:
            answer = self.core.channel_press(int(user.get("id") or 0), int(signal), verdict)
        except Exception as exc:  # noqa: BLE001 - ядро недоступно: человек узнаёт сразу, отметка не потеряна молча
            logger.warning("tg_channel_press_failed signal=%s error=%s", signal, type(exc).__name__)
            self._ack(query, "Платформа сейчас недоступна, нажмите ещё раз чуть позже", alert=True)
            return
        toast, text, markup = tg_render.press_answer(answer, int(signal), self.bot_username, self.cabinet_url)
        self._ack(query, toast)
        if text:
            try:
                self.tg.call("sendMessage", text=text, parse_mode="HTML", reply_markup=markup,
                             link_preview_options={"is_disabled": True},
                             ephemeral_message_parameters={"callback_query_id": query["id"]})
            except self.error as exc:  # всплывающая строка уже ответила: личное сообщение не главное
                logger.info("tg_channel_press_reply_failed error=%s", exc)

    def on_join(self, request: dict[str, Any], linked: bool) -> bool:
        """Заявка на вступление в канал: связанной учётке одобрение, остальным отказ и как связать. False: не наш канал."""
        chat = request.get("chat") or {}
        if not self.chat_id or int(chat.get("id") or 0) != int(self.chat_id):
            return False
        user_id = int((request.get("from") or {}).get("id") or 0)
        if linked:
            self.tg.call("approveChatJoinRequest", chat_id=self.chat_id, user_id=user_id)
            self._events([{"kind": "channel_join", "tg_user_id": user_id}])
            return True
        self.tg.call("declineChatJoinRequest", chat_id=self.chat_id, user_id=user_id)
        if request.get("user_chat_id"):
            markup = ({"inline_keyboard": [[{"text": "Открыть платформу", "url": self.cabinet_url}]]}
                      if self.cabinet_url else None)
            try:
                self.tg.call("sendMessage", chat_id=request["user_chat_id"], text=tg_render.JOIN_REFUSAL,
                             reply_markup=markup)
            except self.error as exc:
                logger.info("tg_channel_join_refusal_failed error=%s", exc)
        return True

    def on_reactions(self, update: dict[str, Any]) -> None:
        """Реакции на пост канала (анонимные): в ядро их число у поста."""
        chat = update.get("chat") or {}
        if not self.chat_id or int(chat.get("id") or 0) != int(self.chat_id):
            return
        count = sum(int(one.get("total_count") or 0) for one in update.get("reactions") or [])
        self._events([{"kind": "channel_reactions", "chat_id": self.chat_id, "message_id": update.get("message_id"),
                       "count": count}])

    def _events(self, events: list[dict[str, Any]]) -> None:
        try:
            self.core.events(events)
        except Exception as exc:  # noqa: BLE001 - интерес считается, действие человека важнее
            logger.warning("tg_channel_events_failed error=%s", type(exc).__name__)

    def _ack(self, query: dict[str, Any], text: str | None = None, *, alert: bool = False) -> None:
        try:
            self.tg.call("answerCallbackQuery", callback_query_id=query.get("id"), text=text, show_alert=alert or None)
        except self.error:
            pass
