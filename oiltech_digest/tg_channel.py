"""Канал сигналов на стороне бота: посты, кнопки оценки, заявки на вступление, исключение и реакции.

Что публиковать, править и убирать, решает ядро (signal_channel): бот забирает задачи раз в минуту и отвечает, что
сделал и что Telegram не принял: ядро считает попытки. Обрыв связи не попытка: ядру бот о нём не отвечает, и задачи ждут
следующего круга. Пост: картинка статьи (её скачивает сам Telegram по адресу) или обложка темы; картинку уже 400 px или
вытянутую сильнее 3:1 бот тут же меняет на обложку, как печать выпуска. С 22:00 до 08:00 по Москве посты идут без звука.
Если ответ ядру о посте не дошёл, ядро предложит пост снова: бот помнит опубликованные и отвечает прежним номером, а не
публикует второй раз. Убрать пост старше 48 часов Telegram не даёт: тогда бот оставляет вместо подписи «Карточка снята с
платформы» и снимает кнопки.

Кнопка оценки пишет отметку от учётки нажавшего через ядро; ответ: всплывающая строка и личное сообщение нажавшему.
Заявку на вступление бот одобряет только связанной учётке, остальным отказывает и пишет, как связать; ядро не ответило:
заявка ждёт и проверяется снова каждую минуту до JOIN_RETRY_SECONDS. Номер, чью связку сняли, бот исключает из канала
(и сразу разрешает подать заявку снова). Реакции на посты анонимны: в ядро уходит их число у поста."""

from __future__ import annotations

from datetime import datetime
import logging
from pathlib import Path
import time
from typing import Any, Callable

from oiltech_digest import cabinet_config, tg_cabinet, tg_render
from oiltech_digest.tg_shared import ack, report, send_personal, telegram_answers

logger = logging.getLogger(__name__)

COVERS = Path(__file__).resolve().parent / "processing" / "assets" / "channel"
MIN_WIDTH, MAX_RATIO = 400, 3.0
JOIN_RETRY_SECONDS = 3600
_GONE = ("message to delete not found", "message to edit not found", "message can't be deleted",
         "message can't be edited")
_NOT_IN_CHANNEL = ("user not found", "participant_id_invalid", "user_not_participant", "member not found")


def _fine(sizes: list[dict[str, Any]]) -> bool:
    """Картинка годится в пост: не уже MIN_WIDTH и не вытянута сильнее MAX_RATIO (по большей версии у Telegram)."""
    if not sizes:
        return False
    best = max(sizes, key=lambda size: int(size.get("width") or 0))
    width, height = int(best.get("width") or 0), int(best.get("height") or 0)
    return width >= MIN_WIDTH and height > 0 and max(width / height, height / width) <= MAX_RATIO


def _night(now: datetime | None = None) -> bool:
    hour = (now or datetime.now(tg_render.MSK)).astimezone(tg_render.MSK).hour
    return hour >= cabinet_config.QUIET_FROM or hour < cabinet_config.QUIET_TO


class Channel:
    def __init__(self, tg: Any, core: Any, *, chat_id: int | None, bot_username: str = "",
                 telegram_error: type[Exception] = Exception, covers: Path = COVERS,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.tg, self.core = tg, core
        self.chat_id = chat_id
        self.bot_username = bot_username
        self.error = telegram_error
        self.covers = covers
        self.clock = clock
        self.file_ids: dict[str, str] = {}
        self.posted: dict[int, int] = {}  # сигнал: номер поста, который бот уже опубликовал
        self.pending_joins: dict[int, tuple[dict[str, Any], float]] = {}
        self.ops = {"post": self._post, "edit": self._edit, "remove": self._remove}

    # --- посты --------------------------------------------------------------------------------------------------------

    def sync(self, check: Callable[[int], bool | None] | None = None) -> int:
        """Сделать, что ядро велит с постами, и проверить отложенные заявки; сколько задач разобрано. Канал не задан:
        ничего."""
        if not self.chat_id or not self.bot_username:
            return 0
        if check is not None:
            self.retry_joins(check)
        tasks = self.core.channel_tasks()
        for task in tasks:
            op = self.ops.get(str(task.get("op")))
            if op is None:
                logger.warning("tg_channel_unknown_op op=%s", task.get("op"))
                continue
            try:
                op(task)
            except self.error as exc:
                logger.warning("tg_channel_task_failed signal=%s op=%s error=%s", task.get("signal_id"), task["op"], exc)
                if not telegram_answers(self.tg, self.error):
                    break  # связи нет: ядру не отвечаем, задачи ждут следующего круга
                # Разовый обрыв тоже не попытка. Публикацию ядро засчитало, когда отдавало: ответ её только освобождает.
                if task["op"] == "post" or not getattr(exc, "offline", False):
                    self.core.channel_done(task["signal_id"], task["op"], ok=False)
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
        message_id = self.posted.get(int(card["id"]))
        if message_id is None:
            message_id = self._publish(card)
            self.posted[int(card["id"])] = message_id
        self.core.channel_done(card["id"], "post", ok=True, chat_id=self.chat_id, message_id=message_id,
                               version=task["version"])

    def _publish(self, card: dict[str, Any]) -> int:
        params = {"chat_id": self.chat_id, "caption": tg_render.channel_caption(card, self.bot_username),
                  "parse_mode": "HTML", "reply_markup": tg_render.channel_keyboard(card["id"], self.bot_username)}
        if _night():
            params["disable_notification"] = True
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
        return int(sent["message_id"])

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
                if "Bad Request" not in str(exc):
                    raise  # обрыв или сбой, а не отказ удалить: повтор в следующий круг
                # Старше 48 часов Telegram удалить не даёт: подпись «снята» и без кнопок.
                self.tg.call("editMessageCaption", chat_id=task["chat_id"], message_id=task["message_id"],
                             caption=tg_render.REMOVED_CAPTION, reply_markup={"inline_keyboard": []})
        self.posted.pop(int(task["signal_id"]), None)
        self.core.channel_done(task["signal_id"], "remove", ok=True)

    # --- люди ---------------------------------------------------------------------------------------------------------

    def on_press(self, query: dict[str, Any]) -> None:
        """Кнопка оценки под постом: отметка через ядро, ответ нажавшему лично."""
        _, signal, code = (str(query.get("data") or "").split(":", 2) + ["", ""])[:3]
        confirmed = code == tg_render.NOISE_CONFIRMED
        verdict = tg_render.PRESS_CODES.get(code.lower() if confirmed else code)
        user = query.get("from") or {}
        if verdict is None or not signal.isdigit():
            ack(self.tg, self.error, query)
            return
        try:
            answer = self.core.channel_press(int(user.get("id") or 0), int(signal), verdict, confirmed)
        except Exception as exc:  # noqa: BLE001 - ядро недоступно: человек узнаёт сразу, отметка не потеряна молча
            logger.warning("tg_channel_press_failed signal=%s error=%s", signal, type(exc).__name__)
            ack(self.tg, self.error, query, "Платформа сейчас недоступна, нажмите ещё раз чуть позже", alert=True)
            return
        toast, text, markup = tg_render.press_answer(answer, int(signal), self.bot_username, tg_cabinet.refusal_markup())
        ack(self.tg, self.error, query, toast)
        if text:
            try:
                send_personal(self.tg, self.error, text=text, parse_mode="HTML", reply_markup=markup,
                              link_preview_options={"is_disabled": True},
                              ephemeral_message_parameters={"callback_query_id": query["id"]})
            except self.error as exc:  # всплывающая строка уже ответила: личное сообщение не главное
                logger.info("tg_channel_press_reply_failed error=%s", exc)

    def on_join(self, request: dict[str, Any], check: Callable[[int], bool | None]) -> bool:
        """Заявка на вступление в канал: связанной учётке одобрение, остальным отказ и как связать; ядро не ответило
        (check: None): заявка ждёт повтора. False: не наш канал."""
        chat = request.get("chat") or {}
        if not self.chat_id or int(chat.get("id") or 0) != int(self.chat_id):
            return False
        user_id = int((request.get("from") or {}).get("id") or 0)
        linked = check(user_id)
        if linked is None:
            self.pending_joins.setdefault(user_id, (request, self.clock()))
            return True
        self.pending_joins.pop(user_id, None)
        if linked:
            self.tg.call("approveChatJoinRequest", chat_id=self.chat_id, user_id=user_id)
            report(self.core, [{"kind": "channel_join", "tg_user_id": user_id}], "channel")
            return True
        self.tg.call("declineChatJoinRequest", chat_id=self.chat_id, user_id=user_id)
        if request.get("user_chat_id"):
            try:
                self.tg.call("sendMessage", chat_id=request["user_chat_id"], text=tg_render.JOIN_REFUSAL,
                             reply_markup=tg_cabinet.refusal_markup())
            except self.error as exc:
                logger.info("tg_channel_join_refusal_failed error=%s", exc)
        return True

    def retry_joins(self, check: Callable[[int], bool | None]) -> None:
        """Заявки, по которым ядро не ответило: проверить снова; ждущие дольше JOIN_RETRY_SECONDS остаются владельцу
        канала (Telegram держит заявку, пока её не решат)."""
        for user_id, (request, since) in list(self.pending_joins.items()):
            if self.clock() - since > JOIN_RETRY_SECONDS:
                self.pending_joins.pop(user_id, None)
                logger.warning("tg_channel_join_left_pending user=%s", user_id)
                continue
            try:
                self.on_join(request, check)
            except self.error as exc:
                logger.warning("tg_channel_join_retry_failed user=%s error=%s", user_id, exc)
                self.pending_joins.pop(user_id, None)

    def kick(self, tg_user_id: int) -> str:
        """Исключить номер из канала (связку сняли) и сразу разрешить подать заявку снова. Итог для очереди: sent,
        failed (повтор) или undeliverable (у бота нет прав)."""
        if not self.chat_id:
            return "sent"
        try:
            self.tg.call("banChatMember", chat_id=self.chat_id, user_id=int(tg_user_id))
            self.tg.call("unbanChatMember", chat_id=self.chat_id, user_id=int(tg_user_id), only_if_banned=True)
        except self.error as exc:
            text = str(exc).lower()
            if any(sign in text for sign in _NOT_IN_CHANNEL):
                return "sent"
            logger.warning("tg_channel_kick_failed error=%s", exc)
            return "undeliverable" if ("400" in text or "403" in text) else "failed"
        return "sent"

    def on_reactions(self, update: dict[str, Any]) -> None:
        """Реакции на пост канала (анонимные): в ядро их число у поста."""
        chat = update.get("chat") or {}
        if not self.chat_id or int(chat.get("id") or 0) != int(self.chat_id):
            return
        count = sum(int(one.get("total_count") or 0) for one in update.get("reactions") or [])
        report(self.core, [{"kind": "channel_reactions", "chat_id": self.chat_id, "message_id": update.get("message_id"),
                            "count": count}], "channel")
