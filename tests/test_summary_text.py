"""Суть сигнала: одна, до 600 знаков; её начало, целые предложения до 330 знаков, печатают выпуск и канал сигналов."""

from __future__ import annotations

from oiltech_digest import summary_text


def _sentence(chars: int, end: str = ".") -> str:
    """Предложение ровно в `chars` знаков с точкой в конце."""
    return "Б" + "а" * (chars - 2) + end


def test_lead_takes_the_longest_prefix_of_whole_sentences_within_330():
    first, second, third = _sentence(150), _sentence(150), _sentence(150)
    text = f"{first} {second} {third}"

    assert summary_text.lead(text) == f"{first} {second}"


def test_lead_takes_a_prefix_of_exactly_330_chars():
    first, second = _sentence(200), _sentence(129)
    text = f"{first} {second} Дальше подробности."

    assert len(f"{first} {second}") == 330
    assert summary_text.lead(text) == f"{first} {second}"


def test_lead_of_a_long_first_sentence_is_that_sentence_whole():
    first = _sentence(400)

    assert summary_text.lead(f"{first} Второе предложение.") == first


def test_lead_of_a_short_summary_is_the_summary():
    assert summary_text.lead("  Компания пробурила скважину. Испытания впереди.  ") == (
        "Компания пробурила скважину. Испытания впереди.")
    assert summary_text.lead("") == ""
    assert summary_text.lead(None) == ""


def test_sentences_do_not_break_on_abbreviations_followed_by_lowercase():
    text = "Добыча выросла на 5 млн. т за год, т. е. на треть. Компания планирует расширение."

    assert summary_text.sentences(text) == ["Добыча выросла на 5 млн. т за год, т. е. на треть.",
                                            "Компания планирует расширение."]


def test_sentences_end_on_question_exclamation_ellipsis_and_closing_quote():
    text = "Кто платит? Компания «Альфа»! Срок «до осени». Дальше… Посмотрим."

    assert summary_text.sentences(text) == ["Кто платит?", "Компания «Альфа»!", "Срок «до осени».", "Дальше…",
                                            "Посмотрим."]


def test_capped_keeps_a_text_within_600_as_is():
    short = " ".join(_sentence(99) for _ in range(6))
    assert len(short) == 599
    assert summary_text.capped(short) == short


def test_capped_cuts_a_longer_text_by_whole_sentences():
    sentences = [_sentence(150) for _ in range(5)]
    text = " ".join(sentences)

    assert len(text) == 754
    assert summary_text.capped(text) == " ".join(sentences[:3])


def test_capped_cuts_a_single_overlong_sentence_by_word_with_an_ellipsis():
    text = "Компания " + "очень " * 120 + "длинно."

    capped = summary_text.capped(text)

    assert len(capped) <= 600
    assert capped.endswith("очень…")


def test_capped_folds_whitespace_runs_but_keeps_no_text_empty():
    assert summary_text.capped("  Первое.\n\nВторое.  ") == "Первое. Второе."
    assert summary_text.capped("") == ""
    assert summary_text.capped(None) == ""


def test_screen_field_limit_is_the_summary_limit():
    """Поле сути на экране «Дайджест» ограничено тем же числом, что проверяет сервер."""
    from pathlib import Path

    editor = Path(__file__).resolve().parents[1] / "frontend/src/features/digest/DigestMaterialEditor.tsx"
    assert f"export const SUMMARY_MAX_CHARS = {summary_text.MAX_CHARS};" in editor.read_text(encoding="utf-8")


def test_prefix_takes_whole_sentences_within_a_limit_or_clips_the_first_by_word():
    text = "Первое предложение. Второе предложение. Третье."

    assert summary_text.prefix(text, 40) == "Первое предложение. Второе предложение."
    assert summary_text.prefix(text, 100) == text
    assert summary_text.prefix("Очень длинное первое предложение без конца", 20) == "Очень длинное…"
