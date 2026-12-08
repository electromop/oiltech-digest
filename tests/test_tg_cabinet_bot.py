"""Бот кабинета с подставными Telegram и ядром: кнопка меню и инлайн-режим при старте, кнопка мини-приложения на
/start, «Отправить коллеге» инлайн-режимом только связанному номеру и только открытыми полями."""

import pytest

from oiltech_digest import cabinet_config, tg_cabinet
from oiltech_digest.tg_materials_bot import MaterialsBot, configure_profile
from tests.test_tg_materials_bot import GROUP, Clock, FakeCore, FakeTelegram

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
    assert "почтой и паролем" in sent["text"]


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


@pytest.mark.parametrize("query, user_id", [("s15", 777), ("s999", 4242), ("hello", 4242), ("", 4242)])
def test_unlinked_unknown_or_odd_queries_get_nothing_but_the_cabinet_button(bot, query, user_id):
    answer = _inline(bot, query, user_id=user_id)
    assert answer["results"] == []
    assert answer["button"] == {"text": "Открыть кабинет", "web_app": {"url": CABINET}}


def test_share_text_escapes_markup_and_skips_missing_fields():
    text = tg_cabinet.share_text({"id": 1, "title": "<b>x</b>", "theme": None, "score": None,
                                  "showcase_label": "Технологический радар"}, "https://t.me/b?startapp=s1")
    assert text.startswith("<b>&lt;b&gt;x&lt;/b&gt;</b>") and "Балл" not in text
