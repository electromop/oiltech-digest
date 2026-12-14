"""Бот кабинета в рабочей группе и очередь сообщений с подставными Telegram и ядром: личные команды и ответы, кнопки
сводки недели, реакции, сводка недели, личные уведомления копией и лично, исключение из канала, устойчивость раунда."""

import requests

from oiltech_digest import tg_render
from oiltech_digest.tg_materials_bot import TelegramError
from tests.tg_bot_support import BOT, CARD, CHANNEL, Telegram, bot, press  # noqa: F401: фикстура bot
from tests.test_tg_materials_bot import GROUP, _history_rows, deleted, env, say  # noqa: F401: фикстура env

# --- команды в группе ------------------------------------------------------------------------------------------------


def test_add_in_group_answers_privately_with_a_way_to_the_private_chat(env):
    """Ввод материала идёт в личке: на личную команду /add в группе бот отвечает лично (видит только автор) кнопками
    «Продолжить в личке» и «Форма в кабинете»; в группе диалог не начинается и ничего не остаётся."""
    bot, tg, _, _ = env
    say(bot, 1, "/add@oiltech_materials_bot", message_id=0, ephemeral_message_id=777)

    reply = tg.last()
    assert reply["chat_id"] == GROUP and reply["ephemeral_message_parameters"] == {"receiver_user_id": 1}
    assert reply["reply_parameters"] == {"ephemeral_message_id": 777}
    buttons = [button for row in reply["reply_markup"]["inline_keyboard"] for button in row]
    assert buttons[0]["url"] == "https://t.me/oiltech_materials_bot?start=add"
    assert buttons[1]["url"] == "https://t.me/oiltech_materials_bot?startapp=materials"
    assert bot.dialogs == {}


def test_add_typed_as_an_ordinary_group_message_is_answered_and_erased(env):
    """Старый Telegram шлёт команду обычным сообщением: ответ тоже обычный, оба стираются через две минуты."""
    bot, tg, _, clock = env
    command = say(bot, 1, "/add")
    reply_id = tg.next_id
    assert "ephemeral_message_parameters" not in tg.last()
    clock.now += 125
    bot.tick()
    assert {command["message_id"], reply_id} <= deleted(tg)


def test_history_in_group_disappears_after_two_minutes(env):
    """В группе история не засоряет ленту: команда и ответ стираются через 2 минуты; в личке остаются."""
    bot, tg, core, clock = env
    core.history_rows = _history_rows(1)
    command = say(bot, 1, "/my")  # прежняя команда: та же история
    reply_id = tg.next_id
    assert "История загрузок" in tg.last()["text"]

    clock.now += 110
    bot.tick()
    assert command["message_id"] not in deleted(tg)
    clock.now += 15
    bot.tick()
    assert {command["message_id"], reply_id} <= deleted(tg)

    tg.members[6] = "member"
    private = say(bot, 6, "/history", chat=6)
    clock.now += 300
    bot.tick()
    assert private["message_id"] not in deleted(tg)


def test_history_in_the_group_is_a_personal_reply_to_a_personal_command(bot):
    bot.core.history_rows = [{"id": 3, "kind": "event", "title": "Материал", "verdict": "approved",
                              "status_label": "Принят на платформу", "created_at": "2026-12-01T22:30:00+00:00"}]
    bot.handle({"update_id": 5, "message": {"message_id": 0, "ephemeral_message_id": 99, "chat": {"id": GROUP,
                "type": "supergroup"}, "from": {"id": 4242, "first_name": "Иван"}, "text": "/history@oiltech_test_bot"}})

    [reply] = bot.tg.sent()
    assert reply["ephemeral_message_parameters"] == {"receiver_user_id": 4242}
    assert "История загрузок" in reply["text"] and "02.12.2026" in reply["text"]  # день по Москве
    assert reply["reply_markup"]["inline_keyboard"][0][0]["url"] == f"https://t.me/{BOT}?startapp=materials"


def test_late_personal_reply_still_reaches_the_author_without_the_link_to_the_command(bot):
    # Ответ на личную команду Telegram принимает только в первые секунды: опоздавший уходит личным без привязки.
    refused = []

    def picky(method, http_timeout=30, **params):
        if method == "sendMessage" and "ephemeral_message_id" in str(params.get("reply_parameters")):
            refused.append(params)
            raise TelegramError("Telegram sendMessage: 400 Bad Request: REPLY_TO_INVALID")
        return Telegram.call(bot.tg, method, http_timeout, **params)

    bot.tg.call = picky
    bot.handle({"update_id": 6, "message": {"message_id": 0, "ephemeral_message_id": 99, "chat": {"id": GROUP,
                "type": "supergroup"}, "from": {"id": 4242, "first_name": "Иван"}, "text": "/add@oiltech_test_bot"}})

    assert len(refused) == 1
    [reply] = bot.tg.sent()
    assert reply["ephemeral_message_parameters"] == {"receiver_user_id": 4242} and "reply_parameters" not in reply
    assert reply["text"] == tg_render.GROUP_ADD


def test_personal_message_that_came_out_public_is_erased(bot):
    # Telegram отправил «личное» всем (обычный номер вместо 0): бот тут же стирает его из группы.
    original = Telegram.call

    def public(method, http_timeout=30, **params):
        if method == "sendMessage":
            bot.tg.calls.append((method, params))
            bot.tg.next_id += 1
            return {"message_id": bot.tg.next_id, "chat": {"id": params.get("chat_id")}}
        return original(bot.tg, method, http_timeout, **params)

    bot.tg.call = public
    bot.handle({"update_id": 7, "message": {"message_id": 0, "ephemeral_message_id": 99, "chat": {"id": GROUP,
                "type": "supergroup"}, "from": {"id": 4242, "first_name": "Иван"}, "text": "/add@oiltech_test_bot"}})
    assert deleted(bot.tg) == {bot.tg.next_id}


def test_group_commands_are_declared_ephemeral(bot):
    from oiltech_digest.tg_materials_bot import configure_profile

    configure_profile(bot.tg)
    group_menu = [params for method, params in bot.tg.calls if method == "setMyCommands" and params.get("scope")]
    assert group_menu[0]["scope"] == {"type": "all_group_chats"}
    assert all(command["is_ephemeral"] for command in group_menu[0]["commands"])


# --- кнопки сводки и реакции -----------------------------------------------------------------------------------------


def test_summary_button_gives_the_personal_block_only_to_the_presser(bot):
    bot.core.blocks["unrated"] = {"kind": "unrated", "month": "2026-12", "month_label": "декабрь 2026", "total": 2,
                                  "cards": [{**CARD, "id": 7}]}
    press(bot, 4242, "w:unrated", chat=GROUP)

    [reply] = bot.tg.sent()
    assert reply["ephemeral_message_parameters"] == {"callback_query_id": "q1"}
    assert "Декабрь 2026: без вашей оценки 2 карточки" in reply["text"] and "startapp=s7" in reply["text"]
    assert bot.core.events_sent == [{"kind": "summary_button", "tg_user_id": 4242}]

    bot.core.unlinked.add(5555)
    press(bot, 5555, "w:materials", chat=GROUP, query_id="q2")
    assert bot.tg.acks()[-1]["show_alert"] is True and len(bot.tg.sent()) == 1


def test_summary_button_answers_at_once_when_the_core_is_slow(bot):
    """Ответ на нажатие Telegram ждёт около 15 с: ядро не ответило вовремя, нажавший узнаёт об этом сразу."""
    bot.core.blocks["unrated"] = requests.Timeout("read timed out")
    press(bot, 4242, "w:unrated", chat=GROUP)

    [ack] = bot.tg.acks()
    assert ack["show_alert"] is True and "нажмите ещё раз" in ack["text"]
    assert bot.tg.sent() == []


def test_added_reaction_in_the_group_is_counted_and_a_removed_one_is_not(bot):
    def react(old, new, chat=GROUP):
        bot.handle({"update_id": 4, "message_reaction": {"chat": {"id": chat}, "message_id": 77,
                                                         "user": {"id": 4242}, "date": 0,
                                                         "old_reaction": old, "new_reaction": new}})

    react([], [{"type": "emoji", "emoji": "👍"}])
    react([{"type": "emoji", "emoji": "👍"}], [])
    react([], [{"type": "emoji", "emoji": "👍"}], chat=-100999)
    assert bot.core.events_sent == [{"kind": "bot_reaction", "tg_user_id": 4242, "chat_id": GROUP, "message_id": 77}]


# --- очередь сообщений -----------------------------------------------------------------------------------------------

SUMMARY = {"id": 9, "kind": "weekly_summary", "audience": "groups", "tg_user_id": None, "name": None,
           "payload": {"label": "7-13 декабря", "total": 51, "strong": 2, "useful": 12, "cards": [CARD],
                       "unpin": [{"chat_id": GROUP, "message_id": 70}]}}


def test_weekly_summary_is_posted_pinned_and_the_old_one_unpinned(bot):
    bot.core.outbox = [SUMMARY]
    bot.round()

    [posted] = bot.tg.made("upload:sendPhoto")
    assert posted["file"] == "week.jpg" and posted["chat_id"] == GROUP
    assert "Сигналы недели" in posted["caption"] and "51 новая карточка" in posted["caption"]
    assert 'emoji-id="' in posted["caption"]  # свои значки Telegram в группе
    buttons = posted["reply_markup"]["inline_keyboard"]
    assert buttons[0][0]["callback_data"] == "w:unrated" and buttons[0][0]["icon_custom_emoji_id"]
    assert bot.tg.made("pinChatMessage") == [{"chat_id": GROUP, "message_id": bot.tg.next_id,
                                              "disable_notification": True}]
    assert bot.tg.made("unpinChatMessage") == [{"chat_id": GROUP, "message_id": 70}]
    assert bot.core.outbox_results == [(9, "sent", {"posts": [{"chat_id": GROUP, "message_id": bot.tg.next_id}]})]


def test_summary_falls_back_to_plain_emoji_when_telegram_refuses_the_custom_ones(bot):
    calls = []

    def picky_upload(method, field, path, **params):
        calls.append(params)
        if "icon_custom_emoji_id" in str(params["reply_markup"]):
            raise TelegramError("Telegram sendPhoto: 400 BUTTON_ICON_INVALID")
        bot.tg.next_id += 1
        return {"message_id": bot.tg.next_id, "photo": [{"file_id": "week", "width": 1280, "height": 640}]}

    bot.tg.upload = picky_upload
    bot.core.outbox = [{**SUMMARY, "payload": {**SUMMARY["payload"], "unpin": []}}]
    bot.round()
    assert len(calls) == 2 and 'emoji-id="' not in calls[1]["caption"]
    assert bot.core.outbox_results[-1][1] == "sent"


NOTICE = {"id": 10, "kind": "material_outcome", "audience": "person", "tg_user_id": 4242, "name": "Мария",
          "payload": {"material_id": 3, "outcome": "accept:business",
                      "text": "материал №3 «Буровой подрядчик сменил владельца» взят на платформу: бизнес-лента."}}


def test_personal_notice_goes_to_the_private_chat_and_personally_into_the_group(bot):
    bot.tg.members[4242] = "member"
    bot.core.outbox = [NOTICE]
    bot.round()

    private, personal = bot.tg.sent()
    assert private["chat_id"] == 4242 and "Итог по вашему материалу" in private["text"]
    assert "Материал №3" in private["text"] and "@" not in private["text"]
    assert personal["chat_id"] == GROUP and personal["ephemeral_message_parameters"] == {"receiver_user_id": 4242}
    assert bot.core.outbox_results == [(10, "sent", {"private": "sent", "groups": [GROUP]})]


def test_notice_nowhere_to_deliver_is_closed_and_a_telegram_failure_is_retried(bot):
    bot.tg.fail_next_send = TelegramError("Telegram sendMessage: 403 Forbidden: bot can't initiate conversation")
    bot.core.outbox = [NOTICE]
    bot.round()
    assert bot.core.outbox_results[-1][1] == "undeliverable"

    bot.tg.fail_next_send = TelegramError("Telegram sendMessage: 500 Internal Server Error")
    bot.core.outbox = [NOTICE]
    bot.clock.now += 120
    bot.round()
    assert bot.core.outbox_results[-1][1] == "failed"


def test_private_copy_is_retried_and_the_group_is_not_written_twice(bot):
    # Копия в личку не дошла из-за сбоя, а личное в группе дошло: повтор, и в группу второй раз не пишется.
    bot.tg.members[4242] = "member"
    bot.tg.fail_next_send = TelegramError("Telegram sendMessage: 502 Bad Gateway")
    bot.core.outbox = [NOTICE]
    bot.round()
    assert bot.core.outbox_results[-1] == (10, "failed", {"private": "failed", "groups": [GROUP]})

    bot.core.outbox = [{**NOTICE, "done_groups": [GROUP]}]
    bot.clock.now += 120
    bot.round()
    assert [one["chat_id"] for one in bot.tg.sent()[-1:]] == [4242]
    assert bot.core.outbox_results[-1] == (10, "sent", {"private": "sent", "groups": [GROUP]})


def test_channel_kick_from_the_queue_is_done_by_the_channel(bot):
    bot.core.outbox = [{"id": 11, "kind": "channel_kick", "audience": "channel", "tg_user_id": None, "name": None,
                        "payload": {"tg_user_id": 5555}}]
    bot.round()
    assert bot.tg.made("banChatMember") == [{"chat_id": CHANNEL, "user_id": 5555}]
    assert bot.core.outbox_results == [(11, "sent", {})]


def test_round_survives_a_bug_in_one_part_and_still_does_the_other(bot):
    def broken(limit=10):
        raise KeyError("payload")

    bot.core.outbox_claim = broken
    bot.core.tasks = [{"op": "post", "signal_id": 41, "version": "v1", "post": CARD}]
    bot.round()  # не падает: иначе процесс бота встал бы в петлю перезапусков
    assert bot.core.done[-1][:3] == (41, "post", True)
