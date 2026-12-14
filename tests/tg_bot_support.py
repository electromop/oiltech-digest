"""Подставные Telegram и ядро для тестов бота кабинета: канал сигналов, группа, очередь сообщений."""

import pytest

from oiltech_digest.tg_materials_bot import MaterialsBot
from tests.test_tg_materials_bot import GROUP, Clock, FakeCore, FakeTelegram

CHANNEL = -100777
BOT = "oiltech_test_bot"
CARD = {"id": 41, "title": "Буровой подрядчик получил контракт на 40 скважин", "theme_code": "drilling",
        "hashtag": "бурение", "score": 82, "band": "strong",
        "lead": "Сервисная компания выиграла тендер на бурение 40 скважин.", "lead_by": "model",
        "url": "https://news.example.org/hi", "publisher": "World Oil", "image_url": None}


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

    def channel_press(self, tg_user_id, signal_id, verdict, confirmed=False):
        if isinstance(self.answer, Exception):
            raise self.answer
        self.pressed = (tg_user_id, signal_id, verdict, confirmed)
        return self.answer

    def events(self, events):
        self.events_sent += events

    def block(self, tg_user_id, kind):
        found = self.blocks.get(kind)
        if isinstance(found, Exception):
            raise found
        return found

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
