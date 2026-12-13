"""Как выглядят сообщения бота кабинета в Telegram: пост канала сигналов, сводка недели, личный блок, уведомления,
ответы на кнопки оценки, карточка и история материалов, справка. Только открытые поля карточек и числа; почты и
текстов обратной связи здесь не бывает (у карточки материала: оценка и комментарий её автора).

Вид выбран на живом макете: пост канала с картинкой (своя у статьи или обложка темы), заголовок первой строкой (в списке
«Новостей» Telegram видны только первые три строки), тема хештегом и цветной кружок ступени того же цвета, что кнопка.
Свои эмодзи (официальные значки Telegram) бот ставит только в группе и в личке: в канале Telegram заменяет их обычными,
а без Telegram Premium у владельца бота и в группе остаётся обычный эмодзи, вписанный внутрь значка."""

from __future__ import annotations

from datetime import datetime
import html
import re
from typing import Any
from zoneinfo import ZoneInfo

from oiltech_digest import colleague_materials as cm
from oiltech_digest import config
from oiltech_digest.processing.digest_materials import plural

MSK = ZoneInfo("Europe/Moscow")
THEME_EMOJI = {"market": "📈", "geology": "🗺", "drilling": "🏗", "completion": "🔩", "production": "🛢",
               "chemistry": "🧪", "hse": "🦺", "fracturing": "🪨", "workover": "🔧", "logistics": "🚚",
               "energy": "⚡", "integrity": "🔎", "automation": "⚙️"}
# Ступень балла: кружок того же цвета, что кнопка оценки, и слово (как signal_scoring.BAND_LABELS, с заглавной).
STEPS = {"strong": ("🟢", "Сильный"), "useful": ("🔵", "Полезный"), "watch": ("🟡", "Наблюдать"),
         "weak": ("⚪", "Слабый")}
# Свои эмодзи: значки из набора Telegram для тем форума (getForumTopicIconStickers): есть у любого бота.
CUSTOM = {"📣": "5309984423003823246", "📈": "5350305691942788490", "👀": "5357121491508928442",
          "📝": "5373251851074415873", "📱": "5409357944619802453", "📰": "5434144690511290129"}
# Кнопки оценки под постом: код в данных кнопки (до 64 байт) и оценка шкалы платформы (channel_feedback.VERDICTS).
PRESS_CODES = {"s": "strong_signal", "u": "approved", "w": "watch_later", "n": "reject"}
# Второе касание «Шума» администратора: подтверждение, что карточку убрать с платформы для всех.
NOISE_CONFIRMED = "N"
CAPTION_MAX = 1024
TEXT_MAX = 4096
NOTES = {"model": "🤖 <i>Суть составила модель</i>", "human": "✍️ <i>Суть написал человек</i>"}
KIND_ICONS = {"link": "🔗", "file": "📎", "event": "📰"}
_TITLE_SHOWN, _PUBLISHER_SHOWN = 300, 100
_CARD_DESCRIPTION_MAX = 2500
_CARD_URL_SHOWN, _CARD_COMPANIES_SHOWN, _CARD_COMMENT_SHOWN = 300, 600, 600

esc = html.escape


def ce(char: str) -> str:
    """Свой эмодзи со своим обычным внутри (его видно, если свой показать нельзя)."""
    custom = CUSTOM.get(char)
    return f'<tg-emoji emoji-id="{custom}">{char}</tg-emoji>' if custom else char


def visible_len(text: str) -> int:
    """Длина так, как её считает Telegram: текст после разбора HTML, в единицах UTF-16."""
    return len(html.unescape(re.sub(r"<[^>]+>", "", text)).encode("utf-16-le")) // 2


def clip(value: str, limit: int) -> str:
    return value if len(value) <= limit else value[:limit].rstrip() + "…"


def msk_day(value: Any, *, year: bool = False) -> str:
    """День по Москве из времени ядра (ISO с часовым поясом): «13.12» или «13.12.2026». Без пояса: как есть."""
    try:
        moment = datetime.fromisoformat(str(value or ""))
    except ValueError:
        return ""
    if moment.tzinfo is not None:
        moment = moment.astimezone(MSK)
    return moment.strftime("%d.%m.%Y" if year else "%d.%m")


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
    """Подпись поста канала: заголовок, тема хештегом и ступень, начало сути с пометкой, кто её написал, публикация и
    кабинет. Не длиннее подписи картинки: заголовок и издатель урезаются заранее, суть по словам, а не помещается: без
    сути."""
    meta = " · ".join(part for part in (
        f"{THEME_EMOJI.get(card.get('theme_code') or '', '•')} #{card['hashtag']}" if card.get("hashtag") else "",
        _step(card)) if part)
    publisher = clip(str(card.get("publisher") or "Публикация"), _PUBLISHER_SHOWN)
    links = [f'<a href="{esc(card["url"])}">{esc(publisher)}</a>'] if card.get("url") else []
    links.append(f'<a href="{esc(card_link(bot_username, card["id"]))}">Открыть в кабинете</a>')
    head = [f"<b>{esc(clip(str(card.get('title') or ''), _TITLE_SHOWN))}</b>"] + ([meta] if meta else [])
    tail = [NOTES["human" if card.get("lead_by") == "human" else "model"], "", "📰 " + " · ".join(links)]
    lead = str(card.get("lead") or "")
    while lead and visible_len("\n".join([*head, "", esc(lead), *tail])) > CAPTION_MAX:
        shorter = lead[: len(lead) - 40].rsplit(" ", 1)[0] if len(lead) > 41 else ""
        lead = shorter + "…" if shorter else ""
    if not lead:
        return "\n".join([*head, "", tail[-1]])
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
JOIN_REFUSAL = ("Канал сигналов только для участников платформы. Свяжите Telegram с учёткой в разделе «Профиль» на сайте "
                "платформы и подайте заявку снова.")


def press_answer(answer: dict[str, Any], signal_id: int, bot_username: str, refusal_markup: dict[str, Any] | None
                 ) -> tuple[str, str | None, dict[str, Any] | None]:
    """Ответ на кнопку оценки: всплывающая строка (до 200 знаков) и личное сообщение нажавшему с кнопкой."""
    if not answer.get("saved"):
        if answer.get("reason") == "gone":
            return "Карточка снята с платформы", None, None
        if answer.get("reason") == "limit":
            return "Слишком много оценок за час: продолжите чуть позже", None, None
        if answer.get("reason") == "confirm":
            markup = {"inline_keyboard": [[{"text": "Убрать с платформы", "style": "danger",
                                            "callback_data": f"c:{int(signal_id)}:{NOISE_CONFIRMED}"}]]}
            return ("Подтвердите: «Шум» уберёт карточку с платформы",
                    "«Шум» от администратора уберёт карточку с платформы для всех и пост из канала. Вернуть её можно "
                    "только на сайте. Убрать?", markup)
        return ("Оценки ставят участники платформы: свяжите Telegram в «Профиле» на сайте",
                "Оценки ставят участники платформы. Свяжите Telegram с учёткой в разделе «Профиль» на сайте платформы, "
                "затем нажмите оценку ещё раз.", refusal_markup)
    label = str(answer.get("label") or "")
    toast = f"Оценка {'уже ' if answer.get('repeat') else ''}сохранена: «{label}»"
    if answer.get("removed"):
        toast += ". Карточка убрана в «Убрано людьми»"
    text = f"Оценка «{esc(label)}» сохранена. Обоснование можно добавить в кабинете."
    markup = {"inline_keyboard": [[{"text": "Добавить обоснование",
                                    "url": card_link(bot_username, signal_id, form=True)}]]}
    return toast[:200], text, markup


# --- группа: сводка недели, личный блок, уведомления --------------------------------------------------------------


def _item(number: int, card: dict[str, Any], bot_username: str) -> str:
    emoji = THEME_EMOJI.get(card.get("theme_code") or "", "•")
    title = clip(str(card.get("title") or ""), 109)
    return (f'{number}. {emoji} <a href="{esc(card_link(bot_username, card["id"]))}">{esc(title)}</a>'
            f" · {_step(card, words=False)}")


def summary_caption(payload: dict[str, Any], bot_username: str, *, custom: bool = True) -> str:
    total = int(payload.get("total") or 0)
    icon = ce if custom else (lambda char: char)
    lines = [f"{icon('📣')} <b>Сигналы недели</b> · {esc(str(payload.get('label') or ''))}",
             f"{icon('📈')} За неделю {total} {plural(total, 'новая карточка', 'новые карточки', 'новых карточек')}: "
             f"сильных {int(payload.get('strong') or 0)}, полезных {int(payload.get('useful') or 0)}.", ""]
    lines += [_item(number, card, bot_username) for number, card in enumerate(payload.get("cards") or [], 1)]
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
            lines.append(f"№{int(row['id'])} · {esc(msk_day(row.get('created_at')))} · "
                         f"<b>{esc(str(row.get('title') or ''))}</b>")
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
    lines += [_item(number, card, bot_username) for number, card in enumerate(block.get("cards") or [], 1)]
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


# --- материалы: справка, карточка, история ------------------------------------------------------------------------

HELP = (
    "<b>Материалы коллег</b>: полезное для нефтесервисных обществ с упором на бизнес (сделки и контракты, рынок и цены, "
    "заказчики и конкуренты, регулирование, кадры, финансы).\n\n"
    "<b>Как внести</b>\n"
    "/add в личке с ботом: бот проведёт по шагам, их видите только вы. В группе /add пришлёт кнопку «Продолжить в "
    "личке». Или формой в кабинете.\n\n"
    "<b>Формат</b>\n"
    "1. Тип: 🔗 ссылка + описание · 📎 файл + описание · 📰 событие своими словами\n"
    "2. Ссылка или файл (до {max_mb} МБ)\n"
    "3. Заголовок одной строкой\n"
    "4. Описание: что произошло и чем важно (от {min_desc} символов)\n"
    "5. Компании через запятую, можно пропустить\n"
    "6. Оценка по шкале платформы\n"
    "7. Комментарий к оценке, можно пропустить\n"
    "Перед отправкой бот покажет карточку целиком.\n\n"
    "<b>Шкала оценки</b> (та же, что на платформе)\n{verdicts}\n\n"
    "/history: история и статус ваших материалов · /cancel: отменить ввод"
)


def help_text() -> str:
    verdicts = "\n".join(f"• {esc(label)}" for _value, _short, label in cm.VERDICTS)
    return HELP.format(max_mb=config.TG_MATERIALS_MAX_FILE_BYTES // 1024 // 1024, min_desc=cm.DESCRIPTION_MIN,
                       verdicts=verdicts)


def file_size(value: int | None) -> str:
    if not value:
        return ""
    if value < 1024 * 1024:
        return f"{max(1, round(value / 1024))} КБ"
    return f"{value / 1024 / 1024:.1f} МБ".replace(".", ",")


def card_text(data: dict[str, Any], *, author: str, header: str, when: datetime | None = None,
              public: bool = False) -> str:
    """Карточка материала: и на проверку автору, и итоговая в группе (public: без оценки автора и его комментария, они
    остаются в карточке автора и на платформе). Не длиннее сообщения Telegram: описание получает, что осталось."""
    kind = data.get("kind") or "event"
    head = [f"{KIND_ICONS.get(kind, '•')} <b>{esc(header)}</b> · {esc(cm.KINDS.get(kind, kind))}", "",
            f"<b>{esc(str(data.get('title') or 'Без заголовка'))}</b>", ""]
    tail = [""]
    if data.get("url"):
        tail.append(f"🔗 {esc(clip(str(data['url']), _CARD_URL_SHOWN))}")
    if data.get("file_name"):
        size = file_size(data.get("file_size"))
        tail.append(f"📎 {esc(data['file_name'])}" + (f" · {size}" if size else ""))
    companies = clip(", ".join(data.get("companies") or []), _CARD_COMPANIES_SHOWN)
    tail.append(f"🏢 Компании: {esc(companies) if companies else 'не указаны'}")
    if not public:
        verdict = cm.VERDICT_LABELS.get(str(data.get("verdict") or ""), "не выбрана")
        tail.append(f"⭐ Оценка: <b>{esc(verdict)}</b>")
        if data.get("verdict_comment"):
            tail.append(f"💬 {esc(clip(str(data['verdict_comment']), _CARD_COMMENT_SHOWN))}")
    stamp = (when or datetime.now(MSK)).astimezone(MSK).strftime("%d.%m.%Y %H:%M")
    tail.append(f"👤 {esc(author)} · {stamp} МСК")
    # Описание получает, что осталось от предела сообщения, с запасом на знак обрезки и перевод строки.
    room = TEXT_MAX - 8 - visible_len("\n".join(head + tail))
    description = clip(str(data.get("description") or ""), max(0, min(_CARD_DESCRIPTION_MAX, room)))
    return "\n".join([*head, esc(description) or "Без описания", *tail])


def history_text(rows: list[dict[str, Any]], total: int, offset: int = 0) -> str:
    """Страница истории: номер, дата по Москве, заголовок, оценка автора (коротко) и статус материала."""
    if not total:
        return "Ваших материалов пока нет. Внести первый: /add."
    shorts = {value: short for value, short, _full in cm.VERDICTS}
    lines = [f"📋 <b>История загрузок</b> · всего {total}", ""]
    for row in rows:
        verdict = shorts.get(str(row.get("verdict") or ""), str(row.get("verdict_label") or ""))
        status = str(row.get("status_label") or "Принят на платформу")
        lines.append(f"{KIND_ICONS.get(row.get('kind'), '•')} №{row['id']} · {esc(msk_day(row.get('created_at'), year=True))}"
                     f" · <b>{esc(str(row.get('title') or ''))}</b>")
        lines.append(f"     ⭐ {esc(verdict)} · {esc(status)}")
    if total > len(rows):
        lines += ["", f"Показаны с {offset + 1} по {offset + len(rows)}."]
    return "\n".join(lines)
