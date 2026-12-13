"""Кнопки оценки под постом канала: нажатие пишет отметку обратной связи от связанной учётки нажавшего тем же путём, что
сайт; несвязанному и по снятой карточке отметки нет; нажатия и отметки видны в «Интересе»."""

from tests.bot_support import ADMIN_TG, MEMBER_TG, bot, channel, post, ready, issue  # noqa: F401: фикстуры
from tests.test_admission import _sql


def press(tg_user_id, signal_id, verdict, confirmed=False):
    response = post("/api/external-worker/channel/feedback",
                    {"tg_user_id": tg_user_id, "signal_id": signal_id, "verdict": verdict, "confirmed": confirmed})
    assert response.status_code == 200, response.text
    return response.json()


def marks(signal_id):
    from oiltech_digest.db import connection

    with connection.get_connection() as conn:
        return conn.execute("SELECT user_id, verdict, applied FROM signal_feedback_events WHERE signal_id = %s"
                            " ORDER BY id", (signal_id,)).fetchall()


def interest(kind):
    from oiltech_digest.db import connection

    with connection.get_connection() as conn:
        return conn.execute("SELECT user_id, place, signal_id FROM interest_events WHERE kind = %s ORDER BY id",
                            (kind,)).fetchall()


def test_member_press_writes_a_mark_like_the_site_without_actions(channel):
    signal = ready(channel["a"]["hi"])

    answer = press(MEMBER_TG, signal, "approved")

    assert answer["saved"] is True and answer["label"] == "Полезный сигнал" and answer["removed"] is False
    assert marks(signal) == [(channel["colleague"].id, "approved", False)]
    assert interest("channel_button") == [(channel["colleague"].id, "bot", signal)]
    assert interest("feedback_saved") == [(channel["colleague"].id, "bot", signal)]
    assert "@" not in str(answer)


def test_admin_noise_press_asks_to_confirm_and_then_removes_the_card_like_the_site(channel):
    # «Шум» администратора убирает карточку с платформы для всех: одно случайное касание в ленте так не делает.
    signal = ready(channel["a"]["hi"])

    assert press(ADMIN_TG, signal, "reject") == {"ok": True, "saved": False, "reason": "confirm"}
    assert marks(signal) == []

    answer = press(ADMIN_TG, signal, "reject", confirmed=True)
    assert answer["saved"] is True and answer["removed"] is True
    assert marks(signal) == [(channel["admin"].id, "reject", True)]


def test_member_noise_press_needs_no_confirmation(channel):
    signal = ready(channel["a"]["hi"])
    assert press(MEMBER_TG, signal, "reject")["saved"] is True


def test_unlinked_number_and_hidden_card_get_no_mark(channel):
    signal = ready(channel["a"]["hi"])

    assert press(5555, signal, "approved") == {"ok": True, "saved": False, "reason": "unlinked"}
    _sql("UPDATE signals SET otbor_decision = 'reject' WHERE id = %s", (signal,))
    assert press(MEMBER_TG, signal, "approved") == {"ok": True, "saved": False, "reason": "gone"}
    assert marks(signal) == []
    # Нажатие несвязанного номера в «Интересе» есть, без учётки (с номером Telegram); отметки нет.
    assert interest("channel_button") == [(None, "bot", signal)]


def test_same_press_again_does_not_double_the_mark(channel):
    signal = ready(channel["a"]["hi"])

    press(MEMBER_TG, signal, "approved")
    again = press(MEMBER_TG, signal, "approved")
    other = press(MEMBER_TG, signal, "watch_later")

    assert again["saved"] is True and again["repeat"] is True
    assert other["saved"] is True and other["repeat"] is False
    assert [row[1] for row in marks(signal)] == ["approved", "watch_later"]


def test_only_the_four_channel_verdicts_are_taken(channel):
    signal = ready(channel["a"]["hi"])
    response = post("/api/external-worker/channel/feedback",
                    {"tg_user_id": MEMBER_TG, "signal_id": signal, "verdict": "merge_duplicate"})
    assert response.status_code == 422


def test_too_many_presses_in_an_hour_are_not_taken(channel, monkeypatch):
    from oiltech_digest import cabinet_config

    monkeypatch.setattr(cabinet_config, "CHANNEL_PRESSES_PER_HOUR", 2)
    signal = ready(channel["a"]["hi"])
    assert press(MEMBER_TG, signal, "approved")["saved"] is True
    assert press(MEMBER_TG, signal, "watch_later")["saved"] is True
    assert press(MEMBER_TG, signal, "strong_signal") == {"ok": True, "saved": False, "reason": "limit"}
    assert len(marks(signal)) == 2
