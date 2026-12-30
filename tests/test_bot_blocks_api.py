"""Личный блок по кнопкам сводки недели, события интереса от бота и часовой пояс учётки: только связанному номеру,
только свои данные и открытые поля, без почты."""

from fastapi.testclient import TestClient

from oiltech_digest import api
from tests.bot_support import MEMBER_TG, bot, channel, get, post, ready, issue  # noqa: F401: фикстуры
from tests.test_admission import _sql


def events(kind):
    from oiltech_digest.db import connection

    with connection.get_connection() as conn:
        return conn.execute("SELECT user_id, tg_user_id, signal_id FROM interest_events WHERE kind = %s ORDER BY id",
                            (kind,)).fetchall()


def test_unrated_block_counts_this_month_and_shows_the_top_three(bot):
    first = ready(bot["a"]["hi"], score=90)
    ready(bot["a"]["mid"], score=70)
    rated = ready(bot["a"]["low"], score=95)
    bot["colleague"].post("/api/signals/feedback", json={"signal_id": rated, "verdict": "approved", "comment": ""})
    _sql("UPDATE signals SET first_seen_at = '2026-09-20 10:00+03'")

    block = get("/api/external-worker/cabinet/block", tg_user_id=MEMBER_TG, kind="unrated").json()["block"]

    # Без оценки участника в сентябре: две карточки ленты и карточка радара фикстуры.
    assert block["month"] == "2026-09" and block["total"] == 3
    assert [card["id"] for card in block["cards"]][0] == first
    assert rated not in [card["id"] for card in block["cards"]]
    assert "@" not in str(block)


def test_materials_block_shows_own_materials_with_their_path(bot):
    from oiltech_digest import cabinet_materials

    cabinet_materials.submit({"id": bot["colleague"].id, "display_name": "Мария"},
                             {"kind": "event", "title": "Буровой подрядчик сменил владельца",
                              "description": "Сделка закрыта в ноябре, новый владелец обещает расширить флот.",
                              "companies": [], "verdict": "approved"})

    def mine():
        block = get("/api/external-worker/cabinet/block", tg_user_id=MEMBER_TG, kind="materials").json()["block"]
        assert block["total"] == 1 and block["materials"][0]["title"] == "Буровой подрядчик сменил владельца"
        return block["materials"][0]["status"], block["materials"][0]["state"]

    assert mine() == ("«Отбор» читает", "waiting")
    _sql("UPDATE signals SET otbor_decision = 'reject', reject_reason = 'old_event'"
         " WHERE id = (SELECT signal_id FROM colleague_materials)")
    assert mine() == ("«Отбор» не взял: Старое событие", "stopped")
    _sql("UPDATE signals SET otbor_decision = 'accept', reject_reason = NULL, signal_category = 'other'"
         " WHERE id = (SELECT signal_id FROM colleague_materials)")
    assert mine() == ("Без балла: раздел «Другое» не оценивают и в ленты не ставят", "skipped")
    _sql("UPDATE signals SET signal_category = 'technology', score = 74, score_band = 'strong'"
         " WHERE id = (SELECT signal_id FROM colleague_materials)")
    _sql("INSERT INTO signal_marks (signal_id, status) SELECT signal_id, 'digest' FROM colleague_materials")
    assert mine() == ("Идёт в выпуск", "waiting")
    _sql("UPDATE signals SET first_seen_at = '2026-08-20 12:00+03' WHERE id = (SELECT signal_id FROM colleague_materials)")
    assert mine() == ("В выпуске", "done")


def test_block_is_refused_to_an_unlinked_number(bot):
    assert get("/api/external-worker/cabinet/block", tg_user_id=5555, kind="unrated").status_code == 404


def test_bot_events_count_buttons_reactions_on_bot_messages_and_channel_reactions(channel):
    signal = ready(channel["a"]["hi"])
    _sql("INSERT INTO bot_messages (chat_id, message_id, kind) VALUES (-100500, 77, 'weekly_summary')")
    _sql("INSERT INTO channel_posts (signal_id, chat_id, message_id, status, reactions)"
         " VALUES (%s, -100777, 501, 'posted', 1)", (signal,))

    written = post("/api/external-worker/bot/events", {"events": [
        {"kind": "summary_button", "tg_user_id": MEMBER_TG},
        {"kind": "bot_reaction", "tg_user_id": 7777, "chat_id": -100500, "message_id": 77},
        {"kind": "bot_reaction", "tg_user_id": MEMBER_TG, "chat_id": -100500, "message_id": 78},  # не сообщение бота
        {"kind": "channel_reactions", "chat_id": -100777, "message_id": 501, "count": 3},
        {"kind": "made_up", "tg_user_id": MEMBER_TG},
    ]}).json()["written"]

    assert written == 4
    assert events("summary_button") == [(channel["colleague"].id, MEMBER_TG, None)]
    assert events("bot_reaction") == [(None, 7777, None)]
    assert events("channel_reaction") == [(None, None, signal), (None, None, signal)]


def test_material_card_in_the_group_counts_reactions_and_channel_reaction_growth_is_capped(channel):
    from oiltech_digest import bot_events

    signal = ready(channel["a"]["hi"])
    assert post("/api/external-worker/bot/messages", {"messages": [
        {"chat_id": -100500, "message_id": 90, "kind": "material_card", "ref": "12"},
        {"chat_id": -100500, "message_id": 91, "kind": "made_up"}]}).json()["written"] == 1
    _sql("INSERT INTO channel_posts (signal_id, chat_id, message_id, status, reactions)"
         " VALUES (%s, -100777, 501, 'posted', 0)", (signal,))

    written = post("/api/external-worker/bot/events", {"events": [
        {"kind": "bot_reaction", "tg_user_id": MEMBER_TG, "chat_id": -100500, "message_id": 90},
        {"kind": "channel_reactions", "chat_id": -100777, "message_id": 501, "count": 1_000_000}]}).json()["written"]
    assert written == 1 + bot_events.REACTIONS_PER_UPDATE
    assert len(events("channel_reaction")) == bot_events.REACTIONS_PER_UPDATE


def test_cabinet_sets_the_device_timezone_and_a_made_up_one_is_refused(bot):
    person = bot["colleague"]
    assert person.put("/api/profile", json={"timezone": "Asia/Vladivostok"}).json()["profile"]["timezone"] == \
        "Asia/Vladivostok"
    assert person.put("/api/profile", json={"timezone": "Mars/Base"}).status_code == 422
    assert person.put("/api/profile", json={"timezone": "../../etc/passwd"}).status_code == 422


def test_block_and_events_need_the_worker_token(bot):
    client = TestClient(api.app)
    assert client.get("/api/external-worker/cabinet/block",
                      params={"tg_user_id": MEMBER_TG, "kind": "unrated"}).status_code == 401
    assert client.post("/api/external-worker/bot/events", json={"events": []}).status_code == 401
