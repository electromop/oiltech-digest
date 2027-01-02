"""Ответ входа и проверки сессии: учётка и то, что интерфейсу нужно знать сразу. Один для сайта и кабинета."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi.encoders import jsonable_encoder

from oiltech_digest import api_access, cabinet_config, config, feedback_journal_api, notifications


def payload(user: dict[str, Any]) -> dict[str, Any]:
    """feedback_tab: открыта ли учётке вкладка «Обратная связь» (настройка контура ОС), по нему интерфейс прячет пункт
    меню у участника, которому вкладка закрыта. exchange_journal: открыт ли учётке раздел «Журнал обмена»
    (EXCHANGE_JOURNAL_USER_IDS). mac_collector: открыт ли блок «Сбор с Mac» (MAC_COLLECTOR_USER_IDS). notifications: запущен
    ли колокольчик (NOTIFICATIONS_SINCE). hypothesis_enabled: включён ли раздел «Гипотеза для Компании». display_name,
    society_id, theme: имя (без него автор показан почтой), общество, тема интерфейса. bot_username: бот кабинета для
    ссылок в Telegram (пусто: бот не настроен). signal_channel_url: заявка в канал сигналов (пусто: ссылки нет).
    timezone: часовой пояс человека (с устройства), по нему тихие часы бота. session_kind: кука сайта или токен
    кабинета."""
    return {"ok": True, "user": {
        **jsonable_encoder(user),
        "feedback_tab": feedback_journal_api.tab_open_to(user),
        "exchange_journal": api_access.exchange_journal_open_to(user),
        "mac_collector": api_access.mac_collector_open_to(user),
        "notifications": notifications.started(datetime.now(timezone.utc)) is not None,
        "hypothesis_enabled": bool(config.ISSUE_HYPOTHESIS_ENABLED),
        "bot_username": cabinet_config.TELEGRAM_BOT_USERNAME or None,
        "signal_channel_url": cabinet_config.signal_channel_url(),
    }}
