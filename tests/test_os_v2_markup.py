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
from tests.os_v2_support import Models, error, jobs, mark, marks_contour, run_marks  # noqa: F401: фикстура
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
