"""Бот «Материалы коллег» (NL) с подставными Telegram и ядром: шаги, свой цикл у каждого, отправка."""

import html
from pathlib import Path
import re

import pytest

from oiltech_digest import colleague_materials as cm
from oiltech_digest import config, signal_feedback
from oiltech_digest import tg_materials_bot as bot_module
from oiltech_digest.tg_materials_bot import CoreError, MaterialsBot, TelegramError

GROUP = -100500
ROOT = Path(__file__).resolve().parents[1]


class FakeTelegram:
    def __init__(self):
        self.calls = []
        self.next_id = 1000
        self.members = {}
        self.files = {}
        self.fail_next_send = None  # ошибка, которой ответит следующий sendMessage (лимит Telegram и т. п.)

    def call(self, method, http_timeout=30, **params):
        self.calls.append((method, params))
        if method == "sendMessage" and self.fail_next_send:
            error, self.fail_next_send = self.fail_next_send, None
            raise error
        if method == "sendMessage":
            self.next_id += 1
            return {"message_id": self.next_id, "chat": {"id": params.get("chat_id")}}
        if method == "getChatMember":
            status = self.members.get(params["user_id"])
            if status is None:
                raise TelegramError("Telegram getChatMember: 400 user not found")
            return {"status": status}
        return True

    def download(self, file_id):
        return self.files[file_id]

    def sent(self):
        return [params for method, params in self.calls if method == "sendMessage"]

    def last(self):
        return self.sent()[-1]

    def acks(self):
        return [params for method, params in self.calls if method == "answerCallbackQuery"]


class FakeCore:
    def __init__(self):
        self.saved = []
        self.error = None
        self.history_rows = []
        # Связка с учёткой платформы: по умолчанию номер связан, несвязанные перечислены здесь.
        self.unlinked = set()
        self.link_checks = []
        self.link_error = None

    def linked(self, tg_user_id):
        self.link_checks.append(tg_user_id)
        if self.link_error:
            raise self.link_error
        return tg_user_id not in self.unlinked

    def save(self, material, file):
        if self.error:
            raise self.error
        self.saved.append((material, file))
        return {"id": 12}

    def history(self, tg_user_id, limit=10, offset=0):
        return self.history_rows[offset:offset + limit], len(self.history_rows)


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture()
def env(monkeypatch):
    monkeypatch.setattr(config, "TG_MATERIALS_MAX_FILE_BYTES", 20 * 1024 * 1024)
    monkeypatch.setattr(config, "TG_MATERIALS_DIALOG_TTL_MINUTES", 30)
    tg, core, clock = FakeTelegram(), FakeCore(), Clock()
    bot = MaterialsBot(tg, core, chat_ids=[GROUP], clock=clock)
    bot.username = "oiltech_materials_bot"
    return bot, tg, core, clock


def user(uid, name="Иван"):
    return {"id": uid, "first_name": name, "is_bot": False, "username": f"u{uid}"}


_mid = iter(range(1, 10_000))


def say(bot, uid, text=None, *, chat=GROUP, reply_to=None, **extra):
    chat_obj = {"id": chat, "type": "private" if chat > 0 else "supergroup"}
    message = {"message_id": next(_mid), "chat": chat_obj, "from": user(uid), **extra}
    if text is not None:
        message["text"] = text
    if reply_to:
        message["reply_to_message"] = {"message_id": reply_to}
    bot.handle({"update_id": message["message_id"], "message": message})
    return message


def press(bot, tg, uid, data, *, chat=GROUP, message_id=None):
    bot.handle({"update_id": 1, "callback_query": {
        "id": f"q{len(tg.calls)}", "from": user(uid), "data": data,
        "message": {"message_id": message_id or tg.next_id, "chat": {"id": chat, "type": "supergroup"}},
    }})


def prompt_id(tg):
    return tg.next_id


def answer(bot, tg, uid, text=None, *, chat=None, **extra):
    """Ответ автора на вопрос бота: ввод материала идёт в личке, чат лички: номер автора."""
    return say(bot, uid, text, reply_to=prompt_id(tg), chat=chat or uid, **extra)


def walk_event(bot, tg, uid=1):
    """Ввод события целиком; возвращает номера сообщений автора (/add и ответы)."""
    sent = [say(bot, uid, "/add@oiltech_materials_bot", chat=uid)]
    press(bot, tg, uid, f"m:{uid}:kind:event", chat=uid)
    sent.append(answer(bot, tg, uid, "Татнефть выбрала подрядчика по ГРП"))
    sent.append(answer(bot, tg, uid, "Итог тендера: три года, объём вырос на 20 % — конкурент взял объём."))
    sent.append(answer(bot, tg, uid, "Татнефть, ТаграС"))
    press(bot, tg, uid, f"m:{uid}:verdict:watch_later", chat=uid)
    sent.append(answer(bot, tg, uid, "-"))
    return [message["message_id"] for message in sent]


def deleted(tg):
    return {params["message_id"] for method, params in tg.calls if method == "deleteMessage"}


def test_event_walkthrough_submits_and_leaves_only_final_card(env):
    bot, tg, core, _ = env
    first_bot_message = tg.next_id + 1
    user_messages = walk_event(bot, tg)
    card = tg.last()
    assert "Проверьте карточку" in card["text"] and "Наблюдать — рано, нужен следующий этап" in card["text"]

    press(bot, tg, 1, "m:1:send:", chat=1, message_id=tg.next_id)

    material, file = core.saved[0]
    assert file is None
    assert material["kind"] == "event" and material["companies"] == ["Татнефть", "ТаграС"]
    assert material["verdict"] == "watch_later" and material["verdict_comment"] is None
    assert (material["tg_chat_id"], material["tg_message_id"], material["tg_user_id"]) == (1, tg.next_id, 1)
    edits = [p for m, p in tg.calls if m == "editMessageText"]
    assert "Материал №12 принят на платформу" in edits[0]["text"]
    # После записи в группе остаётся только итоговая карточка: вопросы бота, /add и ответы автора стёрты.
    assert deleted(tg) == set(range(first_bot_message, tg.next_id)) | set(user_messages)
    assert bot.dialogs == {}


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


def test_continue_in_private_starts_the_input_right_away(env):
    bot, tg, _, _ = env
    say(bot, 1, "/start add", chat=1)
    assert bot.dialogs[(1, 1)].step == "kind" and "что вносим?" in tg.last()["text"]


def test_add_typed_as_an_ordinary_group_message_is_answered_and_erased(env):
    """Старый Telegram шлёт команду обычным сообщением: ответ тоже обычный, оба стираются через две минуты."""
    bot, tg, _, clock = env
    command = say(bot, 1, "/add")
    reply_id = tg.next_id
    assert "ephemeral_message_parameters" not in tg.last()
    clock.now += 125
    bot.tick()
    assert {command["message_id"], reply_id} <= deleted(tg)


def test_someone_elses_button_is_refused(env):
    bot, tg, _, _ = env
    say(bot, 1, "/add", chat=1)
    press(bot, tg, 2, "m:1:kind:event", chat=2)

    assert tg.acks()[-1]["show_alert"] is True
    assert "другого участника" in tg.acks()[-1]["text"]
    assert bot.dialogs[(1, 1)].step == "kind"


def test_group_chatter_does_not_move_the_private_input(env):
    bot, tg, _, _ = env
    say(bot, 1, "/add", chat=1)
    press(bot, tg, 1, "m:1:kind:event", chat=1)
    say(bot, 1, "просто реплика в чате")

    assert bot.dialogs[(1, 1)].step == "title" and "title" not in bot.dialogs[(1, 1)].data


def test_private_prompt_is_force_reply_without_mention(env):
    bot, tg, _, _ = env
    added = say(bot, 1, "/add", chat=1)
    press(bot, tg, 1, "m:1:kind:event", chat=1)

    prompt = tg.last()
    assert prompt["reply_markup"]["force_reply"] is True
    assert prompt["reply_parameters"]["message_id"] == added["message_id"]
    assert 'href="tg://user?id=1"' not in prompt["text"]  # в личке без упоминания


def test_invalid_answer_reasks_with_reason(env):
    bot, tg, _, _ = env
    say(bot, 1, "/add", chat=1)
    press(bot, tg, 1, "m:1:kind:link", chat=1)
    answer(bot, tg, 1, "не ссылка")

    assert bot.dialogs[(1, 1)].step == "url"
    assert "⚠️ Нужна ссылка" in tg.last()["text"]


def test_file_with_caption_takes_title_and_is_uploaded(env):
    bot, tg, core, _ = env
    tg.files["F1"] = b"%PDF"
    say(bot, 1, "/add", chat=1)
    press(bot, tg, 1, "m:1:kind:file", chat=1)
    file_message = answer(bot, tg, 1, document={"file_id": "F1", "file_name": "Обзор рынка ГРП.pdf", "file_size": 4},
                          caption="Обзор рынка ГРП за 9 месяцев")
    assert bot.dialogs[(1, 1)].step == "description"
    answer(bot, tg, 1, "Рынок ГРП вырос, у независимых подрядчиков доля 40 %, ценовое давление.")
    answer(bot, tg, 1, "-")
    press(bot, tg, 1, "m:1:verdict:background_material", chat=1)
    answer(bot, tg, 1, "Пригодится для дайджеста")
    press(bot, tg, 1, "m:1:send:", chat=1, message_id=tg.next_id)

    material, file = core.saved[0]
    assert file == ("Обзор рынка ГРП.pdf", b"%PDF")
    assert material["title"] == "Обзор рынка ГРП за 9 месяцев" and material["companies"] == []
    assert material["verdict_comment"] == "Пригодится для дайджеста"
    # Сообщение с файлом остаётся в группе: коллеги открывают файл там, итоговая карточка: ответ на него.
    assert file_message["message_id"] not in deleted(tg)
    final = next(params for method, params in tg.calls if method == "sendMessage" and "Проверьте карточку" in params["text"])
    assert final["reply_parameters"]["message_id"] == file_message["message_id"]


def test_cancel_clears_the_whole_input(env):
    bot, tg, _, _ = env
    added = say(bot, 1, "/add", chat=1)
    press(bot, tg, 1, "m:1:kind:event", chat=1)
    title = answer(bot, tg, 1, "Заголовок материала про сделку")

    press(bot, tg, 1, "m:1:cancel:", chat=1)

    assert {added["message_id"], title["message_id"]} <= deleted(tg)
    assert bot.dialogs == {}


def test_too_big_file_is_refused_before_download(env):
    bot, tg, _, _ = env
    say(bot, 1, "/add", chat=1)
    press(bot, tg, 1, "m:1:kind:file", chat=1)
    answer(bot, tg, 1, document={"file_id": "BIG", "file_name": "x.zip", "file_size": 50 * 1024 * 1024})

    assert bot.dialogs[(1, 1)].step == "file"
    assert "до 20 МБ" in tg.last()["text"]


def test_core_failure_keeps_dialog_for_retry(env):
    bot, tg, core, _ = env
    walk_event(bot, tg)
    core.error = CoreError("платформа недоступна (ConnectionError)", retryable=True)

    press(bot, tg, 1, "m:1:send:", chat=1, message_id=tg.next_id)

    assert "ещё раз" in tg.acks()[-1]["text"]
    assert (1, 1) in bot.dialogs
    core.error = None
    press(bot, tg, 1, "m:1:send:", chat=1, message_id=bot.dialogs[(1, 1)].card_id)
    assert len(core.saved) == 1 and bot.dialogs == {}


def test_account_limit_on_the_platform_is_shown_as_is_and_keeps_the_dialog(env):
    # Потолок материалов учётки (ядро отвечает 429): человек видит текст платформы и может отправить позже.
    bot, tg, core, _ = env
    walk_event(bot, tg)
    core.error = CoreError("Не больше 20 материалов в час. Попробуйте через 12 мин.", retryable=True)

    press(bot, tg, 1, "m:1:send:", chat=1, message_id=tg.next_id)

    alert = tg.acks()[-1]["text"]
    assert alert.startswith("Не сохранено: Не больше 20 материалов в час. Попробуйте через 12 мин. Нажмите")
    assert ".." not in alert and (1, 1) in bot.dialogs


def test_unexpected_error_does_not_stop_the_bot_and_tells_the_author(env):
    """Ошибка не от Telegram не роняет процесс: иначе Telegram пришлёт то же обновление после перезапуска
    и бот уйдёт в петлю перезапусков."""
    bot, tg, core, _ = env
    walk_event(bot, tg)
    core.error = KeyError("material")  # ответ ядра не той формы: не CoreError

    press(bot, tg, 1, "m:1:send:", chat=1, message_id=tg.next_id)

    assert "что-то пошло не так" in tg.acks()[-1]["text"].lower()
    assert (1, 1) in bot.dialogs  # ввод цел: можно нажать «Отправить» ещё раз


def test_question_not_sent_keeps_step_so_the_answer_can_be_repeated(env):
    """Telegram не принял следующий вопрос (лимит сообщений в группе): шаг не сдвигается, и тот же ответ
    на тот же вопрос, отправленный ещё раз, ведёт дальше."""
    bot, tg, _, _ = env
    say(bot, 1, "/add", chat=1)
    press(bot, tg, 1, "m:1:kind:event", chat=1)
    title_prompt = prompt_id(tg)
    tg.fail_next_send = TelegramError("Telegram sendMessage: 429 Too Many Requests: retry after 3")

    say(bot, 1, "Татнефть выбрала подрядчика по ГРП", reply_to=title_prompt, chat=1)

    dialog = bot.dialogs[(1, 1)]
    assert (dialog.step, dialog.prompt_id) == ("title", title_prompt)
    say(bot, 1, "Татнефть выбрала подрядчика по ГРП", reply_to=title_prompt, chat=1)
    assert bot.dialogs[(1, 1)].step == "description"


def test_double_press_after_success_does_not_resend(env):
    bot, tg, core, _ = env
    walk_event(bot, tg)
    card = tg.next_id
    press(bot, tg, 1, "m:1:send:", chat=1, message_id=card)
    press(bot, tg, 1, "m:1:send:", chat=1, message_id=card)

    assert len(core.saved) == 1
    assert "уже отправлен" in tg.acks()[-1]["text"]


def test_abandoned_dialog_expires(env):
    bot, tg, _, clock = env
    say(bot, 1, "/add", chat=1)
    press(bot, tg, 1, "m:1:kind:event", chat=1)
    clock.now += 31 * 60

    answer(bot, tg, 1, "Поздний заголовок материала")

    assert bot.dialogs == {}


def test_other_group_is_ignored_and_any_linked_person_is_served_in_private(env):
    # Чужая группа бота не слышит. В личке бот обслуживает любую связанную допущенную учётку: членство в рабочей группе
    # ничего не открывает и не нужно.
    bot, tg, _, _ = env
    say(bot, 1, "/add", chat=-100999)
    assert tg.sent() == []

    say(bot, 5, "/add", chat=5)
    assert (5, 5) in bot.dialogs
    assert "рабочей группы" not in tg.last()["text"]


def test_private_chat_needs_no_reply(env):
    bot, tg, _, _ = env
    tg.members[6] = "member"
    say(bot, 6, "/add", chat=6)
    press(bot, tg, 6, "m:6:kind:event", chat=6)
    say(bot, 6, "Заголовок в личке без ответа", chat=6)

    assert bot.dialogs[(6, 6)].step == "description"
    assert "force_reply" in tg.last()["reply_markup"]


def test_private_material_card_is_posted_to_the_group(env):
    """Материал, внесённый в личке, группа тоже видит: итоговая карточка уходит и туда, без кнопок."""
    bot, tg, core, _ = env
    tg.members[6] = "member"
    say(bot, 6, "/add", chat=6)
    press(bot, tg, 6, "m:6:kind:event", chat=6)
    say(bot, 6, "Газпром нефть заключила контракт на ГРП", chat=6)
    say(bot, 6, "Контракт на три года, объём работ вырос на четверть.", chat=6)
    say(bot, 6, "-", chat=6)
    press(bot, tg, 6, "m:6:verdict:approved", chat=6)
    say(bot, 6, "-", chat=6)

    press(bot, tg, 6, "m:6:send:", chat=6, message_id=tg.next_id)

    to_group = [params for params in tg.sent() if params["chat_id"] == GROUP]
    assert len(core.saved) == 1 and len(to_group) == 1
    assert "Материал №12 принят на платформу" in to_group[0]["text"] and to_group[0].get("reply_markup") is None


def _history_rows(count):
    return [{"id": n, "kind": "link", "title": f"Материал {n}", "verdict": "approved", "status": "accepted",
             "status_label": "Принят на платформу", "created_at": "2026-10-20T10:00:00"} for n in range(count, 0, -1)]


def test_history_shows_own_materials_with_status_and_pages(env):
    bot, tg, core, clock = env
    core.history_rows = _history_rows(12)

    say(bot, 1, "/history", chat=1)

    reply_id, page = tg.next_id, tg.last()
    assert "История загрузок" in page["text"] and "всего 12" in page["text"]
    assert "№12" in page["text"] and "№3" in page["text"] and "№2" not in page["text"]
    assert "Полезный сигнал" in page["text"] and "Принят на платформу" in page["text"]
    assert page["reply_markup"]["inline_keyboard"][0][0]["callback_data"] == "m:1:history:10"

    press(bot, tg, 1, "m:1:history:10", chat=1, message_id=reply_id)

    edit = [params for method, params in tg.calls if method == "editMessageText"][-1]
    assert edit["message_id"] == reply_id and "№2" in edit["text"] and "№1" in edit["text"]
    assert edit["reply_markup"] == {"inline_keyboard": []}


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


def test_command_for_another_bot_is_ignored(env):
    bot, tg, _, _ = env
    say(bot, 1, "/add@other_bot")
    assert tg.sent() == []


def test_help_lists_whole_scale(env):
    bot, tg, _, _ = env
    say(bot, 1, "/help")
    text = tg.last()["text"]
    for _value, _short, full in cm.VERDICTS:
        assert full.replace("/", "/") in text.replace("&quot;", '"')


def test_scale_is_the_radar_screen_scale():
    """«Идентично оценке платформы»: те же девять пунктов и подписи, что в форме ОС обеих витрин (#188)."""
    source = (ROOT / "frontend/src/features/signals/SignalFeedbackForm.tsx").read_text(encoding="utf-8")
    block = source.split("const VERDICT_LABELS", 1)[1].split("\n];", 1)[0]
    screen = [(v, label) for v, label in re.findall(r'value: "([a-z_]*)", label: "([^"]+)"', block) if v]

    assert screen == [(value, full) for value, _short, full in cm.VERDICTS]
    for value, _short, _full in cm.VERDICTS:
        assert signal_feedback._normalize_verdict(value) == value


def test_card_is_html_escaped():
    text = bot_module.card_text({"kind": "link", "title": "<b>x</b>", "description": "a & b", "url": "https://e.x/?a=1&b=2",
                                 "verdict": "approved"}, author="<script>", header="Проверьте карточку")
    assert "<b>x</b>" not in text and "&lt;b&gt;x&lt;/b&gt;" in text and "&lt;script&gt;" in text


def test_long_card_fits_telegram_message_limit():
    """Сообщение Telegram: до 4096 знаков после разбора HTML, в единицах UTF-16. Карточка с полями по
    максимуму туда не влезала: Telegram её не принимал, и ввод висел без объяснения."""
    data = {"kind": "link", "title": "з" * cm.TITLE_MAX, "description": "о" * cm.DESCRIPTION_MAX,
            "url": "https://example.com/" + "a" * (cm.URL_MAX - 20),
            "companies": [f"Компания {i} " + "к" * 80 for i in range(cm.COMPANIES_MAX)],
            "verdict": "approved", "verdict_comment": "м" * cm.COMMENT_MAX}

    text = bot_module.card_text(data, author="Иван Петров", header="Проверьте карточку")

    plain = html.unescape(re.sub(r"<[^>]+>", "", text))
    assert len(plain.encode("utf-16-le")) // 2 <= 4096
    assert "о" * 1500 in plain  # описание урезано, но не выброшено


def test_bot_profile_texts_fit_telegram_limits_and_say_who_the_bot_is_for():
    # Telegram принимает описание бота до 512 знаков, краткое описание до 120.
    from oiltech_digest import tg_materials_bot

    assert len(tg_materials_bot.DESCRIPTION) <= 512 and len(tg_materials_bot.SHORT_DESCRIPTION) <= 120
    assert len(tg_materials_bot.BOT_NAME) <= 64
    assert "Только для участников платформы" in tg_materials_bot.DESCRIPTION
    for text in (tg_materials_bot.BOT_NAME, tg_materials_bot.SHORT_DESCRIPTION, tg_materials_bot.DESCRIPTION):
        assert not re.search("[–—]", text), text  # профиль виден всем: без длинного и среднего тире

