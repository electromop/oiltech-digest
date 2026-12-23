"""Канал сигналов на стороне бота с подставными Telegram и ядром: посты (картинка, обложка, правка, снятие, повтор без
второго поста, ночью без звука), кнопки оценки, заявки на вступление (и при недоступном ядре), исключение из канала,
реакции."""

import pytest

from oiltech_digest import tg_channel, tg_render
from oiltech_digest.tg_materials_bot import TelegramError, TelegramOffline
from tests.tg_bot_support import BOT, CARD, CHANNEL, bot, press  # noqa: F401: фикстура bot

# --- посты -----------------------------------------------------------------------------------------------------------


def test_post_goes_with_the_theme_cover_and_the_cover_is_uploaded_once(bot):
    bot.core.tasks = [{"op": "post", "signal_id": 41, "version": "v1", "post": CARD},
                      {"op": "post", "signal_id": 42, "version": "v2", "post": {**CARD, "id": 42}}]
    bot.round()

    [upload] = bot.tg.made("upload:sendPhoto")
    assert upload["file"] == "drilling.jpg" and upload["chat_id"] == CHANNEL
    [again] = bot.tg.made("sendPhoto")
    assert again["photo"] == "cover-drilling"  # вторая карточка темы: та же обложка, без загрузки
    assert [(one[0], one[1], one[2], one[3], one[5]) for one in bot.core.done] == [
        (41, "post", True, CHANNEL, "v1"), (42, "post", True, CHANNEL, "v2")]


def test_own_picture_is_used_and_a_poor_one_is_swapped_for_the_cover(bot):
    bot.core.tasks = [{"op": "post", "signal_id": 41, "version": "v1",
                       "post": {**CARD, "image_url": "https://news.example.org/a.jpg"}}]
    bot.round()
    assert bot.tg.made("sendPhoto")[0]["photo"] == "https://news.example.org/a.jpg"
    assert bot.tg.made("upload:editMessageMedia") == []

    bot.tg.picture = {"width": 300, "height": 200}
    bot.core.tasks = [{"op": "post", "signal_id": 43, "version": "v3",
                       "post": {**CARD, "id": 43, "image_url": "https://news.example.org/tiny.jpg"}}]
    bot.round()
    [swap] = bot.tg.made("upload:editMessageMedia")
    assert swap["file"] == "drilling.jpg" and swap["media"]["type"] == "photo"
    assert bot.core.done[-1][:3] == (43, "post", True)


def test_picture_refused_by_telegram_goes_as_the_cover(bot):
    bot.tg.picture = None
    bot.tg.refuse["sendPhoto"] = TelegramError("Telegram sendPhoto: 400 failed to get HTTP URL content")
    bot.core.tasks = [{"op": "post", "signal_id": 41, "version": "v1",
                       "post": {**CARD, "image_url": "https://news.example.org/gone.jpg"}}]
    bot.round()
    assert bot.tg.made("upload:sendPhoto")[0]["file"] == "drilling.jpg"
    assert bot.core.done == [(41, "post", True, CHANNEL, bot.tg.next_id, "v1")]


def test_failed_post_is_reported_so_the_core_offers_it_again(bot):
    def broken_upload(*_args, **_params):
        raise TelegramError("Telegram sendPhoto: 500 Internal")

    bot.tg.upload = broken_upload
    bot.core.tasks = [{"op": "post", "signal_id": 41, "version": "v1", "post": CARD}]
    bot.round()
    assert bot.core.done == [(41, "post", False, None, None, None)]


def test_post_offered_again_after_a_lost_answer_is_not_published_twice(bot):
    # Ответ ядру о посте не дошёл, и ядро предложило ту же карточку снова: бот отвечает прежним номером.
    bot.core.tasks = [{"op": "post", "signal_id": 41, "version": "v1", "post": CARD}]
    bot.round()
    first = bot.core.done[-1][4]
    bot.core.tasks = [{"op": "post", "signal_id": 41, "version": "v1", "post": CARD}]
    bot.round()
    assert len(bot.tg.made("upload:sendPhoto")) + len(bot.tg.made("sendPhoto")) == 1
    assert [one[4] for one in bot.core.done] == [first, first]


def test_posts_at_night_go_without_sound(bot, monkeypatch):
    monkeypatch.setattr(tg_channel, "_night", lambda: True)
    bot.core.tasks = [{"op": "post", "signal_id": 41, "version": "v1", "post": CARD}]
    bot.round()
    assert bot.tg.made("upload:sendPhoto")[0]["disable_notification"] is True

    monkeypatch.setattr(tg_channel, "_night", lambda: False)
    bot.core.tasks = [{"op": "post", "signal_id": 42, "version": "v2", "post": {**CARD, "id": 42}}]
    bot.round()
    assert "disable_notification" not in bot.tg.made("sendPhoto")[-1]


def test_edit_changes_the_caption_and_unchanged_text_still_counts(bot):
    bot.core.tasks = [{"op": "edit", "signal_id": 41, "chat_id": CHANNEL, "message_id": 501, "version": "v2",
                       "post": {**CARD, "title": "Подрядчик получил контракт на 60 скважин"}}]
    bot.round()
    [edit] = bot.tg.made("editMessageCaption")
    assert edit["message_id"] == 501 and "60 скважин" in edit["caption"]
    assert bot.core.done == [(41, "edit", True, None, None, "v2")]

    bot.tg.refuse["editMessageCaption"] = TelegramError("Telegram editMessageCaption: 400 message is not modified")
    bot.core.tasks = [{"op": "edit", "signal_id": 41, "chat_id": CHANNEL, "message_id": 501, "version": "v3",
                       "post": CARD}]
    bot.round()
    assert bot.core.done[-1] == (41, "edit", True, None, None, "v3")


def test_edit_puts_the_buttons_of_the_card_from_the_task(bot):
    """Правка ставит подпись и кнопки карточки из задачи (оценка и «Ещё» ведут к ней), картинку поста не трогает. Так
    пост склеенной копии, перешедший к главной копии группы, начинает вести к главной."""
    bot.core.tasks = [{"op": "edit", "signal_id": 77, "chat_id": CHANNEL, "message_id": 501, "version": "v2",
                       "post": {**CARD, "id": 77, "title": "Подрядчик пробурит 40 скважин на шельфе за два года"}}]
    bot.round()
    [edit] = bot.tg.made("editMessageCaption")
    assert edit["message_id"] == 501 and "на шельфе за два года" in edit["caption"]
    buttons = [button for row in edit["reply_markup"]["inline_keyboard"] for button in row]
    assert {button["callback_data"].split(":")[1] for button in buttons if "callback_data" in button} == {"77"}
    assert [button["url"] for button in buttons if "url" in button] == [f"https://t.me/{BOT}?startapp=f77"]
    assert bot.tg.made("editMessageMedia") == [] and bot.tg.made("upload:editMessageMedia") == []
    assert bot.core.done == [(77, "edit", True, None, None, "v2")]


def test_edit_refused_by_telegram_is_reported_as_a_failed_attempt(bot):
    bot.tg.refuse["editMessageCaption"] = TelegramError("Telegram editMessageCaption: 400 Bad Request: CHAT_ADMIN_REQUIRED")
    bot.core.tasks = [{"op": "edit", "signal_id": 41, "chat_id": CHANNEL, "message_id": 501, "version": "v2",
                       "post": CARD}, {"op": "move", "signal_id": 42}]
    bot.round()
    assert bot.core.done == [(41, "edit", False, None, None, None)]  # чужое действие пропущено, бот жив


def _gone_silent(bot, method):
    """Telegram пропал посреди круга: запрос method падает, и на getMe тоже ответа нет."""
    for one in (method, "getMe"):
        bot.tg.refuse[one] = TelegramOffline("Telegram недоступен: ConnectionError")


@pytest.mark.parametrize("task, method", [
    ({"op": "edit", "signal_id": 41, "chat_id": CHANNEL, "message_id": 501, "version": "v2", "post": CARD},
     "editMessageCaption"),
    ({"op": "remove", "signal_id": 41, "chat_id": CHANNEL, "message_id": 501}, "deleteMessage"),
    ({"op": "post", "signal_id": 41, "version": "v1", "post": CARD}, "upload:sendPhoto"),
], ids=["edit", "remove", "post"])
def test_lost_connection_is_not_reported_as_a_refusal_and_stops_the_round(bot, task, method):
    """Обрыв связи не отказ Telegram: ядру бот не отвечает (ответ засчитал бы попытку), и остальные задачи круга ждут
    следующего. Снятие при этом не превращается в подпись «снята»."""
    _gone_silent(bot, method)
    bot.core.tasks = [task, {"op": "remove", "signal_id": 42, "chat_id": CHANNEL, "message_id": 502}]
    bot.channel.sync()

    assert bot.core.done == []
    assert {"chat_id": CHANNEL, "message_id": 502} not in bot.tg.made("deleteMessage")
    assert [edit for edit in bot.tg.made("editMessageCaption") if edit["caption"] == tg_render.REMOVED_CAPTION] == []


_EDIT = {"op": "edit", "chat_id": CHANNEL, "message_id": 501, "version": "v2", "post": CARD}
_REMOVE = {"op": "remove", "chat_id": CHANNEL, "message_id": 502}


@pytest.mark.parametrize("lost, method, rest, done", [
    (_EDIT, "editMessageCaption", _REMOVE, [(42, "remove", True)]),
    (_REMOVE, "deleteMessage", _EDIT, [(42, "edit", True)]),
    ({"op": "post", "version": "v1", "post": CARD}, "upload:sendPhoto", _REMOVE,
     [(41, "post", False), (42, "remove", True)]),
], ids=["edit", "remove", "post"])
def test_a_single_lost_request_is_not_an_attempt_and_does_not_hold_the_rest(bot, lost, method, rest, done):
    """Запрос оборвался, а Telegram отвечает: правка и снятие придут в следующий круг, ядру бот о них не говорит, и
    свежий пост не остаётся в канале с подписью «снята». Публикация освобождается сразу. Остальные задачи идут."""
    bot.tg.refuse[method] = TelegramOffline("Telegram недоступен: ReadTimeout")
    bot.core.tasks = [{**lost, "signal_id": 41}, {**rest, "signal_id": 42}]
    bot.round()

    assert [one[:3] for one in bot.core.done] == done
    assert [edit for edit in bot.tg.made("editMessageCaption") if edit["caption"] == tg_render.REMOVED_CAPTION] == []


def test_failure_while_telegram_answers_counts_as_an_attempt_and_does_not_hold_the_rest(bot):
    """Telegram жив, а на эту правку раз за разом отвечает ошибкой: попытка засчитана (иначе правка повторялась бы
    вечно и держала канал), и следующая задача круга идёт."""
    bot.tg.refuse["editMessageCaption"] = TelegramError("Telegram editMessageCaption: 500 Internal Server Error")
    bot.core.tasks = [{"op": "edit", "signal_id": 41, "chat_id": CHANNEL, "message_id": 501, "version": "v2",
                       "post": CARD}, {"op": "remove", "signal_id": 42, "chat_id": CHANNEL, "message_id": 502}]
    bot.round()

    assert [one[:3] for one in bot.core.done] == [(41, "edit", False), (42, "remove", True)]


def test_without_telegram_the_bot_takes_nothing_from_the_core(bot):
    """Взятая у ядра публикация или сообщение очереди уже тратит попытку: пока Telegram не отвечает, бот ничего не
    берёт, а связь вернулась, и берёт всё."""
    bot.tg.refuse["getMe"] = TelegramOffline("Telegram недоступен: ConnectionError")
    bot.core.tasks = [{"op": "post", "signal_id": 41, "version": "v1", "post": CARD}]
    bot.core.outbox = [{"id": 7, "audience": "channel", "payload": {"tg_user_id": 4242}}]
    bot.round()
    assert len(bot.core.tasks) == 1 and len(bot.core.outbox) == 1

    del bot.tg.refuse["getMe"]
    bot.round()
    assert bot.core.done[-1][:3] == (41, "post", True)
    assert bot.core.outbox_results == [(7, "sent", {})]


def test_removal_deletes_the_post_and_an_old_one_is_marked_removed_without_buttons(bot):
    bot.core.tasks = [{"op": "remove", "signal_id": 41, "chat_id": CHANNEL, "message_id": 501}]
    bot.round()
    assert bot.tg.made("deleteMessage") == [{"chat_id": CHANNEL, "message_id": 501}]

    bot.tg.refuse["deleteMessage"] = TelegramError(
        "Telegram deleteMessage: 400 Bad Request: message can't be deleted for everyone")
    bot.core.tasks = [{"op": "remove", "signal_id": 42, "chat_id": CHANNEL, "message_id": 502}]
    bot.round()
    [marked] = bot.tg.made("editMessageCaption")
    assert marked["caption"] == tg_render.REMOVED_CAPTION and marked["reply_markup"] == {"inline_keyboard": []}
    assert [one[:3] for one in bot.core.done] == [(41, "remove", True), (42, "remove", True)]


# --- люди ------------------------------------------------------------------------------------------------------------


def test_press_saves_through_the_core_and_answers_only_the_presser(bot):
    press(bot, 4242, "c:41:u")

    assert bot.core.pressed == (4242, 41, "approved", False)
    [ack] = bot.tg.acks()
    assert ack["text"] == "Оценка сохранена: «Полезный сигнал»"
    [reply] = bot.tg.sent()
    assert reply["ephemeral_message_parameters"] == {"callback_query_id": "q1"}
    assert reply["reply_markup"]["inline_keyboard"][0][0]["url"] == f"https://t.me/{BOT}?startapp=f41"
    assert bot.tg.made("deleteMessage") == []  # личное сообщение (номер 0): стирать нечего


def test_press_without_link_offers_the_platform_a_gone_card_says_so_and_the_limit_too(bot):
    bot.core.answer = {"ok": True, "saved": False, "reason": "unlinked"}
    press(bot, 5555, "c:41:s")
    assert "свяжите Telegram" in bot.tg.acks()[-1]["text"]
    assert "Профиль" in bot.tg.sent()[-1]["text"]

    bot.core.answer = {"ok": True, "saved": False, "reason": "gone"}
    press(bot, 4242, "c:41:s", query_id="q2")
    assert bot.tg.acks()[-1]["text"] == "Карточка снята с платформы" and len(bot.tg.sent()) == 1

    bot.core.answer = {"ok": True, "saved": False, "reason": "limit"}
    press(bot, 4242, "c:41:s", query_id="q3")
    assert "Слишком много оценок" in bot.tg.acks()[-1]["text"] and len(bot.tg.sent()) == 1


def test_admin_noise_is_confirmed_by_a_second_press_in_a_personal_message(bot):
    bot.core.answer = {"ok": True, "saved": False, "reason": "confirm"}
    press(bot, 4343, "c:41:n")
    assert bot.core.pressed == (4343, 41, "reject", False)
    [question] = bot.tg.sent()
    assert question["ephemeral_message_parameters"] == {"callback_query_id": "q1"}
    assert "для всех" in question["text"]
    assert question["reply_markup"]["inline_keyboard"][0][0]["callback_data"] == "c:41:N"

    bot.core.answer = {"ok": True, "saved": True, "verdict": "reject", "label": "Шум", "removed": True, "repeat": False}
    press(bot, 4343, "c:41:N", query_id="q2")
    assert bot.core.pressed == (4343, 41, "reject", True)
    assert "убрана" in bot.tg.acks()[-1]["text"]


def test_press_when_the_core_is_down_tells_the_presser(bot):
    bot.core.answer = ConnectionError("ядро недоступно")
    press(bot, 4242, "c:41:s")
    assert bot.tg.acks()[-1]["show_alert"] is True and bot.tg.sent() == []
    press(bot, 4242, "c:41", query_id="q2")  # данные кнопки без оценки: просто ответ на нажатие
    assert len(bot.tg.acks()) == 2


def _request(bot, uid, chat=CHANNEL):
    bot.handle({"update_id": 2, "chat_join_request": {"chat": {"id": chat}, "from": {"id": uid},
                                                      "user_chat_id": uid, "date": 0}})


def test_join_request_is_approved_only_for_a_linked_number(bot):
    _request(bot, 4242)
    bot.core.unlinked.add(5555)
    _request(bot, 5555)
    _request(bot, 4242, chat=-100999)  # не наш канал

    assert bot.tg.made("approveChatJoinRequest") == [{"chat_id": CHANNEL, "user_id": 4242}]
    assert bot.tg.made("declineChatJoinRequest") == [{"chat_id": CHANNEL, "user_id": 5555}]
    assert bot.tg.sent()[-1]["chat_id"] == 5555 and "Профиль" in bot.tg.sent()[-1]["text"]
    assert bot.core.events_sent == [{"kind": "channel_join", "tg_user_id": 4242}]


def test_join_request_waits_while_the_core_is_down_and_is_decided_later(bot):
    bot.core.link_error = ConnectionError("ядро недоступно")
    _request(bot, 4242)
    assert bot.tg.made("approveChatJoinRequest") == [] and bot.tg.made("declineChatJoinRequest") == []

    bot.core.link_error = None
    bot.round()
    assert bot.tg.made("approveChatJoinRequest") == [{"chat_id": CHANNEL, "user_id": 4242}]
    assert bot.channel.pending_joins == {}


def test_kick_removes_the_number_and_lets_it_apply_again(bot):
    assert bot.channel.kick(4242) == "sent"
    assert bot.tg.made("banChatMember") == [{"chat_id": CHANNEL, "user_id": 4242}]
    assert bot.tg.made("unbanChatMember") == [{"chat_id": CHANNEL, "user_id": 4242, "only_if_banned": True}]

    bot.tg.refuse["banChatMember"] = TelegramError("Telegram banChatMember: 400 Bad Request: PARTICIPANT_ID_INVALID")
    assert bot.channel.kick(5555) == "sent"  # номера в канале и не было
    bot.tg.refuse["banChatMember"] = TelegramError("Telegram banChatMember: 403 Forbidden: not enough rights")
    assert bot.channel.kick(5555) == "undeliverable"


def test_channel_reactions_go_to_the_core_as_a_count(bot):
    bot.handle({"update_id": 3, "message_reaction_count": {
        "chat": {"id": CHANNEL}, "message_id": 501, "date": 0,
        "reactions": [{"type": {"type": "emoji", "emoji": "👍"}, "total_count": 3},
                      {"type": {"type": "emoji", "emoji": "🔥"}, "total_count": 1}]}})
    assert bot.core.events_sent == [{"kind": "channel_reactions", "chat_id": CHANNEL, "message_id": 501, "count": 4}]
