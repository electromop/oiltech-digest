"""Отрицательные отклики потребителя выпуска и недельный срез (#200, спека #197; ОС v2, спека #205), шов 2: недельный
срез и разбор ОС через настоящий клиент воркера NL с подставной моделью (tests/os_journal_support.py).

До ОС v2 отрицательные отклики с прошлого среза входили в пакет среза как отметки без автора и обосновывали предложения
правок карточки. С ОС v2 срез правок карточки не предлагает, поэтому откликов не берёт: в разборе только вызов о
правилах эксперта по отметкам людей, неделя с одними откликами разбора не ставит (вызов модели не оплачивается), карточку
отклики не меняют. Отклики по-прежнему принимает точка обмена и показывает «Журнал обмена»."""

from __future__ import annotations

from oiltech_digest import exchange_packages
from oiltech_digest.db import connection
from tests.digest_user_path_support import SEPT
from tests.digest_user_path_support import issue  # noqa: F401: фикстура выпуска
from tests.exchange_consumer import reactions
from tests.exchange_support import exchange  # noqa: F401: фикстура обмена
from tests.exchange_support import HEADERS, point
from tests.os_journal_support import business, cards, journal, mark, review
from tests.otbor_support import contour  # noqa: F401: фикстура

DAY = "2026-10-06"


def _send(exchange, number: int, items) -> list[int]:
    """Пакет откликов от потребителя; номера принятых откликов по порядку."""
    answer = exchange.consumer.send_reactions(point(), HEADERS, number, exchange.consumer.seal(reactions(number, items)))
    assert answer.status_code == 200, answer.text
    with connection.get_connection() as conn:
        return [int(row[0]) for row in conn.execute(
            "SELECT id FROM exchange_reactions WHERE package_number = %s ORDER BY position", (number,)).fetchall()]


def _collect(person) -> dict:
    answer = person.post("/api/feedback-journal/slices")
    assert answer.status_code == 200, answer.text
    return answer.json()


def test_reactions_do_not_come_into_the_slice_and_change_no_card(exchange, contour, monkeypatch):
    admin, colleague = exchange.admin, exchange.colleague
    quiet, marked = business(exchange.a["hi"]), business(exchange.a["mid"])
    exchange_packages.build_addition([quiet, marked], SEPT, by="test")
    exchange.take()
    mark(colleague, marked, comment="Это уже было в прошлом месяце")
    ids = _send(exchange, 1, [(quiet, "few_facts", True, DAY), (quiet, "not_oilfield", True, DAY),
                              (marked, "not_new", True, DAY)])
    assert len(ids) == 3
    before = cards(admin)

    # В срез идёт только карточка с новой отметкой человека; разбор: один вызов о правилах, по карточкам вызовов нет.
    assert _collect(admin)["signals"] == 1
    model = review(monkeypatch, {})
    assert model.calls == []
    [rules_call] = model.rules_calls
    assert "Отклик №" not in rules_call["input"] and "сотрудник потребителя" not in rules_call["input"]
    assert journal(admin, kind="signal_proposal") == []
    # «Не про нефтесервис» и «Мало фактов» карточку не убирают и не меняют.
    after = cards(admin)
    assert {one: (after[one]["title_ru"], after[one]["summary"]) for one in (quiet, marked)} == {
        one: (before[one]["title_ru"], before[one]["summary"]) for one in (quiet, marked)}


def test_a_week_with_only_reactions_makes_no_review_call(exchange, contour, monkeypatch):
    admin = exchange.admin
    signal_id = business(exchange.a["hi"])
    exchange_packages.build_addition([signal_id], SEPT, by="test")
    exchange.take()
    _send(exchange, 1, [(signal_id, "card_error", True, DAY), (signal_id, "not_oilfield", True, DAY)])

    collected = _collect(admin)
    assert (collected["status"], collected["signals"]) == ("done", 0)
    model = review(monkeypatch, {})
    assert (model.calls, model.rules_calls) == ([], [])
    [done] = admin.get("/api/feedback-journal/overview").json()["slices"]
    assert (done["status"], done["note"]) == ("done", "новых отметок нет")
    assert signal_id in cards(admin)
