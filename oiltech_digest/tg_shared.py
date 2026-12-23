"""Общее у частей бота кабинета (ввод материала, группа, канал, очередь сообщений): ответ на кнопку, события интереса,
личное сообщение, членство в группе и проверка связи с Telegram."""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

# Кто числится в группе (getChatMember): ограниченный участник тоже участник.
MEMBER_STATUSES = frozenset({"creator", "administrator", "member", "restricted"})


def is_member(info: dict[str, Any] | None) -> bool:
    info = info or {}
    return info.get("status") in MEMBER_STATUSES or bool(info.get("is_member"))


def telegram_answers(tg: Any, error: type[Exception]) -> bool:
    """Отвечает ли Telegram сейчас. Запрос упал, а Telegram молчит: это обрыв связи, а не отказ."""
    try:
        tg.call("getMe")
    except error as exc:
        logger.warning("tg_no_connection error=%s", exc)
        return False
    return True


def ack(tg: Any, error: type[Exception], query: dict[str, Any], text: str | None = None, alert: bool = False) -> None:
    """Ответ на нажатие кнопки (всплывающая строка). Сбой Telegram не мешает остальному: кнопка повисит пару секунд."""
    try:
        tg.call("answerCallbackQuery", callback_query_id=query.get("id"), text=text, show_alert=alert or None)
    except error:
        pass


def report(core: Any, events: list[dict[str, Any]], part: str) -> None:
    """События интереса в ядро. Сбой не мешает действию человека."""
    try:
        core.events(events)
    except Exception as exc:  # noqa: BLE001 - интерес считается, действие человека важнее
        logger.warning("tg_%s_events_failed error=%s", part, type(exc).__name__)


def send_personal(tg: Any, error: type[Exception], **params: Any) -> dict[str, Any]:
    """Личное (эфемерное) сообщение: его видит только адресат, и Telegram отдаёт его с номером 0. Пришёл обычный номер:
    Telegram отправил сообщение всем, бот тут же его стирает (личное не остаётся у всей группы) и пишет в журнал."""
    sent = tg.call("sendMessage", **params) or {}
    if sent.get("message_id"):
        chat_id = (sent.get("chat") or {}).get("id") or params.get("chat_id")
        logger.warning("tg_personal_message_was_public chat=%s", chat_id)
        try:
            tg.call("deleteMessage", chat_id=chat_id, message_id=sent["message_id"])
        except error as exc:
            logger.warning("tg_personal_message_delete_failed chat=%s error=%s", chat_id, exc)
    return sent
