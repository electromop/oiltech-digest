"""Канал сигналов: точки ядра для бота. В канал уходят только сильные и полезные карточки витрин, каждая один раз и только
с открытыми полями; правка карточки правит пост, снятие с платформы убирает пост."""

from tests.bot_support import bot, channel, get, post, ready, reprint_check, issue  # noqa: F401: фикстуры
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
    assert card["band"] == "strong" and card["score"] == 82 and card["lead_by"] == "model"
    assert card["theme_code"] == "drilling" and card["hashtag"] == "бурение"
    assert card["lead"].startswith("Сервисная компания выиграла тендер")
    assert card["url"] == "https://news.example.org/hi"
    assert set(card) == {"id", "title", "theme_code", "hashtag", "score", "band", "lead", "lead_by", "url",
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


def test_feed_card_waits_for_a_completed_reprint_check_started_after_it_became_ready(channel):
    """Копию той же новости сверка перепечаток склеит раньше, чем дубль попадёт в канал. Не в счёт: сверка до
    готовности карточки и в минуту перед ней, упавшая, сухая, неполная (узкая полоса или пары сверх лимита) и та, где
    судья ошибся хоть на одной паре."""
    reprint_check(minutes_ago=30)
    signal = ready(channel["a"]["hi"], reprints_checked=False)
    reprint_check(minutes_ago=9.5)  # через полминуты после готовности: пары могли выбрать до неё
    assert tasks() == []

    for unfinished in ({"status": "failed"}, {"dry_run": True}, {"full_check": False}, {"errors": 2}):
        reprint_check(**unfinished)
    assert tasks() == []

    reprint_check()
    [task] = tasks()
    assert task["op"] == "post" and task["signal_id"] == signal


def test_feed_card_waits_for_a_check_started_after_its_scores(channel):
    """Готова карточка, когда записаны баллы второго вызова: к этому времени у статьи есть русский заголовок, по
    которому сверка узнаёт переписанную копию. Сверка после принятия, но до баллов, не в счёт."""
    signal = ready(channel["a"]["hi"], reprints_checked=False)
    _sql("UPDATE signals SET accepted_at = now() - interval '2 hours', scores_recipe = scores_recipe"
         " || jsonb_build_object('filled_at', now() - interval '10 minutes') WHERE id = %s", (signal,))
    reprint_check(minutes_ago=30)
    assert tasks() == []

    reprint_check()
    assert [task["signal_id"] for task in tasks()] == [signal]


def test_copy_glued_by_the_reprint_check_never_reaches_the_channel(channel):
    main = ready(channel["a"]["hi"], reprints_checked=False)
    copy = ready(channel["a"]["mid"], reprints_checked=False)
    assert tasks() == []

    # Сверка склеила копию с главной: сигнал копии стал дублем.
    _sql("UPDATE signals SET merged_into_signal_id = %s, merge_reason = 'перепечатка' WHERE id = %s", (main, copy))
    reprint_check()
    assert [task["signal_id"] for task in tasks()] == [main]


def test_radar_finding_does_not_wait_for_the_reprint_check(channel):
    """Сверка перепечаток смотрит только статьи ленты: находку радара ей ждать нечего."""
    signal = ready(channel["a"]["hi"], reprints_checked=False)
    _sql("UPDATE signals SET origin = 'radar' WHERE id = %s", (signal,))
    [task] = tasks()
    assert task["signal_id"] == signal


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


def test_post_waits_while_scores_are_recalculated_and_is_edited_after(channel):
    # «Не тот блок» или смена стадии ставят пересчёт баллов: пост не снимается навсегда, а ждёт и потом правится.
    signal = ready(channel["a"]["hi"])
    [task] = tasks()
    posted(signal, task["version"])

    _sql("UPDATE signals SET scores_stale_since = now(), score = 70 WHERE id = %s", (signal,))
    assert tasks() == []
    _sql("UPDATE signals SET scores_stale_since = NULL, score = 75 WHERE id = %s", (signal,))
    [edit] = tasks()
    assert edit["op"] == "edit" and edit["post"]["score"] == 75


def test_edit_that_telegram_keeps_refusing_stops_and_does_not_hold_new_posts(channel):
    signal = ready(channel["a"]["hi"])
    [task] = tasks()
    posted(signal, task["version"])
    _sql("UPDATE signals SET title_ru = 'Буровой подрядчик получил контракт на 60 скважин' WHERE id = %s", (signal,))
    for _attempt in range(5):
        [edit] = tasks()
        assert edit["op"] == "edit"
        assert post("/api/external-worker/channel/posts", {"signal_id": signal, "op": "edit", "ok": False}).status_code == 200
    assert tasks() == []

    fresh = ready(channel["a"]["mid"], band="useful", score=60)
    assert [(one["op"], one["signal_id"]) for one in tasks()] == [("post", fresh)]


def test_summary_written_by_a_person_is_marked_in_the_post(channel):
    signal = ready(channel["a"]["hi"], card_set_by={"summary": "human"})
    [task] = tasks()
    assert task["signal_id"] == signal and task["post"]["lead_by"] == "human"
