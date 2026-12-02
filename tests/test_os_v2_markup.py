"""ОС v2, недельный список правил агентов, шов 2: разметка сигнала агентом ОС через настоящий клиент воркера NL с
подставной моделью (tests/os_v2_support.py).

По каждой отметке (администратора и участника) агент ОС размечает карточку целиком: какой агент ошибся, на каком шаге,
в чём ошибка и как надо, касается ли только этой карточки, номера отметок и цитата. Во входе вся ОС карточки за 30 дней
без имён авторов. Одна задача на карточку, пока прежняя не выполнена; новая отметка размечает карточку заново и заменяет
разметку. Код ядра пишет только ошибки с агентом и шагом из списка, номерами отметок этой карточки и цитатой дословно из
их текста.
"""

from __future__ import annotations

from oiltech_digest import feedback_markup
from tests.digest_user_path_support import issue  # noqa: F401: фикстура
from tests.os_journal_support import business
from tests.os_v2_support import Models, error, jobs, mark, marks_contour, run_marks, signal_row  # noqa: F401: фикстура
from tests.otbor_support import contour  # noqa: F401: фикстура

ROUTINE = "Рядовой контракт без новизны"


def _errors(signal_id: int) -> list[tuple]:
    found = feedback_markup.of_signal(signal_id)
    return [(one["agent"], one["step"], one["only_this_card"], one["event_ids"]) for one in found["errors"]]


def test_every_mark_queues_one_markup_of_the_card_and_the_core_keeps_only_checked_errors(
        issue, marks_contour, monkeypatch):
    admin, colleague, a = issue["admin"], issue["colleague"], issue["a"]
    signal_id, other = business(a["hi"]), business(a["mid"])
    first = mark(colleague, signal_id, verdict="reject", reason=f"{ROUTINE}, брать не стоило")["event_id"]
    second = mark(admin, signal_id, verdict="approved", reason="Заголовок с опечаткой в названии компании")["event_id"]
    foreign = mark(colleague, other, reason="Подборка новостей, а не событие")["event_id"]

    assert [job["payload"]["signal_ids"] for job in jobs("feedback_mark")] == [[signal_id], [other]]
    models = Models(agent={signal_id: {"errors": [
        error("otbor", "decision", "взял рядовой контракт", "рядовые контракты без новизны не брать", [first], ROUTINE),
        error("summary", "title", "опечатка в названии", "исправить опечатку", [second], "опечаткой в названии",
              only=True),
        error("otbor", "taste", "шаг не из списка", "как надо", [first], ROUTINE),
        error("otbor", "decision", "чужая отметка", "как надо", [foreign], "Подборка новостей"),
        error("card", "region", "регион", "как надо", [first], "этого текста в отметках нет"),
    ]}, other: {"errors": []}})

    run_marks(monkeypatch, models)

    assert _errors(signal_id) == [("otbor", "decision", False, [first]), ("summary", "title", True, [second])]
    markup = feedback_markup.of_signal(signal_id)
    assert markup["errors"][0]["how"] == "рядовые контракты без новизны не брать"
    assert sorted(markup["refused"]) == sorted([
        "«Отбор»: шаг «taste» не из шагов агента «Отбор»",
        "«Отбор»: номера отметок не из этой карточки",
        "«Карточка»: цитаты нет в тексте отметок"])
    assert markup["event_ids"] == [first, second]
    [call] = [one for one in models.calls if one["name"] == "feedback_mark" and f"№{signal_id}" in one["input"]
              .splitlines()[0]]
    assert "@example.test" not in call["input"]
    assert f"Отметка №{first} (участник" in call["input"] and f"Отметка №{second} (администратор" in call["input"]
    assert "разметка сигнала" in call["instructions"] and "decision (решение и причина)" in call["instructions"]
    assert feedback_markup.of_signal(other)["errors"] == []


def test_a_new_mark_on_the_same_card_marks_it_up_again_and_replaces_the_markup(issue, marks_contour, monkeypatch):
    admin, colleague, a = issue["admin"], issue["colleague"], issue["a"]
    signal_id = business(a["hi"])
    first = mark(colleague, signal_id, verdict="reject", reason=ROUTINE)["event_id"]
    run_marks(monkeypatch, Models(agent={signal_id: {"errors": [
        error("otbor", "decision", "взял рядовой", "не брать рядовые", [first], ROUTINE)]}}))
    assert _errors(signal_id) == [("otbor", "decision", False, [first])]

    second = mark(admin, signal_id, verdict="reject", reason="Дата события 2023 год, а не 2025")["event_id"]
    models = Models(agent={signal_id: {"errors": [
        error("card", "event_date", "дата события не та", "брать дату из текста", [second], "Дата события 2023 год")]}})
    run_marks(monkeypatch, models)

    assert _errors(signal_id) == [("card", "event_date", False, [second])]
    assert feedback_markup.of_signal(signal_id)["event_ids"] == [first, second]
    assert f"Отметка №{first}" in models.calls[0]["input"]
    assert [job["status"] for job in jobs("feedback_mark")] == ["ok", "ok"]


def test_markup_answer_out_of_schema_is_not_written_and_a_mark_while_the_task_runs_waits_for_the_next_one(
        issue, marks_contour, monkeypatch):
    colleague, a = issue["colleague"], issue["a"]
    signal_id = business(a["hi"])
    first = mark(colleague, signal_id, reason=ROUTINE)["event_id"]
    second = mark(colleague, signal_id, reason="Подборка новостей")["event_id"]

    # Одна задача на карточку, пока прежняя не выполнена; вторая отметка ушла в ту же задачу (вход при выдаче).
    assert len(jobs("feedback_mark")) == 1
    run_marks(monkeypatch, Models(agent={signal_id: {"errors": "не список"}}))

    markup = feedback_markup.of_signal(signal_id)
    assert (markup["errors"], markup["refused"], markup["event_ids"]) == ([], ["разметка не по схеме"],
                                                                         [first, second])


def test_markup_input_shows_the_platform_score_band_and_decision_so_a_strong_mark_on_a_useful_card_is_a_scores_error(
        issue, marks_contour, monkeypatch):
    """Агент ОС сравнивает оценку человека с оценкой платформы: во входе балл со ступенью и «Решение платформы», как на
    экране; у карточки без баллов «без баллов» с причиной, а не 0. Положительная отметка «Сильный сигнал» у карточки со ступенью
    «полезный» с обоснованием, за что сигнал сильнее, становится ошибкой агента баллов."""
    admin, a = issue["admin"], issue["a"]
    useful = business(a["hi"], score=62, score_band="useful", maturity="watch")
    unscored = business(a["mid"])
    strong = mark(admin, useful, verdict="strong_signal",
                  reason="Смена ролей подрядчика и доступа к заказчику, сильный сигнал даже на раннем этапе")["event_id"]
    mark(admin, unscored, verdict="approved", reason="Полезный материал")
    models = Models(agent={useful: {"errors": [
        error("scores", "criteria", "ступень ниже оценки эксперта", "смену ролей и доступа оценивать выше",
              [strong], "Смена ролей подрядчика")]}, unscored: {"errors": []}})

    run_marks(monkeypatch, models)

    inputs = {int(one["input"].splitlines()[0].split("№", 1)[1]): one for one in models.calls
              if one["name"] == "feedback_mark"}
    assert "Балл платформы: 62 (ступень «полезный»)" in inputs[useful]["input"]
    assert "Решение платформы: Наблюдать" in inputs[useful]["input"]
    assert "Балл платформы: без баллов: ещё не оценена" in inputs[unscored]["input"]
    assert "сравни со ступенью в строке «Балл платформы»" in inputs[useful]["instructions"]
    assert _errors(useful) == [("scores", "criteria", False, [strong])]


def test_platform_decision_labels_match_the_showcase_screen():
    """Подписи «Решения платформы» во входе агента ОС те же, что на экране витрины."""
    import re
    from pathlib import Path

    from oiltech_digest import feedback_agent

    screen = Path(__file__).resolve().parents[1] / "frontend/src/features/signals/SignalRadarPage.tsx"
    block = re.search(r"const MATURITY_LABELS[^{]*\{(.*?)\};", screen.read_text(encoding="utf-8"), re.S).group(1)
    assert dict(re.findall(r'(\w+): "([^"]+)"', block)) == feedback_agent.PLATFORM_DECISION_RU


def test_score_line_names_whose_score_it_is_or_why_there_is_none():
    """Расхождение с оценкой человека ошибка агента баллов только у его балла: строка различает балл второго вызова,
    балл прежней цепочки до «Отбора», пересчёт и причины, по которым баллов нет. Число округляется, как на экране."""
    from oiltech_digest.feedback_agent import score_lines

    accepted = {"otbor_decision": "accept", "signal_category": "business"}
    cases = [
        ({**accepted, "score": 62.5, "score_band": "useful", "maturity": "watch"},
         {"Балл платформы": "63 (ступень «полезный»)", "Решение платформы": "Наблюдать"}),
        ({"otbor_decision": None, "score": 71.0, "score_band": None, "maturity": "shortlist"},
         {"Балл платформы": "71, балл прежней цепочки до «Отбора», агент баллов его не ставил",
          "Решение платформы": "Кандидат"}),
        ({"otbor_decision": "reject", "signal_category": "business", "score": None, "maturity": "reject"},
         {"Балл платформы": "без баллов: отклонено «Отбором»", "Решение платформы": "Отклонено"}),
        ({**accepted, "signal_category": "other", "score": None, "maturity": None},
         {"Балл платформы": "без баллов: категория «другое»"}),
        ({**accepted, "score": 80.0, "score_band": "strong", "scores_stale_since": "2026-12-02"},
         {"Балл платформы": "пересчитывается"}),
        ({**accepted, "score": None, "score_band": None}, {"Балл платформы": "без баллов: ещё не оценена"}),
        # Убрано людьми: «Отбор» брал, его балл остаётся; «не брать» здесь решение человека, а не «Отбора».
        ({"otbor_decision": "reject", "signal_category": "business", "score": 62.0, "score_band": "useful",
          "maturity": "reject", "card_set_by": {"otbor_decision": "human"},
          "human_removal": {"previous": {"otbor_decision": "accept", "maturity": "watch"}}},
         {"Балл платформы": "убрано людьми, «Отбор» брал; 62 (ступень «полезный»)",
          "Решение платформы": "убрано людьми (до этого: Наблюдать)"}),
        ({"otbor_decision": "reject", "signal_category": "business", "score": None, "maturity": "reject",
          "card_set_by": {"otbor_decision": "human"},
          "human_removal": {"previous": {"otbor_decision": "reject", "maturity": "reject"}}},
         {"Балл платформы": "без баллов: убрано людьми, «Отбор» тоже не брал",
          "Решение платформы": "убрано людьми (до этого: Отклонено)"}),
        ({"otbor_decision": "reject", "signal_category": "business", "score": None, "maturity": "reject",
          "card_set_by": {"otbor_decision": "human"}},
         {"Балл платформы": "без баллов: «не брать» решил человек", "Решение платформы": "Отклонено"}),
    ]
    assert [score_lines(card) for card, _ in cases] == [lines for _, lines in cases]


def test_a_card_removed_by_an_admin_noise_mark_shows_that_otbor_took_it_so_the_otbor_error_is_not_lost(
        issue, marks_contour, monkeypatch):
    """Отметка администратора «Низкая ценность / шум» сразу убирает карточку в «Убрано людьми» и пишет «не брать» в
    поля «Отбора». Во входе разметки это не «отклонено «Отбором»»: «Отбор» её брал, и его балл виден."""
    admin, a = issue["admin"], issue["a"]
    signal_id = business(a["hi"], score=62, score_band="useful", maturity="watch")
    noise = mark(admin, signal_id, verdict="reject", reason=f"{ROUTINE}, брать не стоило")["event_id"]
    assert signal_row(signal_id, "otbor_decision")["otbor_decision"] == "reject"
    models = Models(agent={signal_id: {"errors": [
        error("otbor", "decision", "взял рядовой контракт", "рядовые не брать", [noise], ROUTINE)]}})

    run_marks(monkeypatch, models)

    [call] = [one for one in models.calls if one["name"] == "feedback_mark"]
    assert "Балл платформы: убрано людьми, «Отбор» брал; 62 (ступень «полезный»)" in call["input"]
    assert "Решение платформы: убрано людьми (до этого: Наблюдать)" in call["input"]
    assert "отклонено «Отбором»" not in call["input"]
    assert _errors(signal_id) == [("otbor", "decision", False, [noise])]
