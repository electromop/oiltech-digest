"""Канал сигналов: точки ядра для бота. В канал уходят только сильные и полезные карточки витрин, каждая один раз и только
с открытыми полями; правка карточки правит пост, снятие с платформы убирает пост; пост склеенной копии идёт за главной
копией группы."""

import pytest

from oiltech_digest import cabinet_config, cli, config, signal_channel
from oiltech_digest.tg_channel import Channel
from oiltech_digest.tg_materials_bot import TelegramError, TelegramOffline
from tests.bot_support import bot, channel, get, post, ready, reprint_check, issue  # noqa: F401: фикстуры
from tests.digest_user_path_support import set_card
from tests.test_admission import _sql
from tests.tg_bot_support import BOT, CHANNEL, Telegram


def tasks():
    response = get("/api/external-worker/channel/tasks", limit=10)
    assert response.status_code == 200, response.text
    return response.json()["tasks"]


def posted(signal_id, version, message_id=501):
    response = post("/api/external-worker/channel/posts", {"signal_id": signal_id, "op": "post", "ok": True,
                                                           "chat_id": -100777, "message_id": message_id,
                                                           "version": version})
    assert response.status_code == 200, response.text


def published(channel, article):
    """Карточка статьи ушла в канал: бот опубликовал её пост (сообщение 501)."""
    signal = ready(channel["a"][article])
    [task] = tasks()
    posted(signal, task["version"])
    return signal


def glue(copy, main):
    """Сверка перепечаток склеила копию с главной копией группы: сигнал копии стал дублем корня."""
    _sql("UPDATE signals SET merged_into_signal_id = %s, merge_reason = 'перепечатка' WHERE id = %s", (main, copy))


def answer(task):
    """Бот сделал, что велено, и ответил ядру."""
    body = {"signal_id": task["signal_id"], "op": task["op"], "ok": True}
    if task["op"] == "edit":
        body["version"] = task["version"]
    response = post("/api/external-worker/channel/posts", body)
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


def test_card_goes_to_the_channel_from_the_minimum_score_of_the_setting(channel, monkeypatch):
    monkeypatch.setattr(cabinet_config, "SIGNAL_CHANNEL_MIN_SCORE", 68)
    signal = ready(channel["a"]["hi"], band="useful", score=67.9)
    assert tasks() == []

    _sql("UPDATE signals SET score = 68 WHERE id = %s", (signal,))
    [task] = tasks()
    assert task["op"] == "post" and task["signal_id"] == signal


def test_moved_score_bounds_edit_the_posts_and_do_not_remove_them(channel, monkeypatch):
    """Сдвиг границ ступеней сделал карточку вышедшего поста «наблюдать»: бот правит подпись. Снимает пост балл ниже 61,
    а не название ступени."""
    signal = published(channel, "hi")
    _sql("UPDATE signals SET score = 63, score_band = 'useful' WHERE id = %s", (signal,))
    [task] = tasks()
    answer(task)
    monkeypatch.setattr(config, "SIGNAL_SCORE_BANDS", (70, 65, 50))
    cli.main(["refresh-score-bands", "--apply"])

    [edit] = tasks()
    assert edit["op"] == "edit" and (edit["post"]["score"], edit["post"]["band"]) == (63, "watch")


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

    glue(copy, main)
    reprint_check()
    assert [task["signal_id"] for task in tasks()] == [main]


def test_post_of_a_copy_follows_the_new_main_instead_of_a_second_post(channel):
    """Позже пришла более полная копия той же новости и стала главной: пост копии остаётся на месте и правится под
    главную (её номер, заголовок, ссылка и кнопки), а главная не выходит вторым постом. Строка поста переходит к главной
    с новым счётом попыток правки, у копии остаётся след снятого поста (по нему копия снова не уходит)."""
    copy = published(channel, "hi")
    _sql("UPDATE channel_posts SET attempts = 2 WHERE signal_id = %s", (copy,))  # две правки Telegram не принял
    main = ready(channel["a"]["mid"], title_ru="Подрядчик пробурит 40 скважин на шельфе за два года")
    glue(copy, main)

    [edit] = tasks()
    assert edit["op"] == "edit" and edit["signal_id"] == main
    assert (edit["chat_id"], edit["message_id"]) == (-100777, 501)
    assert edit["post"]["id"] == main
    assert edit["post"]["title"] == "Подрядчик пробурит 40 скважин на шельфе за два года"
    assert edit["post"]["url"] == "https://news.example.org/mid"
    assert _sql("SELECT signal_id, message_id, status, attempts FROM channel_posts ORDER BY signal_id") == [
        (copy, None, "removed", 0), (main, 501, "posted", 0)]

    answer(edit)
    assert tasks() == []


def test_copy_unglued_after_its_post_moved_does_not_go_out_again(channel):
    """Склейку сняли, когда пост уже перешёл к главной (отмена «Дубля», расклейка командой): копия новым постом не
    выходит, пост остаётся у главной. Бот помнит этот пост под номером копии и ответил бы номером чужого сообщения."""
    copy = published(channel, "hi")
    main = ready(channel["a"]["mid"])
    glue(copy, main)
    [edit] = tasks()
    answer(edit)

    _sql("UPDATE signals SET merged_into_signal_id = NULL, merge_reason = NULL WHERE id = %s", (copy,))
    assert tasks() == []


def test_post_telegram_gave_up_on_stays_with_the_copy_and_the_main_goes_out_itself(channel):
    """Пост копии, с которым Telegram не справился EDIT_ATTEMPTS раз подряд, ядро больше не ведёт: к главной он не
    переходит, и главная выходит своим постом, как раньше."""
    copy = published(channel, "hi")
    _sql("UPDATE channel_posts SET attempts = %s WHERE signal_id = %s", (signal_channel.EDIT_ATTEMPTS, copy))
    main = ready(channel["a"]["mid"])
    glue(copy, main)

    assert [(task["op"], task["signal_id"]) for task in tasks()] == [("post", main)]


def test_post_does_not_wait_for_scores_the_new_main_will_never_get(channel):
    """Главная решена до «Отбора» (история): баллов второго вызова ей не положено, ждать нечего. Пост сразу идёт за ней,
    а не висит с текстом скрытой копии."""
    copy = published(channel, "hi")
    main = ready(channel["a"]["mid"])
    _sql("UPDATE signals SET otbor_decision = NULL, card_recipe = NULL, scores_recipe = NULL WHERE id = %s", (main,))
    glue(copy, main)

    [edit] = tasks()
    assert edit["op"] == "edit" and edit["signal_id"] == main

    # Балл без ступени поставлен по прежней шкале: подписать пост нечем, он уходит из канала.
    _sql("UPDATE signals SET score_band = NULL WHERE id = %s", (main,))
    [removal] = tasks()
    assert removal["op"] == "remove" and removal["signal_id"] == main


@pytest.mark.parametrize("unready", [
    "scores_recipe = NULL, score_band = NULL, score = 0",
    "card_recipe = NULL",
    "scores_stale_since = now()",
], ids=["no-scores", "no-card", "rescoring"])
def test_post_waits_for_the_new_main_to_be_ready_and_then_follows_it(channel, unready):
    """Главная видна на витрине, но ещё без баллов, без «Карточки» или с пересчётом баллов: пост ждёт, ни правки, ни
    снятия. Главная готова: пост правится под неё."""
    copy = published(channel, "hi")
    main = ready(channel["a"]["mid"])
    _sql(f"UPDATE signals SET {unready} WHERE id = %s", (main,))
    glue(copy, main)
    assert tasks() == []

    set_card(main, card_recipe={"agent": "signal_card"}, scores_recipe={"agent": "signal_scores"},
             scores_stale_since=None, score_band="useful", score=64)
    [edit] = tasks()
    assert edit["op"] == "edit" and edit["signal_id"] == main and edit["post"]["band"] == "useful"
    assert (edit["chat_id"], edit["message_id"]) == (-100777, 501)


@pytest.mark.parametrize("hidden, back", [
    ("score_band = 'watch', score = 55", "score_band = 'useful', score = 64"),
    ("archived_at = now()", "archived_at = NULL"),
    ("otbor_decision = 'reject'", "otbor_decision = 'accept'"),
], ids=["watch", "archived", "rejected"])
def test_post_is_removed_when_the_new_main_is_not_shown(channel, hidden, back):
    """Главная ниже «полезного», в архиве или отклонена: событие уходит из канала, как карточка с витрины, и снятый
    пост не возвращается."""
    copy = published(channel, "hi")
    main = ready(channel["a"]["mid"])
    _sql(f"UPDATE signals SET {hidden} WHERE id = %s", (main,))
    glue(copy, main)

    [removal] = tasks()
    assert removal == {"op": "remove", "signal_id": main, "chat_id": -100777, "message_id": 501}
    answer(removal)

    _sql(f"UPDATE signals SET {back} WHERE id = %s", (main,))
    assert tasks() == []


def test_two_posted_copies_glued_to_a_new_main_the_earliest_post_follows_it(channel):
    """Обе копии успели выйти в канал: за главной идёт пост, опубликованный раньше (по времени, а не по номеру
    карточки), второй снимается как дубль."""
    later = ready(channel["a"]["hi"])
    earlier = ready(channel["a"]["mid"])
    versions = {task["signal_id"]: task["version"] for task in tasks()}
    posted(later, versions[later], message_id=501)
    posted(earlier, versions[earlier], message_id=502)
    _sql("UPDATE channel_posts SET posted_at = now() - interval '1 hour' WHERE signal_id = %s", (earlier,))
    main = ready(channel["a"]["low"])
    glue(later, main)
    glue(earlier, main)

    found = {task["op"]: task for task in tasks()}
    assert set(found) == {"remove", "edit"}
    assert found["remove"] == {"op": "remove", "signal_id": later, "chat_id": -100777, "message_id": 501}
    assert found["edit"]["signal_id"] == main and found["edit"]["post"]["id"] == main
    assert (found["edit"]["chat_id"], found["edit"]["message_id"]) == (-100777, 502)

    answer(found["remove"])
    answer(found["edit"])
    assert tasks() == []


@pytest.mark.parametrize("main_row", ["posted", "pending", "removed"])
def test_post_of_a_copy_is_removed_when_the_main_has_its_own_row(channel, main_row):
    """У главной своя строка в канале (её пост вышел, публикация взята ботом или пост был снят): пост копии к ней не
    переходит, а снимается как дубль."""
    copy = published(channel, "hi")
    main = ready(channel["a"]["mid"])
    [task] = tasks()
    if main_row != "pending":
        posted(main, task["version"], message_id=502)
    if main_row == "removed":
        _sql("UPDATE channel_posts SET status = 'removed', removed_at = now() WHERE signal_id = %s", (main,))
    glue(copy, main)

    assert tasks() == [{"op": "remove", "signal_id": copy, "chat_id": -100777, "message_id": 501}]


def test_radar_finding_waits_for_the_reprint_check_and_a_colleague_material_does_not(channel):
    """Сверка смотрит статьи ленты и находки радара: повтор ленты не должен выйти постом. Материал коллеги она не
    смотрит, ему ждать нечего."""
    radar = ready(channel["a"]["hi"], reprints_checked=False)
    material = ready(channel["a"]["mid"], reprints_checked=False)
    _sql("UPDATE signals SET origin = 'radar' WHERE id = %s", (radar,))
    _sql("UPDATE signals SET origin = 'material' WHERE id = %s", (material,))
    [task] = tasks()
    assert task["signal_id"] == material
    posted(material, task["version"], message_id=901)

    reprint_check()
    [task] = tasks()
    assert task["signal_id"] == radar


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


def test_post_is_removed_when_the_score_falls_below_61(channel):
    signal = ready(channel["a"]["hi"])
    [task] = tasks()
    posted(signal, task["version"])

    _sql("UPDATE signals SET score = 60.9 WHERE id = %s", (signal,))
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

    fresh = ready(channel["a"]["mid"], band="useful", score=72)
    assert [(one["op"], one["signal_id"]) for one in tasks()] == [("post", fresh)]


class _Core:
    """Ядро глазами бота, без сети: те же точки, что у CoreClient."""

    def channel_tasks(self, limit=5):
        return get("/api/external-worker/channel/tasks", limit=limit).json()["tasks"]

    def channel_done(self, signal_id, op, **answer):
        assert post("/api/external-worker/channel/posts", {"signal_id": signal_id, "op": op, **answer}).status_code == 200


def test_waiting_edit_survives_an_outage_of_telegram(channel):
    """Telegram не отвечает дольше, чем EDIT_ATTEMPTS кругов бота: пост, который ждал правки, не заморожен, и бот
    правит его, как только связь вернулась."""
    signal = published(channel, "hi")
    _sql("UPDATE signals SET title_ru = 'Буровой подрядчик получил контракт на 60 скважин' WHERE id = %s", (signal,))
    telegram = Telegram()
    line = Channel(telegram, _Core(), chat_id=CHANNEL, bot_username=BOT, telegram_error=TelegramError)

    for method in ("editMessageCaption", "getMe"):
        telegram.refuse[method] = TelegramOffline("Telegram недоступен: ConnectionError")
    for _round in range(signal_channel.EDIT_ATTEMPTS + 1):
        line.sync()
    assert _sql("SELECT attempts, edited_at FROM channel_posts") == [(0, None)]
    telegram.refuse.clear()
    line.sync()

    assert _sql("SELECT attempts, edited_at IS NOT NULL FROM channel_posts") == [(0, True)]
    assert "60 скважин" in telegram.made("editMessageCaption")[-1]["caption"]


def test_summary_written_by_a_person_is_marked_in_the_post(channel):
    signal = ready(channel["a"]["hi"], card_set_by={"summary": "human"})
    [task] = tasks()
    assert task["signal_id"] == signal and task["post"]["lead_by"] == "human"
