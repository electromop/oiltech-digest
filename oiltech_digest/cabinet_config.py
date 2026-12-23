"""Настройки кабинета (платформа в телефонной раскладке и мини-приложение Telegram): вход по подписи Telegram, сессия
кабинета, ссылки скачивания, события интереса. Отдельно от config.py, чтобы тот не рос; .env читает он."""

from __future__ import annotations

import os

from oiltech_digest import config as _config  # noqa: F401  (загружает .env до чтения переменных ниже)


def _int(name: str, default: int, minimum: int = 0) -> int:
    try:
        return max(minimum, int(os.environ.get(name, str(default)).strip() or default))
    except ValueError:
        return default


# Номер бота кабинета (число до двоеточия в его токене). Ядро проверяет подпись данных запуска мини-приложения
# открытым ключом Telegram по строке «<номер бота>:WebAppData», токен бота живёт только на внешнем узле. 0: вход из
# Telegram не настроен, точка входа отвечает 503.
TELEGRAM_BOT_ID = _int("TELEGRAM_BOT_ID", 0)
# Имя бота без @: ссылка в кабинет https://t.me/<имя>?startapp=… (главное мини-приложение бота).
TELEGRAM_BOT_USERNAME = os.environ.get("TELEGRAM_BOT_USERNAME", "").strip().lstrip("@")
# Открытый ключ Telegram для проверки подписи (Ed25519, hex). По умолчанию боевой ключ из документации Mini Apps; в
# тестовой среде Telegram и в тестах свой.
TELEGRAM_INIT_DATA_PUBLIC_KEY = os.environ.get(
    "TELEGRAM_INIT_DATA_PUBLIC_KEY", "e7bf03a2fa4602af4580703d88dda5bb59f32ed8b02a56c187fe7d34caed242d",
).strip().lower()
# Подпись старше этого (секунды) не принимается.
TELEGRAM_INIT_DATA_MAX_AGE = _int("TELEGRAM_INIT_DATA_MAX_AGE", 3600, 60)
# Неудачных входов по подписи с одного адреса за час; сверх 429.
TELEGRAM_LOGIN_FAILURES_PER_IP_HOUR = _int("TELEGRAM_LOGIN_FAILURES_PER_IP_HOUR", 20, 1)
# Входов по подписи одного номера Telegram за час (удачных и нет): мини-приложение входит при каждом открытии.
TELEGRAM_LOGINS_PER_USER_HOUR = _int("TELEGRAM_LOGINS_PER_USER_HOUR", 60, 1)
# Срок токена кабинета, часы; считается от времени подписи Telegram, а не от входа: повтор той же подписи токен не
# продлевает.
CABINET_SESSION_HOURS = _int("CABINET_SESSION_HOURS", 12, 1)
# Код связки Telegram с учёткой: срок (секунды); подпись Telegram для связки не старше этого (секунды); неверных кодов
# с одного номера Telegram за час.
TELEGRAM_LINK_CODE_SECONDS = _int("TELEGRAM_LINK_CODE_SECONDS", 600, 60)
TELEGRAM_LINK_MAX_AGE = _int("TELEGRAM_LINK_MAX_AGE", 600, 60)
TELEGRAM_LINK_FAILURES_PER_HOUR = _int("TELEGRAM_LINK_FAILURES_PER_HOUR", 10, 1)
# Код связки без повторного пароля только в первые столько секунд после входа на сайт: чужой открытый браузер не даёт
# бессрочного входа из Telegram.
TELEGRAM_LINK_FRESH_LOGIN_SECONDS = int(os.getenv("TELEGRAM_LINK_FRESH_LOGIN_SECONDS", "900"))
# Материалы из кабинета на одну учётку: в час, в сутки и мегабайт файлов в сутки (каждый материал идёт в платный
# «Отбор», файлы ложатся на диск ядра).
CABINET_MATERIALS_PER_HOUR = _int("CABINET_MATERIALS_PER_HOUR", 20, 1)
CABINET_MATERIALS_PER_DAY = _int("CABINET_MATERIALS_PER_DAY", 100, 1)
CABINET_MATERIAL_MB_PER_DAY = _int("CABINET_MATERIAL_MB_PER_DAY", 200, 1)
# Одноразовая ссылка скачивания: срок (секунды) и сколько ссылок одной учётке за час.
DOWNLOAD_LINK_SECONDS = _int("DOWNLOAD_LINK_SECONDS", 300, 30)
DOWNLOAD_LINKS_PER_HOUR = _int("DOWNLOAD_LINKS_PER_HOUR", 30, 1)
# События интереса от клиента: пачка не больше стольких событий, учётке не больше стольких в минуту и в сутки;
# хранятся столько дней.
INTEREST_BATCH_MAX = _int("INTEREST_BATCH_MAX", 50, 1)
INTEREST_EVENTS_PER_MINUTE = _int("INTEREST_EVENTS_PER_MINUTE", 60, 1)
INTEREST_EVENTS_PER_DAY = _int("INTEREST_EVENTS_PER_DAY", 2000, 1)
INTEREST_RETENTION_DAYS = _int("INTEREST_RETENTION_DAYS", 365, 30)
# День запуска кабинета (ГГГГ-ММ-ДД) для «до и после запуска» в разделе «Интерес»; пусто: день первого события из
# кабинета или бота.
CABINET_LAUNCH_DATE = os.environ.get("CABINET_LAUNCH_DATE", "").strip()
# Попытки входа по подписи хранятся столько дней.
TELEGRAM_LOGIN_ATTEMPTS_RETENTION_DAYS = _int("TELEGRAM_LOGIN_ATTEMPTS_RETENTION_DAYS", 30, 1)
# Адрес кабинета (мини-приложения): читает бот на внешнем узле (.env.external-worker) для кнопки меню «Кабинет» и кнопки
# на /start. Пусто: кнопок нет, бот принимает материалы как раньше.
CABINET_URL = os.environ.get("CABINET_URL", "").strip()
# Канал сигналов: принятые с этого момента (ГГГГ-ММ-ДД или с временем; без пояса: по Москве) карточки с баллом от
# SIGNAL_CHANNEL_MIN_SCORE бот публикует в закрытый канал платформы. Пусто: канал выключен, ядро боту постов не даёт.
SIGNAL_CHANNEL_SINCE = os.environ.get("SIGNAL_CHANNEL_SINCE", "").strip()
# С какого балла новая карточка идёт в канал (вышедшие посты порог не трогает). Понижая его, сдвиньте и
# SIGNAL_CHANNEL_SINCE: иначе в канал разом уйдут все карточки с прежней даты, которые до нового порога дотягивают. Не
# ниже 61: с меньшим баллом пост снимается (signal_channel.KEEP_SCORE).
SIGNAL_CHANNEL_MIN_SCORE = _int("SIGNAL_CHANNEL_MIN_SCORE", 65, 61)
# Ссылка-приглашение в канал сигналов с заявкой на вступление (её создаёт владелец канала в Telegram). «Профиль»
# показывает её связанной учётке; бот одобряет заявку только связанному номеру. Пусто: ссылки в «Профиле» нет.
SIGNAL_CHANNEL_URL = os.environ.get("SIGNAL_CHANNEL_URL", "").strip()
# Закрытый канал сигналов на внешнем узле (-100…): бот публикует в него сильные и полезные карточки и отвечает на кнопки
# оценки под постами (бот администратор канала). Пусто: канала нет, остальное работает.
TG_SIGNAL_CHANNEL_ID = _int("TG_SIGNAL_CHANNEL_ID", 0, -(10 ** 15)) or None
# Нажатий кнопок оценки под постами канала с одной учётки за час: каждое пишет отметку и ставит разметку агентом ОС.
CHANNEL_PRESSES_PER_HOUR = _int("CHANNEL_PRESSES_PER_HOUR", 60, 1)
# Тихие часы бота по часовому поясу человека: личные уведомления ждут утра, посты канала идут без звука (по Москве).
QUIET_FROM, QUIET_TO = 22, 8


def signal_channel_url() -> str | None:
    """Ссылка на канал сигналов для интерфейса: только адрес Telegram по https, иначе None."""
    url = SIGNAL_CHANNEL_URL.strip()
    return url if url.startswith("https://t.me/") and len(url) <= 200 and " " not in url else None
