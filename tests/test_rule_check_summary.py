"""Автопроверка «Сути и перевода»: эталон рядом с «было / стало» через настоящий клиент воркера NL с подставной моделью.

Числа у «Сути» нет: итог «эффект не виден», рядом с «было / стало» текст эксперта. Эталон: последние правки текста
администратора и замечания к тексту и переводу из разметки сигнала. Замечание берётся только из слов администратора
(обоснование оценки, рекомендации агенту): не из подписи оценки и не из ошибки, которую агент ОС вывел и из отклика
потребителя. Время замечания: отметка администратора, а не разметка. Замечание к полю, которое администратор переписал
сам, не берётся, даже если его правка старше последних N, и места в эталоне не занимает.
"""

from __future__ import annotations

from datetime import date

from oiltech_digest import feedback_markup
from oiltech_digest.db import connection, exchange_reactions_store
from tests.expert_rules_support import proposal
from tests.otbor_support import answer, article, decide
from tests.rule_check_support import CheckModel, list_check, mark, set_check, settings, signal_of
from tests.otbor_support import contour  # noqa: F401: фикстура
from tests.signal_card_support import admin, user  # noqa: F401: фикстуры

OMAN = "Northwell wins Oman contract"
LATERAL = "Northwell drills lateral sections"
TWIN = "AlphaServ launches digital twin"
TEXTS = {OMAN: "Northwell won a contract to drill 274 wells in Oman.",
         LATERAL: "Northwell drilled 12 lateral sections in Oman in 2026.",
         TWIN: "AlphaServ launched a digital twin for drilling in October 2026.",
         "BetaServ wins Kuwait tender": "BetaServ won a tender to complete 12 wells in Kuwait in 2026.",
         "GammaServ opens Dubai office": "GammaServ opened an office in Dubai and hired 40 engineers in 2026."}


def _cards(monkeypatch, titles: list[str]) -> list[int]:
    ids = {title: article(title, TEXTS[title], language="en") for title in titles}
    decide(monkeypatch, {title: answer() for title in titles})
    return [signal_of(ids[title]) for title in titles]


def _markup(signal_id: int, event_id: int, quote: str, *, reactions: tuple[int, ...] = ()) -> None:
    """Разметка агента ОС по отметке администратора: ошибка «Сути и перевода» с цитатой (и откликами, если есть)."""
    assert feedback_markup.record(signal_id, {"markup_to": event_id, "model": "gpt-6-test", "answer": {"errors": [
        {"agent": "summary", "step": "summary", "category": "", "what": "перевод неточен", "how": "как в отметке",
         "only_this_card": False, "marks": [event_id], "reactions": list(reactions), "quote": quote}]}}, job_id=None,
        prompt_version="test")


def _reaction(signal_id: int, kind: str) -> int:
    """Отрицательный отклик потребителя выпуска на карточку, как его записывает точка обмена; номер отклика."""
    with connection.get_connection() as conn:
        exchange_reactions_store.insert(conn, number=1, fingerprint="test", source="test", signer="test", answer="{}",
                                        reactions=[{"signal_id": signal_id, "reaction": kind, "placed": True,
                                                    "day": date.today().isoformat()}])
        found = conn.execute("SELECT id FROM exchange_reactions WHERE signal_id = %s", (signal_id,)).fetchone()
        conn.commit()
    return int(found[0])


def _check(monkeypatch, admin, rule: str) -> dict:
    """Проверка набора «Сути и перевода» по предложению правила: строка журнала «Проверка набора»."""
    action_id = proposal("summary", "summary", rule)
    model = CheckModel({title: ({"summary": f"Было: {title}"}, {"summary": f"Стало: {title}"}) for title in TEXTS},
                       key="title:", rule=rule)
    list_check(monkeypatch, model, "summary", action_id)
    check = set_check(admin, action_id)["check"]
    assert check["status"] == "done", check
    return check


def _experts(monkeypatch, admin) -> list[str]:
    """Эталон образцов проверки набора «Сути и перевода»."""
    return sorted(one["expert"] for one in _check(monkeypatch, admin, "Суть переводи по словарю терминов.")["samples"])


def test_summary_check_shows_before_and_after_next_to_the_expert_text_without_a_count(user, admin, contour,
                                                                                    monkeypatch):
    titles = [OMAN, TWIN]
    expert = {OMAN: "Заказчик: оператор в Омане; Нордвелл бурит 274 скважины.",
              TWIN: "Оператор получил цифровой двойник бурения от Сервис-Альфа."}
    for signal_id, title in zip(_cards(monkeypatch, titles), titles):
        mark(admin, signal_id, verdict="approved", corrected_thesis=expert[title])

    check = _check(monkeypatch, admin, "Суть начинай с заказчика работ.")

    assert (check["no_count"], check["toward"], check["away"]) == (True, 0, 0)
    # Числа нет: итог «эффект не виден», согласовать с причиной словами.
    assert check["verdict"] == "unseen"
    assert sorted((one["expert"], one["before"], one["after"]) for one in check["samples"]) == sorted(
        (expert[title], f"Было: {title}", f"Стало: {title}") for title in titles)


def test_summary_check_shows_a_remark_from_the_admin_recommendations_next_to_before_and_after(user, admin, contour,
                                                                                           monkeypatch):
    lateral, twin = _cards(monkeypatch, [LATERAL, TWIN])
    expert = "Оператор получил цифровой двойник бурения от Сервис-Альфа."
    mark(admin, twin, verdict="approved", corrected_thesis=expert)
    remark = "lateral в сути это горизонтальный участок, а не боковой ствол"
    said = mark(admin, lateral, verdict="approved", comment=f"Замечание к переводу: {remark}.")["event_id"]
    # Разметка агента ОС по этой отметке: ошибка «Сути и перевода» с цитатой из рекомендаций администратора.
    _markup(lateral, said, remark)

    check = _check(monkeypatch, admin, "Lateral в сути переводи как горизонтальный участок.")

    assert check["no_count"] is True
    # Рядом с «было / стало» и текст эксперта, и его замечание из рекомендаций.
    assert sorted((one["expert"], one["before"], one["after"]) for one in check["samples"]) == sorted([
        (expert, f"Было: {TWIN}", f"Стало: {TWIN}"), (f"Замечание: {remark}", f"Было: {LATERAL}", f"Стало: {LATERAL}")])


def test_a_summary_remark_is_taken_only_from_the_words_of_the_admin_and_not_from_a_verdict_label(
        user, admin, contour, monkeypatch):
    lateral, twin = _cards(monkeypatch, [LATERAL, TWIN])
    remark = "lateral в сути это горизонтальный участок"
    said = mark(admin, lateral, verdict="approved", comment=f"Замечание к переводу: {remark}.")["event_id"]
    _markup(lateral, said, remark)
    # Цитата ошибки это подпись оценки, а не слова администратора: замечанием эксперта она не становится.
    _markup(twin, mark(admin, twin, verdict="approved")["event_id"], "Полезный сигнал")

    assert _experts(monkeypatch, admin) == [f"Замечание: {remark}"]


def test_a_markup_error_that_also_stands_on_a_consumer_reaction_gives_no_remark(user, admin, contour, monkeypatch):
    lateral, twin = _cards(monkeypatch, [LATERAL, TWIN])
    remark = "lateral в сути это горизонтальный участок"
    said = mark(admin, lateral, verdict="approved", comment=f"Замечание к переводу: {remark}.")["event_id"]
    _markup(lateral, said, remark)
    # Ошибку агент ОС вывел и из отклика потребителя «Мало фактов»: замечанием эксперта она не становится, даже если
    # те же слова есть у администратора.
    words = mark(admin, twin, verdict="approved", comment="Мало фактов о сроках работ.")["event_id"]
    _markup(twin, words, "Мало фактов", reactions=(_reaction(twin, "few_facts"),))

    assert _experts(monkeypatch, admin) == [f"Замечание: {remark}"]


def test_a_summary_remark_is_dated_by_the_admin_mark_and_never_replaces_the_admin_text_of_its_field(
        user, admin, contour, monkeypatch):
    rewritten, remarked, newer, newest = _cards(monkeypatch, [LATERAL, TWIN, "BetaServ wins Kuwait tender",
                                                              "GammaServ opens Dubai office"])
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

    # В эталоне две последние правки текста: замечание ко второй карточке старше них, а замечание к полю, которое
    # администратор переписал сам, не берётся, хотя его правка старше последних двух.
    assert _experts(monkeypatch, admin) == sorted(fresh.values())


def test_a_remark_on_a_field_the_admin_rewrote_takes_no_place_from_another_remark(user, admin, contour, monkeypatch):
    rewritten, remarked = _cards(monkeypatch, [LATERAL, TWIN])
    settings(admin, summary_check_edits=1)
    mark(admin, rewritten, verdict="approved", corrected_thesis="Нордвелл пробурил 12 горизонтальных участков в Омане.")
    valid = "digital twin это цифровой двойник"
    said = mark(admin, remarked, verdict="approved", comment=f"Замечание к переводу: {valid}.")["event_id"]
    _markup(remarked, said, valid)
    late = mark(admin, rewritten, verdict="approved",
                comment="Замечание к переводу: lateral это горизонтальный участок.")["event_id"]
    _markup(rewritten, late, "lateral это горизонтальный участок")

    # Самое свежее замечание стоит на поле, которое администратор переписал сам: оно не берётся и места не занимает, в
    # эталоне из одной строки замечание ко второй карточке (оно свежее правки текста).
    assert _experts(monkeypatch, admin) == [f"Замечание: {valid}"]
