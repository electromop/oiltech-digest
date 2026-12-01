"""Отрицательные отклики потребителя выпуска и правила агентов (#200, спека #197; ОС v2), шов 2: разметка сигнала и
недельный срез через настоящий клиент воркера NL с подставной моделью (tests/os_v2_support.py).

Отрицательные отклики потребителя («Не про нефтесервис», «Ошибка в карточке», «Не новое», «Мало фактов») карточку не
меняют. Они идут во вход разметки сигнала агентом ОС рядом с отметками людей, без автора, с ролью «сотрудник
потребителя»; ошибка в разметке может ссылаться на отклик отдельным номером и цитировать его подпись. Неделя с одними
откликами (отметок людей нет, разметок нет) недельного сведения не ставит: вызов модели не оплачивается."""

from __future__ import annotations

from datetime import datetime

from oiltech_digest import cli, exchange_packages, feedback_markup, feedback_slice
from oiltech_digest.db import connection
from oiltech_digest.feed_window import MSK
from tests.digest_user_path_support import SEPT
from tests.digest_user_path_support import issue  # noqa: F401: фикстура выпуска
from tests.exchange_consumer import reactions
from tests.exchange_support import exchange  # noqa: F401: фикстура обмена
from tests.exchange_support import HEADERS, point
from tests.os_journal_support import business, cards, today_settings
from tests.os_v2_support import Models, error, mark, marks_contour, run_marks  # noqa: F401: фикстура
from tests.otbor_support import contour  # noqa: F401: фикстура

DAY = "2026-10-06"


def _send(exchange, number: int, items) -> list[int]:
    """Пакет откликов от потребителя; номера принятых откликов по порядку."""
    answer = exchange.consumer.send_reactions(point(), HEADERS, number, exchange.consumer.seal(reactions(number, items)))
    assert answer.status_code == 200, answer.text
    with connection.get_connection() as conn:
        return [int(row[0]) for row in conn.execute(
            "SELECT id FROM exchange_reactions WHERE package_number = %s ORDER BY position", (number,)).fetchall()]


def test_reactions_go_into_the_markup_of_the_card_and_change_no_card(exchange, marks_contour, monkeypatch):
    admin, colleague = exchange.admin, exchange.colleague
    quiet, marked = business(exchange.a["hi"]), business(exchange.a["mid"])
    exchange_packages.build_addition([quiet, marked], SEPT, by="test")
    exchange.take()
    ids = _send(exchange, 1, [(quiet, "few_facts", True, DAY), (marked, "not_new", True, DAY)])
    before = cards(admin)
    event = mark(colleague, marked, reason="Это уже было в прошлом месяце")["event_id"]

    models = Models(agent={marked: {"errors": [
        error("dedup", "same_event", "не склеил с событием прошлого месяца", "склеивать повтор события", [event],
              "Не новое", reactions=[ids[1]]),
        error("dedup", "same_event", "чужой отклик", "как надо", [], "Мало фактов", reactions=[ids[0]])]}})
    run_marks(monkeypatch, models)

    [call] = [one for one in models.calls if one["name"] == "feedback_mark"]
    assert f"Отклик №{ids[1]} (сотрудник потребителя, {DAY}): Не новое" in call["input"]
    assert f"Отклик №{ids[0]}" not in call["input"]
    markup = feedback_markup.of_signal(marked)
    assert [(one["agent"], one["reaction_ids"]) for one in markup["errors"]] == [("dedup", [ids[1]])]
    assert markup["refused"] == ["«Дедуп»: номера отметок не из этой карточки"]
    after = cards(admin)
    assert {one: (after[one]["title_ru"], after[one]["summary"]) for one in (quiet, marked)} == {
        one: (before[one]["title_ru"], before[one]["summary"]) for one in (quiet, marked)}


def test_a_week_with_only_reactions_makes_no_weekly_call(exchange, marks_contour, monkeypatch):
    admin = exchange.admin
    signal_id = business(exchange.a["hi"])
    exchange_packages.build_addition([signal_id], SEPT, by="test")
    exchange.take()
    _send(exchange, 1, [(signal_id, "card_error", True, DAY), (signal_id, "not_oilfield", True, DAY)])
    today_settings(admin)
    moment = datetime.now(MSK)
    monkeypatch.setattr(feedback_slice, "_now", lambda: moment)

    cli.main(["feedback-slice"])
    models = Models()
    run_marks(monkeypatch, models)

    assert models.calls == []
    [done] = admin.get("/api/feedback-journal/overview").json()["slices"]
    assert (done["status"], done["note"]) == ("done", "новых разметок нет")
    assert signal_id in cards(admin)
