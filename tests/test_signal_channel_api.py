"""Канал сигналов: точки ядра для бота. В канал уходят только сильные и полезные карточки витрин, каждая один раз и только
с открытыми полями; правка карточки правит пост, снятие с платформы убирает пост."""

from tests.bot_support import bot, channel, get, post, ready, issue  # noqa: F401: фикстуры
from tests.test_admission import _sql


def tasks():
    response = get("/api/external-worker/channel/tasks", limit=10)
    assert response.status_code == 200, response.text
    return response.json()["tasks"]


def posted(signal_id, version, message_id=501):
    response = post("/api/external-worker/channel/posts", {"signal_id": signal_id, "op": "post", "ok": True,
                                                           "chat_id": -100777, "message_id": message_id,
                                                           "version": version})
    assert response.status_code == 200, response.text


def test_strong_ready_card_is_offered_once_with_open_fields_only(channel):
    signal = ready(channel["a"]["hi"])

    [task] = tasks()
    assert task["op"] == "post" and task["signal_id"] == signal and task["version"]
    card = task["post"]
    assert card["title"] == "Буровой подрядчик получил контракт на 40 скважин"
    assert card["band"] == "strong" and card["score"] == 82 and card["step"] == "сильный"
    assert card["theme_code"] == "drilling" and card["hashtag"] == "бурение"
    assert card["lead"].startswith("Сервисная компания выиграла тендер")
    assert card["url"] == "https://news.example.org/hi"
    assert set(card) == {"id", "title", "theme", "theme_code", "hashtag", "score", "band", "step", "lead", "url",
                         "publisher", "image_url"}
    assert "@" not in str(card)

    # Публикация взята: второй раз та же карточка не предлагается, пока бот не ответит.
    assert tasks() == []
    posted(signal, task["version"])
    assert tasks() == []


def test_watch_hidden_unready_and_earlier_cards_do_not_go_to_the_channel(channel):
    ready(channel["a"]["hi"], band="watch", score=55)
    rejected = ready(channel["a"]["mid"])
    _sql("UPDATE signals SET otbor_decision = 'reject' WHERE id = %s", (rejected,))
    ready(channel["a"]["low"], scores_recipe=None)
    ready(channel["a"]["nodate"], accepted_at="2025-12-31T12:00:00+03:00")

    assert tasks() == []


def test_channel_is_off_without_a_start_date(bot):
    ready(bot["a"]["hi"])
    assert tasks() == []


def test_edit_of_a_posted_card_edits_the_post_and_only_once(channel):
    signal = ready(channel["a"]["hi"])
    [task] = tasks()
    posted(signal, task["version"])

    _sql("UPDATE signals SET title_ru = 'Буровой подрядчик получил контракт на 60 скважин' WHERE id = %s", (signal,))
    [edit] = tasks()
    assert edit["op"] == "edit" and (edit["chat_id"], edit["message_id"]) == (-100777, 501)
    assert edit["post"]["title"] == "Буровой подрядчик получил контракт на 60 скважин"
    assert edit["version"] != task["version"]

    assert post("/api/external-worker/channel/posts", {"signal_id": signal, "op": "edit", "ok": True,
                                                       "version": edit["version"]}).status_code == 200
    assert tasks() == []


def test_card_taken_off_the_platform_removes_the_post_and_never_returns(channel):
    signal = ready(channel["a"]["hi"])
    [task] = tasks()
    posted(signal, task["version"])

    _sql("UPDATE signals SET otbor_decision = 'reject' WHERE id = %s", (signal,))
    [removal] = tasks()
    assert removal == {"op": "remove", "signal_id": signal, "chat_id": -100777, "message_id": 501}
    assert post("/api/external-worker/channel/posts", {"signal_id": signal, "op": "remove", "ok": True}).status_code == 200

    _sql("UPDATE signals SET otbor_decision = 'accept' WHERE id = %s", (signal,))
    assert tasks() == []


def test_card_that_falls_below_useful_is_removed(channel):
    signal = ready(channel["a"]["hi"])
    [task] = tasks()
    posted(signal, task["version"])

    _sql("UPDATE signals SET score_band = 'watch', score = 50 WHERE id = %s", (signal,))
    assert [one["op"] for one in tasks()] == ["remove"]


def test_failed_post_is_offered_again_but_not_forever(channel):
    signal = ready(channel["a"]["hi"])
    for _attempt in range(3):
        [task] = tasks()
        assert task["signal_id"] == signal
        assert post("/api/external-worker/channel/posts",
                    {"signal_id": signal, "op": "post", "ok": False}).status_code == 200
    assert tasks() == []


def test_channel_points_need_the_worker_token(channel):
    from fastapi.testclient import TestClient

    from oiltech_digest import api

    assert TestClient(api.app).get("/api/external-worker/channel/tasks").status_code == 401
