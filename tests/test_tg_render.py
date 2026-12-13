"""Тексты бота кабинета: подпись поста канала (первым заголовок, только открытые поля, экранирование, предел подписи даже
при огромных полях, кто написал суть), карточка материала, дни по Москве; таблицы бота сверены с ядром и экраном."""

import html
from pathlib import Path
import re
import time

from oiltech_digest import cabinet_config, channel_feedback, signal_channel, signal_scoring, tg_channel, tg_render
from oiltech_digest import colleague_materials as cm
from oiltech_digest.processing import digest_materials
from tests.tg_bot_support import BOT, CARD

ROOT = Path(__file__).resolve().parents[1]


def _plain(text):
    return html.unescape(re.sub(r"<[^>]+>", "", text))


def test_post_caption_has_the_title_first_and_only_open_fields():
    caption = tg_render.channel_caption(CARD, BOT)
    lines = caption.split("\n")
    assert lines[0] == "<b>Буровой подрядчик получил контракт на 40 скважин</b>"
    assert lines[1] == "🏗 #бурение · 🟢 Сильный · 82 балла"
    assert "🤖 <i>Суть составила модель</i>" in caption
    assert '<a href="https://news.example.org/hi">World Oil</a>' in caption
    assert f'href="https://t.me/{BOT}?startapp=s41"' in caption and "@" not in caption
    keyboard = tg_render.channel_keyboard(41, BOT)["inline_keyboard"]
    assert [button["text"] for row in keyboard for button in row] == ["Сильный", "Полезный", "Наблюдать", "Шум", "Ещё"]
    assert keyboard[0][0] == {"text": "Сильный", "callback_data": "c:41:s", "style": "success"}
    assert keyboard[1][1] == {"text": "Ещё", "url": f"https://t.me/{BOT}?startapp=f41"}


def test_caption_with_huge_title_and_publisher_fits_and_does_not_hang():
    # Заголовок и издатель находки радара приходят из ответа модели поиска без обрезки: подпись всё равно в пределе.
    card = {**CARD, "title": "З" * 5000, "publisher": "И" * 3000, "lead": "слово " * 400}
    started = time.monotonic()
    caption = tg_render.channel_caption(card, BOT)
    assert time.monotonic() - started < 1
    assert tg_render.visible_len(caption) <= tg_render.CAPTION_MAX
    assert "Открыть в кабинете" in caption


def test_caption_escapes_every_field():
    card = {**CARD, "title": '</b><a href="tg://user?id=1">x</a>', "publisher": 'Изд"ание<b>',
            "url": 'https://e.x/?a="1"&b=<2>', "lead": "суть <i>и</i> & ещё"}
    caption = tg_render.channel_caption(card, BOT)
    assert '<a href="tg://' not in caption and "</b><a" not in caption.split("\n")[0][3:]
    assert 'href="https://e.x/?a=&quot;1&quot;&amp;b=&lt;2&gt;"' in caption
    assert "Изд&quot;ание&lt;b&gt;" in caption and "суть &lt;i&gt;и&lt;/i&gt; &amp; ещё" in caption


def test_summary_written_by_a_person_is_not_signed_as_the_model():
    caption = tg_render.channel_caption({**CARD, "lead_by": "human"}, BOT)
    assert "Суть написал человек" in caption and "модель" not in caption


def test_day_is_the_moscow_day():
    assert tg_render.msk_day("2026-12-13T21:30:00+00:00") == "14.12"
    assert tg_render.msk_day("2026-12-13T10:00:00+03:00", year=True) == "13.12.2026"
    assert tg_render.msk_day(None) == "" and tg_render.msk_day("вчера") == ""


def test_card_is_html_escaped():
    text = tg_render.card_text({"kind": "link", "title": "<b>x</b>", "description": "a & b", "url": "https://e.x/?a=1&b=2",
                                "verdict": "approved"}, author="<script>", header="Проверьте карточку")
    assert "<b>x</b>" not in text and "&lt;b&gt;x&lt;/b&gt;" in text and "&lt;script&gt;" in text


def test_group_copy_of_the_card_has_no_author_rating_or_comment():
    data = {"kind": "event", "title": "Контракт", "description": "Описание события", "verdict": "approved",
            "verdict_comment": "Мой комментарий к оценке"}
    own = tg_render.card_text(data, author="Иван", header="Материал №12 принят на платформу")
    shared = tg_render.card_text(data, author="Иван", header="Материал №12 принят на платформу", public=True)
    assert "Оценка" in own and "Мой комментарий" in own
    assert "Оценка" not in shared and "Мой комментарий" not in shared and "Описание события" in shared


def test_long_card_fits_telegram_message_limit():
    """Сообщение Telegram: до 4096 знаков после разбора HTML, в единицах UTF-16. Карточка с полями по
    максимуму туда не влезала: Telegram её не принимал, и ввод висел без объяснения."""
    data = {"kind": "link", "title": "з" * cm.TITLE_MAX, "description": "о" * cm.DESCRIPTION_MAX,
            "url": "https://example.com/" + "a" * (cm.URL_MAX - 20),
            "companies": [f"Компания {i} " + "к" * 80 for i in range(cm.COMPANIES_MAX)],
            "verdict": "approved", "verdict_comment": "м" * cm.COMMENT_MAX}

    text = tg_render.card_text(data, author="Иван Петров", header="Проверьте карточку")

    plain = _plain(text)
    assert len(plain.encode("utf-16-le")) // 2 <= 4096
    assert "о" * 1500 in plain  # описание урезано, но не выброшено


# --- таблицы бота и ядра ---------------------------------------------------------------------------------------------


def test_press_codes_are_exactly_the_channel_verdicts():
    assert sorted(tg_render.PRESS_CODES.values()) == sorted(channel_feedback.VERDICTS)


def test_step_words_are_the_platform_bands():
    assert set(tg_render.STEPS) == set(signal_scoring.BAND_LABELS)
    for band, (_dot, word) in tg_render.STEPS.items():
        assert word.lower() == signal_scoring.BAND_LABELS[band]


def test_every_theme_has_a_hashtag_an_emoji_and_a_cover():
    codes = {theme.placeholder for theme in digest_materials.THEMES}
    assert set(signal_channel.HASHTAGS) == codes == set(tg_render.THEME_EMOJI)
    covers = {path.stem for path in tg_channel.COVERS.glob("*.jpg")}
    assert codes | {"general", "week"} == covers


def test_quiet_hours_in_the_profile_text_are_the_bot_quiet_hours():
    text = (ROOT / "frontend/src/cabinet/TelegramExtras.tsx").read_text(encoding="utf-8")
    assert f"с {cabinet_config.QUIET_FROM:02d}:00 до {cabinet_config.QUIET_TO:02d}:00" in text
