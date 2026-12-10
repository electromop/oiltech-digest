"""Бот кабинета с подставными Telegram и ядром: кнопка меню и инлайн-режим при старте, кнопка мини-приложения на
/start, «Отправить коллеге» инлайн-режимом только связанному номеру и только открытыми полями; несвязанному Telegram бот
отказывает во всём (личка, команды в группе, кнопки), обычную переписку группы не трогает."""

import pytest

from oiltech_digest import cabinet_config, tg_cabinet
from oiltech_digest.tg_materials_bot import MaterialsBot, TelegramError, configure_profile
from tests.test_tg_materials_bot import GROUP, Clock, FakeCore, FakeTelegram, press, say

CABINET = "https://platform.example.test/"
CARD = {"id": 15, "title": "Контракт на ГРП <на> 2027 год", "theme": "Бурение", "score": 82, "score_step": "сильный",
        "showcase": "business", "showcase_label": "Бизнес-лента"}


class CabinetCore(FakeCore):
    def __init__(self):
        super().__init__()
        self.cards = {(4242, 15): CARD}

    def shared_card(self, tg_user_id, signal_id):
        return self.cards.get((tg_user_id, signal_id))


@pytest.fixture()
def bot(monkeypatch):
    monkeypatch.setattr(cabinet_config, "CABINET_URL", CABINET)
    tg = FakeTelegram()
    tg.members[4242] = "member"
    made = MaterialsBot(tg, CabinetCore(), chat_ids=[GROUP], clock=Clock())
    made.username = "oiltech_test_bot"
    return made


def _inline(bot, query, user_id=4242):
    bot.handle({"update_id": 1, "inline_query": {"id": "q1", "from": {"id": user_id, "first_name": "Иван"},
                                                 "query": query, "offset": ""}})
    return [params for method, params in bot.tg.calls if method == "answerInlineQuery"][-1]


def test_startup_sets_the_menu_button_and_inline_mode(monkeypatch):
    monkeypatch.setattr(cabinet_config, "CABINET_URL", CABINET)
    tg = FakeTelegram()
    configure_profile(tg)
    calls = dict(tg.calls)
    assert calls["setChatMenuButton"]["menu_button"] == {"type": "web_app", "text": "Кабинет",
                                                         "web_app": {"url": CABINET}}
    assert calls["setMySettings"]["supports_inline_queries"] is True


def test_startup_names_the_bot_and_describes_the_cabinet(monkeypatch):
    # Имя и тексты профиля бот ставит себе сам при каждом запуске: правку в BotFather он бы затёр.
    monkeypatch.setattr(cabinet_config, "CABINET_URL", CABINET)
    tg = FakeTelegram()
    configure_profile(tg)
    calls = dict(tg.calls)
    assert calls["setMyName"] == {"name": "OilTech Digest"}
    assert calls["setMyShortDescription"]["short_description"].startswith("Кабинет платформы OilTech Digest")
    assert "Кнопка «Кабинет»" in calls["setMyDescription"]["description"]


class ProfileTelegram(FakeTelegram):
    """Подставной Telegram с заданными ответами и отказами на вызовы профиля бота."""

    def __init__(self, answers=None, refuse=()):
        super().__init__()
        self.answers, self.refuse = answers or {}, set(refuse)

    def call(self, method, http_timeout=30, **params):
        if method in self.refuse:
            self.calls.append((method, params))
            raise TelegramError(f"Telegram {method}: 429 Too Many Requests: retry after 35000")
        if method in self.answers:
            self.calls.append((method, params))
            return self.answers[method]
        return super().call(method, http_timeout=http_timeout, **params)


def test_startup_keeps_a_name_that_is_already_set(monkeypatch):
    # На частую смену имени Telegram отвечает долгим ожиданием: то же имя бот не ставит заново.
    monkeypatch.setattr(cabinet_config, "CABINET_URL", CABINET)
    tg = ProfileTelegram(answers={"getMyName": {"name": "OilTech Digest"}})
    configure_profile(tg)
    assert "setMyName" not in dict(tg.calls)
    assert "setMyDescription" in dict(tg.calls)


def test_a_refused_name_does_not_stop_the_rest_of_the_profile(monkeypatch):
    monkeypatch.setattr(cabinet_config, "CABINET_URL", CABINET)
    tg = ProfileTelegram(answers={"getMe": {"username": "oiltech_test_bot"}}, refuse={"getMyName", "setMyName"})
    assert configure_profile(tg) == "oiltech_test_bot"
    called = [method for method, _params in tg.calls]
    assert "setMyName" in called  # имя не прочиталось: бот всё равно пробует его поставить
    for method in ("setMyDescription", "setMyShortDescription", "setMyCommands", "setChatMenuButton", "setMySettings"):
        assert method in called, method


def test_without_a_cabinet_address_there_is_no_menu_button(monkeypatch):
    monkeypatch.setattr(cabinet_config, "CABINET_URL", "")
    tg = FakeTelegram()
    configure_profile(tg)
    assert "setChatMenuButton" not in dict(tg.calls)


def test_start_in_private_offers_the_cabinet_button(bot):
    bot.handle({"update_id": 2, "message": {"message_id": 5, "text": "/start", "chat": {"id": 4242, "type": "private"},
                                            "from": {"id": 4242, "first_name": "Иван"}}})
    sent = bot.tg.last()
    assert sent["reply_markup"] == {"inline_keyboard": [[{"text": "Открыть кабинет", "web_app": {"url": CABINET}}]]}
    # Пароль в Telegram не вводится: бот о нём и не говорит.
    assert sent["text"] == tg_cabinet.START_TEXT and "пароль" not in sent["text"]


def test_inline_share_gives_one_card_with_open_fields_and_a_cabinet_link(bot):
    answer = _inline(bot, "s15")
    assert answer["is_personal"] is True and answer["cache_time"] == 0
    [result] = answer["results"]
    text = result["input_message_content"]["message_text"]
    assert "Контракт на ГРП &lt;на&gt; 2027 год" in text and "Бизнес-лента · Бурение" in text
    assert "Балл: 82 (сильный)" in text
    assert "https://t.me/oiltech_test_bot?startapp=s15" in text
    assert result["reply_markup"]["inline_keyboard"][0][0]["url"] == "https://t.me/oiltech_test_bot?startapp=s15"
    assert "@" not in text


@pytest.mark.parametrize("query", ["s999", "hello", ""])
def test_unknown_or_odd_queries_of_a_linked_person_get_the_cabinet_button(bot, query):
    answer = _inline(bot, query)
    assert answer["results"] == []
    assert answer["button"] == {"text": "Открыть кабинет", "web_app": {"url": CABINET}}


def test_unlinked_inline_query_points_to_the_private_chat_with_the_way_in(bot):
    # Кабинет несвязанному всё равно откажет: кнопка ведёт в личку с ботом, где отказ сразу с «Открыть платформу».
    bot.core.unlinked.add(777)
    answer = _inline(bot, "s15", user_id=777)
    assert answer["results"] == []
    assert answer["button"] == {"text": "Как подключиться", "start_parameter": "join"}


def test_share_text_escapes_markup_and_skips_missing_fields():
    text = tg_cabinet.share_text({"id": 1, "title": "<b>x</b>", "theme": None, "score": None,
                                  "showcase_label": "Технологический радар"}, "https://t.me/b?startapp=s1")
    assert text.startswith("<b>&lt;b&gt;x&lt;/b&gt;</b>") and "Балл" not in text


# --- бот только для тех, кто есть на платформе ------------------------------------------------------------------------


def _sent(bot):
    return [params for method, params in bot.tg.calls if method == "sendMessage"]


def test_unlinked_telegram_gets_a_refusal_in_private_for_any_attempt(bot):
    bot.core.unlinked.add(4242)
    for text in ("/start", "/add", "/history", "просто текст"):
        say(bot, 4242, text, chat=4242)
    sent = _sent(bot)
    assert [item["text"] for item in sent] == [tg_cabinet.REFUSAL] * 4
    assert sent[0]["reply_markup"] == {"inline_keyboard": [[{"text": "Открыть платформу", "url": CABINET}]]}
    assert bot.core.saved == [] and not bot.dialogs


def test_unlinked_member_of_the_group_is_refused_briefly_and_the_reply_is_erased(bot):
    bot.core.unlinked.add(4242)
    command = say(bot, 4242, "/add")
    sent = _sent(bot)
    assert [item["text"] for item in sent] == [tg_cabinet.REFUSAL_SHORT]
    assert sent[0]["reply_parameters"]["message_id"] == command["message_id"]
    assert not bot.dialogs
    bot.clock.now += 10_000
    bot.tick()
    deleted = {params["message_id"] for method, params in bot.tg.calls if method == "deleteMessage"}
    assert command["message_id"] in deleted


def test_ordinary_group_chatter_is_not_checked_or_answered(bot):
    bot.core.unlinked.add(4242)
    say(bot, 4242, "Коллеги, всем привет")
    assert _sent(bot) == [] and bot.core.link_checks == []


def test_unlinked_button_press_gets_a_refusal_alert(bot):
    bot.core.unlinked.add(4242)
    press(bot, bot.tg, 4242, "m:4242:kind:link")
    acks = bot.tg.acks()
    assert acks[-1]["text"] == tg_cabinet.REFUSAL_SHORT and acks[-1]["show_alert"] is True


def test_core_down_means_refusal_and_is_not_remembered(bot):
    bot.core.link_error = RuntimeError("ядро недоступно")
    say(bot, 4242, "/add", chat=4242)
    assert _sent(bot)[-1]["text"] == tg_cabinet.REFUSAL
    bot.core.link_error = None
    say(bot, 4242, "/add", chat=4242)
    assert bot.dialogs


def test_link_answer_is_remembered_briefly(bot):
    say(bot, 4242, "/help", chat=4242)
    say(bot, 4242, "/help", chat=4242)
    assert bot.core.link_checks == [4242]
    bot.core.unlinked.add(4242)
    bot.clock.now += 301
    say(bot, 4242, "/help", chat=4242)
    assert _sent(bot)[-1]["text"] == tg_cabinet.REFUSAL
