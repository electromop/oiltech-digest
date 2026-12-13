"""Бот кабинета (тот же бот, что принимает материалы): кнопка меню «Кабинет», кнопка мини-приложения на /start и
«Отправить коллеге» через инлайн-режим.

«Отправить коллеге»: мини-приложение зовёт switchInlineQuery("s<номер>"), Telegram открывает выбор чата и вставляет
запрос боту; бот отвечает одной карточкой: заголовок, витрина, тема, балл со ступенью и ссылка в кабинет
(https://t.me/<бот>?startapp=s<номер>, главное мини-приложение). Поля берёт у ядра только для связанного номера
(bot_api), почты и текстов обратной связи в сообщении нет. Несвязанному: пусто и кнопка «Как подключиться»: она
открывает личку с ботом, где отказ сразу с «Открыть платформу» (связка делается в разделе «Профиль» на сайте платформы)."""

from __future__ import annotations

import html
import logging
import re
from typing import Any

import requests

from oiltech_digest import cabinet_config

logger = logging.getLogger(__name__)

MENU_TEXT = "Кабинет"
START_TEXT = ("Кабинет платформы: лента сигналов, оценка, материалы и выпуски. Откройте его кнопкой ниже или кнопкой "
              "«Кабинет» рядом с полем ввода.")
# Бот только для тех, кто уже есть на платформе: несвязанному Telegram он отказывает во всём.
REFUSAL = ("Бот работает только для участников платформы OilTech Digest. Сначала зарегистрируйтесь или войдите на "
           "платформе, затем в разделе «Профиль» нажмите «Связать Telegram». После этого бот и кабинет откроются.")
REFUSAL_SHORT = "Только для участников платформы: свяжите Telegram в разделе «Профиль» на сайте платформы."
SHARE_QUERY = re.compile(r"s(\d{1,12})")
INLINE_PLACEHOLDER = "номер карточки"


def cabinet_url() -> str:
    return cabinet_config.CABINET_URL


def card_link(bot_username: str, signal_id: int) -> str:
    """Ссылка в кабинет на карточку: главное мини-приложение бота с параметром запуска."""
    return f"https://t.me/{bot_username}?startapp=s{int(signal_id)}"


def configure(tg: Any) -> None:
    """Кнопка меню «Кабинет» (мини-приложение на домене платформы) и инлайн-режим для «Отправить коллеге». Сбой
    настройки бота не роняет: в журнал, работа с материалами продолжается."""
    url = cabinet_url()
    if url:
        try:
            tg.call("setChatMenuButton", menu_button={"type": "web_app", "text": MENU_TEXT, "web_app": {"url": url}})
        except Exception as exc:  # noqa: BLE001 - кнопка меню не главное в работе бота
            logger.warning("tg_cabinet_menu_failed error=%s", exc)
    try:
        tg.call("setMySettings", supports_inline_queries=True, inline_query_placeholder=INLINE_PLACEHOLDER)
    except Exception as exc:  # noqa: BLE001 - старый Bot API или запрет: инлайн-режим включают в BotFather
        logger.warning("tg_cabinet_inline_settings_failed error=%s (включите инлайн-режим в BotFather)", exc)


def start_markup() -> dict[str, Any] | None:
    """Кнопка мини-приложения под ответом на /start в личном чате."""
    url = cabinet_url()
    if not url:
        return None
    return {"inline_keyboard": [[{"text": "Открыть кабинет", "web_app": {"url": url}}]]}


def refusal_markup() -> dict[str, Any] | None:
    """Под отказом несвязанному: обычная ссылка на платформу (вход, регистрация, «Связать Telegram»)."""
    url = cabinet_url()
    if not url:
        return None
    return {"inline_keyboard": [[{"text": "Открыть платформу", "url": url}]]}


def share_text(card: dict[str, Any], link: str) -> str:
    """Сообщение «Отправить коллеге»: только открытые поля карточки и ссылка в кабинет."""
    parts = [f"<b>{html.escape(str(card.get('title') or ''))}</b>"]
    place = " · ".join(item for item in (card.get("showcase_label"), card.get("theme")) if item)
    if place:
        parts.append(html.escape(place))
    if card.get("score") is not None:
        step = f" ({html.escape(str(card['score_step']))})" if card.get("score_step") else ""
        parts.append(f"Балл: {int(card['score'])}{step}")
    parts.append(f'<a href="{html.escape(link)}">Открыть в кабинете</a>')
    return "\n".join(parts)


def _no_results(tg: Any, inline_query: dict[str, Any], *, linked: bool) -> None:
    if linked:
        url = cabinet_url()
        button = {"text": "Открыть кабинет", "web_app": {"url": url}} if url else None
    else:
        button = {"text": "Как подключиться", "start_parameter": "join"}
    tg.call("answerInlineQuery", inline_query_id=inline_query["id"], results=[], cache_time=0, is_personal=True,
            button=button)


def _linked(core: Any, tg_user_id: int) -> bool:
    try:
        return bool(tg_user_id) and bool(core.linked(tg_user_id))
    except requests.RequestException as exc:
        logger.warning("tg_cabinet_person_failed error=%s", type(exc).__name__)
        return False


def answer_inline(tg: Any, core: Any, inline_query: dict[str, Any], *, bot_username: str) -> None:
    """Ответ на инлайн-запрос «s<номер>»: одна карточка связанному номеру; связанному без карточки пусто с кнопкой
    кабинета; несвязанному пусто с кнопкой в личку, где бот объяснит путь через платформу."""
    match = SHARE_QUERY.fullmatch(str(inline_query.get("query") or "").strip())
    tg_user_id = int((inline_query.get("from") or {}).get("id") or 0)
    if not _linked(core, tg_user_id):
        _no_results(tg, inline_query, linked=False)
        return
    if not match or not bot_username:
        _no_results(tg, inline_query, linked=True)
        return
    try:
        card = core.shared_card(tg_user_id, int(match.group(1)))
    except requests.RequestException as exc:
        logger.warning("tg_cabinet_card_failed error=%s", type(exc).__name__)
        card = None
    if card is None:
        _no_results(tg, inline_query, linked=True)
        return
    link = card_link(bot_username, int(card["id"]))
    description = " · ".join(str(item) for item in (
        card.get("theme"), f"балл {card['score']}" if card.get("score") is not None else None) if item)
    result = {
        "type": "article",
        "id": f"s{int(card['id'])}",
        "title": str(card.get("title") or "")[:200] or f"Карточка №{card['id']}",
        "description": description[:200],
        "input_message_content": {"message_text": share_text(card, link), "parse_mode": "HTML",
                                  "link_preview_options": {"is_disabled": True}},
        "reply_markup": {"inline_keyboard": [[{"text": "Открыть в кабинете", "url": link}]]},
    }
    tg.call("answerInlineQuery", inline_query_id=inline_query["id"], results=[result], cache_time=0, is_personal=True)
