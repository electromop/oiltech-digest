"""События интереса от бота кабинета (место «бот»): нажатия кнопок сводки недели и личного блока, реакции на публичные
сообщения бота в группах, вступление в канал сигналов и реакции на посты канала.

Учётка события: по связке номера Telegram, без связки событие пишется с номером Telegram (реакцию в группе может
поставить и несвязанный). Реакция в группе считается, только если сообщение бота: сводка недели или карточка материала
в группе (bot_messages; бот сообщает о них ядру) или карточка материала, внесённого в группе прежним ботом. Реакции в
канале анонимны: Telegram сообщает только их число у поста, поэтому прибавившиеся реакции пишутся событиями без учётки,
с сигналом поста, не больше REACTIONS_PER_UPDATE за раз."""

from __future__ import annotations

from typing import Any

from oiltech_digest import interest
from oiltech_digest.db import connection, telegram_links_store

PERSONAL_KINDS = frozenset({"summary_button", "block_button", "bot_reaction", "channel_join"})
CHANNEL_REACTIONS = "channel_reactions"
REACTIONS_PER_UPDATE = 50
# Публичные сообщения бота в группах, которые он сообщает ядру (реакции на них идут в «Интерес»).
MESSAGE_KINDS = frozenset({"material_card"})


def _account(tg_user_id: int | None) -> int | None:
    if not tg_user_id:
        return None
    person = telegram_links_store.user_of_telegram(int(tg_user_id))
    return int(person["id"]) if person else None


def _bot_message(chat_id: int, message_id: int) -> bool:
    with connection.get_connection() as conn:
        row = conn.execute(
            "SELECT 1 FROM bot_messages WHERE chat_id = %(chat)s AND message_id = %(message)s"
            " UNION ALL SELECT 1 FROM colleague_materials WHERE tg_chat_id = %(chat)s AND tg_message_id = %(message)s"
            " LIMIT 1", {"chat": int(chat_id), "message": int(message_id)}).fetchone()
    return row is not None


def _channel_reactions(chat_id: int, message_id: int, count: int) -> int:
    """Число реакций у поста канала: прибавившиеся пишутся событиями. Сколько записано."""
    with connection.get_connection() as conn:
        row = conn.execute("SELECT signal_id, reactions FROM channel_posts WHERE chat_id = %s AND message_id = %s"
                           " FOR UPDATE", (int(chat_id), int(message_id))).fetchone()
        if row is None:
            return 0
        signal_id, before = int(row[0]), int(row[1])
        conn.execute("UPDATE channel_posts SET reactions = %s WHERE signal_id = %s", (max(0, int(count)), signal_id))
        conn.commit()
    added = min(REACTIONS_PER_UPDATE, max(0, int(count) - before))
    return interest.record_anonymous("channel_reaction", "bot", signal_id=signal_id, count=added)


def register_messages(messages: list[dict[str, Any]]) -> int:
    """Бот опубликовал в группах свои сообщения (карточку материала): запомнить их, чтобы реакции на них считались.
    Чужой вид отбрасывается. Сколько записано."""
    written = 0
    with connection.get_connection() as conn:
        for message in messages:
            if str(message.get("kind") or "") not in MESSAGE_KINDS:
                continue
            written += conn.execute(
                "INSERT INTO bot_messages (chat_id, message_id, kind, ref) VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING",
                (int(message["chat_id"]), int(message["message_id"]), message["kind"],
                 str(message.get("ref") or "") or None)).rowcount
        conn.commit()
    return written


def record(events: list[dict[str, Any]]) -> int:
    """Пачка событий от бота; чужие виды и реакции не на сообщения бота отбрасываются. Сколько записано."""
    written = 0
    for event in events:
        kind = str(event.get("kind") or "")
        if kind == CHANNEL_REACTIONS:
            written += _channel_reactions(event["chat_id"], event["message_id"], int(event.get("count") or 0))
            continue
        if kind not in PERSONAL_KINDS:
            continue
        if kind == "bot_reaction" and not _bot_message(int(event.get("chat_id") or 0), int(event.get("message_id") or 0)):
            continue
        tg_user_id = int(event.get("tg_user_id") or 0) or None
        if tg_user_id is None:
            continue
        signal_id = int(event["signal_id"]) if event.get("signal_id") else None
        interest.record(_account(tg_user_id), kind, "bot", signal_id=signal_id, tg_user_id=tg_user_id)
        written += 1
    return written
