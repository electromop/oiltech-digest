"""Бот кабинета в рабочей группе: команды, кнопки сводки недели и реакции.

Команды в группе личные (эфемерные, команды объявлены с is_ephemeral): их и ответ бота видит только автор. Ответ бота на
личную команду тоже личный; команду, пришедшую обычным сообщением (старый Telegram), бот отвечает обычным сообщением и
через две минуты стирает оба. Внесение материала идёт в личке с ботом (там шаги видит только автор, а отвечать на каждый
вопрос реплаем не нужно): /add в группе отвечает кнопками «Продолжить в личке» и «Форма в кабинете»; итоговая карточка
материала по-прежнему появляется в группе. Кнопки сводки недели дают личный блок только нажавшему. Реакции на сообщения
бота уходят в ядро событиями интереса."""

from __future__ import annotations

import logging
from typing import Any, Callable

from oiltech_digest import tg_render

logger = logging.getLogger(__name__)

BLOCK_KINDS = {"w:unrated": "unrated", "w:materials": "materials"}


class Group:
    def __init__(self, tg: Any, core: Any, *, chat_ids: set[int], telegram_error: type[Exception] = Exception,
                 delete_later: Callable[[int, list[int | None]], None], help_text: Callable[[], str],
                 history_text: Callable[..., str]) -> None:
        self.tg, self.core = tg, core
        self.chat_ids = chat_ids
        self.error = telegram_error
        self.delete_later = delete_later
        self.help_text = help_text
        self.history_text = history_text
        self.bot_username = ""

    def reply(self, chat: dict[str, Any], message: dict[str, Any], text: str,
              markup: dict[str, Any] | None = None) -> None:
        """Ответ автору команды в группе: на личную команду лично, на обычную обычным сообщением, которое потом
        стирается вместе с командой."""
        chat_id, user_id = int(chat["id"]), int((message.get("from") or {}).get("id") or 0)
        params: dict[str, Any] = {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "reply_markup": markup,
                                  "link_preview_options": {"is_disabled": True}}
        ephemeral = message.get("ephemeral_message_id")
        if ephemeral:
            personal = {"receiver_user_id": user_id}
            try:
                self.tg.call("sendMessage", **params, reply_parameters={"ephemeral_message_id": ephemeral},
                             ephemeral_message_parameters=personal)
            except self.error as exc:
                # Ответ на личную команду Telegram принимает только в первые секунды (ядро могло ответить медленно):
                # опоздавший уходит тем же личным сообщением, только без привязки к команде.
                if "REPLY_TO_INVALID" not in str(exc):
                    raise
                self.tg.call("sendMessage", **params, ephemeral_message_parameters=personal)
            return
        if message.get("message_id"):
            params["reply_parameters"] = {"message_id": message["message_id"], "allow_sending_without_reply": True}
        sent = self.tg.call("sendMessage", **params) or {}
        self.delete_later(chat_id, [message.get("message_id"), sent.get("message_id")])

    def on_command(self, command: str, chat: dict[str, Any], message: dict[str, Any]) -> None:
        if command in {"add", "new"}:
            self.reply(chat, message, tg_render.GROUP_ADD, tg_render.group_add_markup(self.bot_username))
        elif command in {"history", "my"}:
            self._history(chat, message)
        elif command in {"start", "help"}:
            self.reply(chat, message, self.help_text())
        elif command == "cancel":
            self.reply(chat, message, "В группе ввода нет: материал вносится в личке с ботом. Там же /cancel.")

    def _history(self, chat: dict[str, Any], message: dict[str, Any]) -> None:
        user_id = int((message.get("from") or {}).get("id") or 0)
        try:
            rows, total = self.core.history(user_id, limit=10, offset=0)
        except Exception as exc:  # noqa: BLE001 - ядро недоступно: автор узнаёт сразу
            logger.warning("tg_group_history_failed error=%s", type(exc).__name__)
            self.reply(chat, message, "Платформа сейчас недоступна, попробуйте позже.")
            return
        markup = {"inline_keyboard": [[{"text": "Все материалы в кабинете",
                                        "url": tg_render.cabinet_link(self.bot_username, "materials")}]]}
        self.reply(chat, message, self.history_text(rows, total, 0), markup if total else None)

    def on_block(self, query: dict[str, Any], *, linked: bool) -> None:
        """Кнопка сводки недели: личный блок нажавшему (только его данные), отказ несвязанному."""
        user_id = int((query.get("from") or {}).get("id") or 0)
        if not linked:
            self._ack(query, "Только для участников платформы: свяжите Telegram в разделе «Профиль» на сайте", True)
            return
        try:
            block = self.core.block(user_id, BLOCK_KINDS[str(query.get("data"))])
        except Exception as exc:  # noqa: BLE001 - ядро недоступно: нажавший узнаёт сразу
            logger.warning("tg_group_block_failed error=%s", type(exc).__name__)
            self._ack(query, "Платформа сейчас недоступна, нажмите ещё раз чуть позже", True)
            return
        self._ack(query)
        if block is None:
            return
        text, markup = tg_render.block_message(block, self.bot_username)
        self.tg.call("sendMessage", text=text, parse_mode="HTML", reply_markup=markup,
                     link_preview_options={"is_disabled": True},
                     ephemeral_message_parameters={"callback_query_id": query["id"]})
        self._events([{"kind": "summary_button", "tg_user_id": user_id}])

    def on_reaction(self, update: dict[str, Any]) -> None:
        """Реакция в рабочей группе: прибавилась реакция, ядро запишет её, если сообщение бота."""
        chat_id = int((update.get("chat") or {}).get("id") or 0)
        user_id = int((update.get("user") or {}).get("id") or 0)
        if chat_id not in self.chat_ids or not user_id:
            return
        if len(update.get("new_reaction") or []) <= len(update.get("old_reaction") or []):
            return
        self._events([{"kind": "bot_reaction", "tg_user_id": user_id, "chat_id": chat_id,
                       "message_id": update.get("message_id")}])

    def _events(self, events: list[dict[str, Any]]) -> None:
        try:
            self.core.events(events)
        except Exception as exc:  # noqa: BLE001 - интерес считается, действие человека важнее
            logger.warning("tg_group_events_failed error=%s", type(exc).__name__)

    def _ack(self, query: dict[str, Any], text: str | None = None, alert: bool = False) -> None:
        try:
            self.tg.call("answerCallbackQuery", callback_query_id=query.get("id"), text=text, show_alert=alert or None)
        except self.error:
            pass
