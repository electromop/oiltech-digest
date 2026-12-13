"""Бот кабинета с подставными Telegram и ядром: канал сигналов (посты, кнопки оценки, заявки, реакции), кнопки сводки
недели и реакции в группе, очередь сообщений (сводка недели, личные уведомления копией и лично)."""

import pytest

from oiltech_digest import tg_render
from oiltech_digest.tg_materials_bot import MaterialsBot, TelegramError
from tests.test_tg_materials_bot import GROUP, Clock, FakeCore, FakeTelegram

CHANNEL = -100777
BOT = "oiltech_test_bot"
CARD = {"id": 41, "title": "Буровой подрядчик получил контракт на 40 скважин", "theme": "Бурение",
        "theme_code": "drilling", "hashtag": "бурение", "score": 82, "band": "strong", "step": "сильный",
        "lead": "Сервисная компания выиграла тендер на бурение 40 скважин.", "url": "https://news.example.org/hi",
        "publisher": "World Oil", "image_url": None}


class Telegram(FakeTelegram):
    """Telegram, который умеет картинки: размеры присланной по адресу картинки, отказ по адресу, загрузку файла."""

    def __init__(self):
        super().__init__()
        self.picture = {"width": 1280, "height": 720}
        self.refuse = {}  # метод: ошибка, которой он ответит

    def call(self, method, http_timeout=30, **params):
        if method in self.refuse:
            self.calls.append((method, params))
            raise self.refuse[method]
        if method == "sendPhoto":
            self.calls.append((method, params))
            self.next_id += 1
            size = self.picture if str(params.get("photo", "")).startswith("http") else {"width": 1280, "height": 640}
            return {"message_id": self.next_id, "photo": [{"file_id": "small", "width": 90, "height": 60},
                                                          {"file_id": f"F{self.next_id}", **size}]}
        return super().call(method, http_timeout, **params)

    def upload(self, method, field, path, **params):
        if f"upload:{method}" in self.refuse:  # отказ загрузке файлом, не картинке по адресу
            raise self.refuse[f"upload:{method}"]
        self.calls.append((f"upload:{method}", {**params, "file": path.name}))
        self.next_id += 1
        return {"message_id": self.next_id, "photo": [{"file_id": f"cover-{path.stem}", "width": 1280,
                                                       "height": 640}]}

    def made(self, method):
        return [params for name, params in self.calls if name == method]


class Core(FakeCore):
    def __init__(self):
        super().__init__()
        self.tasks, self.done, self.events_sent, self.outbox, self.outbox_results = [], [], [], [], []
        self.answer = {"ok": True, "saved": True, "verdict": "approved", "label": "Полезный сигнал",
                       "removed": False, "repeat": False}
        self.blocks = {}

    def channel_tasks(self, limit=5):
        tasks, self.tasks = self.tasks, []
        return tasks

    def channel_done(self, signal_id, op, *, ok, chat_id=None, message_id=None, version=None):
        self.done.append((signal_id, op, ok, chat_id, message_id, version))

    def channel_press(self, tg_user_id, signal_id, verdict):
        if isinstance(self.answer, Exception):
            raise self.answer
        self.pressed = (tg_user_id, signal_id, verdict)
        return self.answer

    def events(self, events):
        self.events_sent += events

    def block(self, tg_user_id, kind):
        return self.blocks.get(kind)

    def outbox_claim(self, limit=10):
        items, self.outbox = self.outbox, []
        return items

    def outbox_done(self, item_id, status, result=None):
        self.outbox_results.append((item_id, status, result))


@pytest.fixture()
def bot():
    made = MaterialsBot(Telegram(), Core(), chat_ids=[GROUP], clock=Clock(), channel_id=CHANNEL)
    made.username = BOT
    return made


def press(bot, uid, data, *, chat=CHANNEL, query_id="q1"):
    bot.handle({"update_id": 1, "callback_query": {"id": query_id, "from": {"id": uid, "first_name": "Иван"},
                                                   "data": data,
                                                   "message": {"message_id": 501, "chat": {"id": chat}}}})


# --- канал: посты ----------------------------------------------------------------------------------------------------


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


def test_post_caption_has_the_title_first_and_only_open_fields(bot):
    caption = tg_render.channel_caption(CARD, BOT)
    lines = caption.split("\n")
    assert lines[0] == "<b>Буровой подрядчик получил контракт на 40 скважин</b>"
    assert lines[1] == "🏗 #бурение · 🟢 Сильный · 82 балла"
    assert "🤖 <i>Суть составила модель</i>" in caption
    assert '<a href="https://news.example.org/hi">World Oil</a>' in caption
    assert f'href="https://t.me/{BOT}?startapp=s41"' in caption and "@" not in caption
    keyboard = tg_render.channel_keyboard(41, BOT)["inline_keyboard"]
    assert [button["text"] for row in keyboard for button in row] == ["Сильный", "Полезный", "Наблюдать", "Шум", "Ещё"]
    assert keyboard[0][0] == {"text": "Сильный", "callback_data": "c:41:s", "style": "success"}
    assert keyboard[1][1] == {"text": "Ещё", "url": f"https://t.me/{BOT}?startapp=f41"}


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


def test_removal_deletes_the_post_and_an_old_one_is_marked_removed_without_buttons(bot):
    bot.core.tasks = [{"op": "remove", "signal_id": 41, "chat_id": CHANNEL, "message_id": 501}]
    bot.round()
    assert bot.tg.made("deleteMessage") == [{"chat_id": CHANNEL, "message_id": 501}]

    bot.tg.refuse["deleteMessage"] = TelegramError("Telegram deleteMessage: 400 message can't be deleted")
    bot.core.tasks = [{"op": "remove", "signal_id": 42, "chat_id": CHANNEL, "message_id": 502}]
    bot.round()
    [marked] = bot.tg.made("editMessageCaption")
    assert marked["caption"] == tg_render.REMOVED_CAPTION and marked["reply_markup"] == {"inline_keyboard": []}
    assert [one[:3] for one in bot.core.done] == [(41, "remove", True), (42, "remove", True)]


# --- канал: люди -----------------------------------------------------------------------------------------------------


def test_press_saves_through_the_core_and_answers_only_the_presser(bot):
    press(bot, 4242, "c:41:u")

    assert bot.core.pressed == (4242, 41, "approved")
    [ack] = bot.tg.acks()
    assert ack["text"] == "Оценка сохранена: «Полезный сигнал»"
    [reply] = bot.tg.sent()
    assert reply["ephemeral_message_parameters"] == {"callback_query_id": "q1"}
    assert reply["reply_markup"]["inline_keyboard"][0][0]["url"] == f"https://t.me/{BOT}?startapp=f41"


def test_press_without_link_offers_the_platform_and_a_gone_card_says_so(bot):
    bot.core.answer = {"ok": True, "saved": False, "reason": "unlinked"}
    press(bot, 5555, "c:41:s")
    assert "свяжите Telegram" in bot.tg.acks()[-1]["text"]
    assert "Профиль" in bot.tg.sent()[-1]["text"]

    bot.core.answer = {"ok": True, "saved": False, "reason": "gone"}
    press(bot, 4242, "c:41:s", query_id="q2")
    assert bot.tg.acks()[-1]["text"] == "Карточка снята с платформы" and len(bot.tg.sent()) == 1


def test_press_when_the_core_is_down_tells_the_presser(bot):
    bot.core.answer = ConnectionError("ядро недоступно")
    press(bot, 4242, "c:41:s")
    assert bot.tg.acks()[-1]["show_alert"] is True and bot.tg.sent() == []


def test_join_request_is_approved_only_for_a_linked_number(bot):
    def request(uid, chat=CHANNEL):
        bot.handle({"update_id": 2, "chat_join_request": {"chat": {"id": chat}, "from": {"id": uid},
                                                          "user_chat_id": uid, "date": 0}})

    request(4242)
    bot.core.unlinked.add(5555)
    request(5555)
    request(4242, chat=-100999)  # не наш канал

    assert bot.tg.made("approveChatJoinRequest") == [{"chat_id": CHANNEL, "user_id": 4242}]
    assert bot.tg.made("declineChatJoinRequest") == [{"chat_id": CHANNEL, "user_id": 5555}]
    assert bot.tg.sent()[-1]["chat_id"] == 5555 and "Профиль" in bot.tg.sent()[-1]["text"]
    assert bot.core.events_sent == [{"kind": "channel_join", "tg_user_id": 4242}]


def test_channel_reactions_go_to_the_core_as_a_count(bot):
    bot.handle({"update_id": 3, "message_reaction_count": {
        "chat": {"id": CHANNEL}, "message_id": 501, "date": 0,
        "reactions": [{"type": {"type": "emoji", "emoji": "👍"}, "total_count": 3},
                      {"type": {"type": "emoji", "emoji": "🔥"}, "total_count": 1}]}})
    assert bot.core.events_sent == [{"kind": "channel_reactions", "chat_id": CHANNEL, "message_id": 501, "count": 4}]


# --- группа --------------------------------------------------------------------------------------------------------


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


def test_added_reaction_in_the_group_is_counted_and_a_removed_one_is_not(bot):
    def react(old, new, chat=GROUP):
        bot.handle({"update_id": 4, "message_reaction": {"chat": {"id": chat}, "message_id": 77,
                                                         "user": {"id": 4242}, "date": 0,
                                                         "old_reaction": old, "new_reaction": new}})

    react([], [{"type": "emoji", "emoji": "👍"}])
    react([{"type": "emoji", "emoji": "👍"}], [])
    react([], [{"type": "emoji", "emoji": "👍"}], chat=-100999)
    assert bot.core.events_sent == [{"kind": "bot_reaction", "tg_user_id": 4242, "chat_id": GROUP, "message_id": 77}]


def test_history_in_the_group_is_a_personal_reply_to_a_personal_command(bot):
    bot.core.history_rows = [{"id": 3, "kind": "event", "title": "Материал", "verdict": "approved",
                              "status_label": "Принят на платформу", "created_at": "2026-12-01T10:00:00"}]
    bot.handle({"update_id": 5, "message": {"message_id": 0, "ephemeral_message_id": 99, "chat": {"id": GROUP,
                "type": "supergroup"}, "from": {"id": 4242, "first_name": "Иван"}, "text": "/history@oiltech_test_bot"}})

    [reply] = bot.tg.sent()
    assert reply["ephemeral_message_parameters"] == {"receiver_user_id": 4242}
    assert "История загрузок" in reply["text"]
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


def test_group_commands_are_declared_ephemeral(bot):
    from oiltech_digest.tg_materials_bot import configure_profile

    configure_profile(bot.tg)
    group_menu = [params for method, params in bot.tg.calls if method == "setMyCommands" and params.get("scope")]
    assert group_menu[0]["scope"] == {"type": "all_group_chats"}
    assert all(command["is_ephemeral"] for command in group_menu[0]["commands"])
