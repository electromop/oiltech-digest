"""Как выглядят сообщения бота кабинета в Telegram: пост канала сигналов, сводка недели, личный блок, уведомления,
ответы на кнопки оценки. Только открытые поля карточек и числа; почты и текстов обратной связи здесь не бывает.

Вид выбран на живом макете: пост канала с картинкой (своя у статьи или обложка темы), заголовок первой строкой (в списке
«Новостей» Telegram видны только первые три строки), тема хештегом и цветной кружок ступени того же цвета, что кнопка.
Свои эмодзи (официальные значки Telegram) бот ставит только в группе и в личке: в канале Telegram заменяет их обычными,
а без Telegram Premium у владельца бота и в группе остаётся обычный эмодзи, вписанный внутрь значка."""

from __future__ import annotations

import html
import re
from typing import Any

THEME_EMOJI = {"market": "📈", "geology": "🗺", "drilling": "🏗", "completion": "🔩", "production": "🛢",
               "chemistry": "🧪", "hse": "🦺", "fracturing": "🪨", "workover": "🔧", "logistics": "🚚",
               "energy": "⚡", "integrity": "🔎", "automation": "⚙️"}
STEPS = {"strong": ("🟢", "Сильный"), "useful": ("🔵", "Полезный"), "watch": ("🟡", "Наблюдать"),
         "weak": ("⚪", "Слабый")}
# Свои эмодзи: значки из набора Telegram для тем форума (getForumTopicIconStickers): есть у любого бота.
CUSTOM = {"📣": "5309984423003823246", "📈": "5350305691942788490", "👀": "5357121491508928442",
          "📝": "5373251851074415873", "📱": "5409357944619802453", "📰": "5434144690511290129"}
# Кнопки оценки под постом: код в данных кнопки (до 64 байт) и оценка шкалы платформы.
PRESS_CODES = {"s": "strong_signal", "u": "approved", "w": "watch_later", "n": "reject"}
CAPTION_MAX = 1024
MODEL_NOTE = "🤖 <i>Суть составила модель</i>"

esc = html.escape


def ce(char: str) -> str:
    """Свой эмодзи со своим обычным внутри (его видно, если свой показать нельзя)."""
    custom = CUSTOM.get(char)
    return f'<tg-emoji emoji-id="{custom}">{char}</tg-emoji>' if custom else char


def visible_len(text: str) -> int:
    """Длина так, как её считает Telegram: текст после разбора HTML, в единицах UTF-16."""
    return len(html.unescape(re.sub(r"<[^>]+>", "", text)).encode("utf-16-le")) // 2


def plural(number: int, one: str, few: str, many: str) -> str:
    tail = abs(number) % 100
    if 11 <= tail <= 14:
        return many
    return {1: one, 2: few, 3: few, 4: few}.get(tail % 10, many)


def card_link(bot_username: str, signal_id: int, *, form: bool = False) -> str:
    """Карточка в кабинете (главное мини-приложение бота); form: сразу с формой оценки."""
    return f"https://t.me/{bot_username}?startapp={'f' if form else 's'}{int(signal_id)}"


def cabinet_link(bot_username: str, start: str | None = None) -> str:
    return f"https://t.me/{bot_username}?startapp" + (f"={start}" if start else "")


def _step(card: dict[str, Any], *, words: bool = True) -> str:
    dot, word = STEPS.get(str(card.get("band") or ""), ("", ""))
    if card.get("score") is None:
        return ""
    score = int(card["score"])
    if not words:
        return f"{dot} {score}".strip()
    return f"{dot} {word} · {score} {plural(score, 'балл', 'балла', 'баллов')}".strip()


# --- канал сигналов -------------------------------------------------------------------------------------------------


def channel_caption(card: dict[str, Any], bot_username: str) -> str:
    """Подпись поста канала: заголовок, тема хештегом и ступень, начало сути с пометкой модели, публикация и кабинет."""
    meta = " · ".join(part for part in (
        f"{THEME_EMOJI.get(card.get('theme_code') or '', '•')} #{card['hashtag']}" if card.get("hashtag") else "",
        _step(card)) if part)
    links = [f'<a href="{esc(card["url"])}">{esc(card.get("publisher") or "Публикация")}</a>'] if card.get("url") else []
    links.append(f'<a href="{esc(card_link(bot_username, card["id"]))}">Открыть в кабинете</a>')
    head = [f"<b>{esc(card.get('title') or '')}</b>"] + ([meta] if meta else [])
    tail = [MODEL_NOTE, "", "📰 " + " · ".join(links)]
    lead = str(card.get("lead") or "")
    while lead and visible_len("\n".join([*head, "", esc(lead), *tail])) > CAPTION_MAX:
        lead = lead[: max(0, len(lead) - 40)].rsplit(" ", 1)[0] + "…"
    return "\n".join([*head, "", esc(lead), *tail])


def channel_keyboard(signal_id: int, bot_username: str) -> dict[str, Any]:
    def press(code: str, text: str, style: str | None) -> dict[str, Any]:
        button = {"text": text, "callback_data": f"c:{int(signal_id)}:{code}"}
        if style:
            button["style"] = style
        return button

    return {"inline_keyboard": [
        [press("s", "Сильный", "success"), press("u", "Полезный", "primary"), press("w", "Наблюдать", None)],
        [press("n", "Шум", "danger"), {"text": "Ещё", "url": card_link(bot_username, signal_id, form=True)}],
    ]}


REMOVED_CAPTION = "Карточка снята с платформы."


def press_answer(answer: dict[str, Any], signal_id: int, bot_username: str, cabinet_url: str
                 ) -> tuple[str, str | None, dict[str, Any] | None]:
    """Ответ на кнопку оценки: всплывающая строка (до 200 знаков) и личное сообщение нажавшему с кнопкой."""
    if not answer.get("saved"):
        if answer.get("reason") == "gone":
            return "Карточка снята с платформы", None, None
        markup = {"inline_keyboard": [[{"text": "Открыть платформу", "url": cabinet_url}]]} if cabinet_url else None
        return ("Оценки ставят участники платформы: свяжите Telegram в «Профиле» на сайте",
                "Оценки ставят участники платформы. Свяжите Telegram с учёткой в разделе «Профиль» на сайте платформы, "
                "затем нажмите оценку ещё раз.", markup)
    label = str(answer.get("label") or "")
    toast = f"Оценка {'уже ' if answer.get('repeat') else ''}сохранена: «{label}»"
    if answer.get("removed"):
        toast += ". Карточка убрана в «Убрано людьми»"
    text = f"Оценка «{esc(label)}» сохранена. Обоснование можно добавить в кабинете."
    markup = {"inline_keyboard": [[{"text": "Добавить обоснование",
                                    "url": card_link(bot_username, signal_id, form=True)}]]}
    return toast[:200], text, markup


# --- группа: сводка недели, личный блок, уведомления --------------------------------------------------------------


def _item(number: int, card: dict[str, Any], bot_username: str, *, custom: bool) -> str:
    emoji = THEME_EMOJI.get(card.get("theme_code") or "", "•")
    title = str(card.get("title") or "")
    title = title if len(title) <= 110 else title[:109].rstrip() + "…"
    return (f'{number}. {emoji} <a href="{esc(card_link(bot_username, card["id"]))}">{esc(title)}</a>'
            f" · {_step(card, words=False)}")


def summary_caption(payload: dict[str, Any], bot_username: str, *, custom: bool = True) -> str:
    total = int(payload.get("total") or 0)
    icon = ce if custom else (lambda char: char)
    lines = [f"{icon('📣')} <b>Сигналы недели</b> · {esc(str(payload.get('label') or ''))}",
             f"{icon('📈')} За неделю {total} {plural(total, 'новая карточка', 'новые карточки', 'новых карточек')}: "
             f"сильных {int(payload.get('strong') or 0)}, полезных {int(payload.get('useful') or 0)}.", ""]
    lines += [_item(number, card, bot_username, custom=custom)
              for number, card in enumerate(payload.get("cards") or [], 1)]
    lines += ["", "<i>Кнопки ниже открывают ваш личный блок: его видите только вы.</i>"]
    return "\n".join(lines)


def summary_keyboard(bot_username: str, *, custom: bool = True) -> dict[str, Any]:
    def icon(button: dict[str, Any], char: str) -> dict[str, Any]:
        return {**button, "icon_custom_emoji_id": CUSTOM[char]} if custom else {**button, "text": f"{char} {button['text']}"}

    return {"inline_keyboard": [
        [icon({"text": "Мне на оценку", "callback_data": "w:unrated", "style": "primary"}, "👀"),
         icon({"text": "Мои материалы", "callback_data": "w:materials"}, "📝")],
        [icon({"text": "Открыть кабинет", "url": cabinet_link(bot_username)}, "📱")],
    ]}


_STATES = {"done": "✅", "waiting": "⏳", "stopped": "❌"}


def block_message(block: dict[str, Any], bot_username: str) -> tuple[str, dict[str, Any]]:
    """Личный блок по кнопке сводки: что он ещё не оценил или что с его материалами."""
    if block.get("kind") == "materials":
        total = int(block.get("total") or 0)
        markup = {"inline_keyboard": [[{"text": "Открыть «Материалы»", "url": cabinet_link(bot_username, "materials"),
                                        "icon_custom_emoji_id": CUSTOM["📝"]}]]}
        if not total:
            return (f"{ce('📝')} <b>Ваши материалы</b>\nПока нет. Внести: /add в личке с ботом или форма в кабинете.",
                    markup)
        lines = [f"{ce('📝')} <b>Ваши материалы</b> · всего {total}", ""]
        for row in block.get("materials") or []:
            day = ".".join(reversed(str(row.get("created_at") or "")[:10].split("-")[1:]))
            lines.append(f"№{int(row['id'])} · {esc(day)} · <b>{esc(str(row.get('title') or ''))}</b>")
            lines.append(f"     {_STATES.get(str(row.get('state') or ''), '•')} {esc(str(row.get('status') or ''))}")
        return "\n".join(lines), markup
    total = int(block.get("total") or 0)
    markup = {"inline_keyboard": [[{"text": "Открыть «Не оценено мной»", "url": cabinet_link(bot_username, "unrated"),
                                    "icon_custom_emoji_id": CUSTOM["👀"]}]]}
    label = str(block.get("month_label") or "")
    month = esc(label[:1].upper() + label[1:])  # строка начинается с месяца: «Декабрь 2026: …»
    if not total:
        return f"{ce('👀')} <b>Вам на оценку</b>\n{month}: вы оценили все карточки. Спасибо!", markup
    lines = [f"{ce('👀')} <b>Вам на оценку</b>",
             f"{month}: без вашей оценки {total} {plural(total, 'карточка', 'карточки', 'карточек')}. Начните с этих:", ""]
    lines += [_item(number, card, bot_username, custom=True) for number, card in enumerate(block.get("cards") or [], 1)]
    return "\n".join(lines), markup


def notice_message(item: dict[str, Any], bot_username: str) -> tuple[str, dict[str, Any]]:
    """Личное уведомление: итог по материалу или вышел выпуск."""
    payload = item.get("payload") or {}
    if item.get("kind") == "issue_released":
        count = int(payload.get("materials") or 0)
        text = (f"{ce('📰')} <b>Вышел выпуск дайджеста: {esc(str(payload.get('label') or ''))}</b>\n"
                f"В нём {count} {plural(count, 'материал', 'материала', 'материалов')}. PDF в «Выпусках» кабинета.")
        return text, {"inline_keyboard": [[{"text": "Открыть «Выпуски»", "url": cabinet_link(bot_username, "issues"),
                                            "icon_custom_emoji_id": CUSTOM["📰"]}]]}
    sentence = str(payload.get("text") or "")
    text = f"{ce('📝')} <b>Итог по вашему материалу</b>\n{esc(sentence[:1].upper() + sentence[1:])}"
    return text, {"inline_keyboard": [[{"text": "Открыть «Материалы»", "url": cabinet_link(bot_username, "materials"),
                                        "icon_custom_emoji_id": CUSTOM["📝"]}]]}


GROUP_ADD = "Материал вносится в личке с ботом: там шаги видите только вы. Или формой в кабинете."


def group_add_markup(bot_username: str) -> dict[str, Any]:
    """Под ответом на /add в группе: продолжить в личке (бот сразу начнёт ввод) или форма кабинета."""
    return {"inline_keyboard": [[{"text": "Продолжить в личке", "url": f"https://t.me/{bot_username}?start=add"}],
                                [{"text": "Форма в кабинете", "url": cabinet_link(bot_username, "materials")}]]}


JOIN_REFUSAL = ("Канал сигналов только для участников платформы. Свяжите Telegram с учёткой в разделе «Профиль» на сайте "
                "платформы и подайте заявку снова.")
