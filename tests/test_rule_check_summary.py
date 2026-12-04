"""Автопроверка «Сути и перевода»: эталон рядом с «было / стало» через настоящий клиент воркера NL с подставной моделью.

Эталон: последние правки текста администратора и замечания к тексту и переводу из разметки сигнала. Замечание берётся
только из слов администратора (обоснование оценки, рекомендации агенту), а не из подписи оценки; оно датируется
отметкой администратора, а не временем разметки; у поля, которое администратор переписал сам, остаётся его текст.
"""

from __future__ import annotations

from oiltech_digest import feedback_markup
from tests.expert_rules_support import proposal
from tests.otbor_support import answer, article, decide
from tests.rule_check_support import CheckModel, list_check, mark, set_check, settings, signal_of
from tests.card_pipeline_support import pipeline  # noqa: F401: фикстура
from tests.otbor_support import contour  # noqa: F401: фикстура
from tests.signal_card_support import admin, user  # noqa: F401: фикстуры

LATERAL = "Northwell drills lateral sections"
TWIN = "AlphaServ launches digital twin"
TEXTS = {LATERAL: "Northwell drilled 12 lateral sections in Oman in 2026.",
         TWIN: "AlphaServ launched a digital twin for drilling in October 2026.",
         "BetaServ wins Kuwait tender": "BetaServ won a tender to complete 12 wells in Kuwait in 2026.",
         "GammaServ opens Dubai office": "GammaServ opened an office in Dubai and hired 40 engineers in 2026."}


def _cards(monkeypatch, titles: list[str]) -> list[int]:
    ids = {title: article(title, TEXTS[title], language="en") for title in titles}
    decide(monkeypatch, {title: answer() for title in titles})
    return [signal_of(ids[title]) for title in titles]


def _markup(signal_id: int, event_id: int, quote: str) -> None:
    """Разметка агента ОС по отметке администратора: ошибка «Сути и перевода» с цитатой."""
    assert feedback_markup.record(signal_id, {"markup_to": event_id, "model": "gpt-6-test", "answer": {"errors": [
        {"agent": "summary", "step": "summary", "category": "", "what": "перевод неточен", "how": "как в отметке",
         "only_this_card": False, "marks": [event_id], "reactions": [], "quote": quote}]}}, job_id=None,
        prompt_version="test")


def _experts(monkeypatch, admin) -> list[str]:
    """Проверка набора «Сути и перевода» по предложению правила: эталон её образцов."""
    rule = "Суть переводи по словарю терминов."
    action_id = proposal("summary", "summary", rule)
    model = CheckModel({title: ({"summary": f"Было: {title}"}, {"summary": f"Стало: {title}"}) for title in TEXTS},
                       key="title:", rule=rule)
    list_check(monkeypatch, model, "summary", action_id)
    check = set_check(admin, action_id)["check"]
    assert check["status"] == "done", check
    return sorted(one["expert"] for one in check["samples"])


def test_a_summary_remark_is_taken_only_from_the_words_of_the_admin_and_not_from_a_verdict_label(
        user, admin, contour, monkeypatch):
    lateral, twin = _cards(monkeypatch, [LATERAL, TWIN])
    remark = "lateral в сути это горизонтальный участок"
    said = mark(admin, lateral, verdict="approved", comment=f"Замечание к переводу: {remark}.")["event_id"]
    _markup(lateral, said, remark)
    # Цитата ошибки это подпись оценки, а не слова администратора: замечанием эксперта она не становится.
    _markup(twin, mark(admin, twin, verdict="approved")["event_id"], "Полезный сигнал")

    assert _experts(monkeypatch, admin) == [f"Замечание: {remark}"]


def test_a_summary_remark_is_dated_by_the_admin_mark_and_never_replaces_the_admin_text_of_its_field(
        user, admin, contour, monkeypatch):
    rewritten, remarked, newer, newest = _cards(monkeypatch, list(TEXTS))
    settings(admin, summary_check_edits=2)
    fresh = {newer: "Сервис-Бета выиграла тендер на заканчивание 12 скважин в Кувейте.",
             newest: "Сервис-Гамма открыла офис в Дубае и наняла 40 инженеров."}
    # Суть первой карточки администратор переписал раньше всех, замечание ко второй написал до двух свежих правок.
    mark(admin, rewritten, verdict="approved", corrected_thesis="Нордвелл пробурил 12 горизонтальных участков в Омане.")
    early = mark(admin, remarked, verdict="approved",
                 comment="Замечание к переводу: digital twin это цифровой двойник.")["event_id"]
    for signal_id, text in fresh.items():
        mark(admin, signal_id, verdict="approved", corrected_thesis=text)
    late = mark(admin, rewritten, verdict="approved",
                comment="Замечание к переводу: lateral это горизонтальный участок.")["event_id"]
    # Обе разметки записаны позже всех правок.
    _markup(remarked, early, "digital twin это цифровой двойник")
    _markup(rewritten, late, "lateral это горизонтальный участок")

    # В эталоне две последние правки текста: замечание старше них, а у поля, которое администратор переписал сам,
    # остаётся его текст, а не замечание.
    assert _experts(monkeypatch, admin) == sorted(fresh.values())
