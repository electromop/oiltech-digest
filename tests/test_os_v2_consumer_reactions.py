"""ОС v2, отклики потребителя выпуска в журнале ОС, шов 1: HTTP API платформы на тестовой базе.

Отрицательные отклики потребителя («Не про нефтесервис», «Ошибка в карточке», «Не новое», «Мало фактов») видны
администратору во вкладке журнала «Предложено потребителями (RAG)»: строка на карточку с видами и днями откликов, без
кнопок, «к сведению». Карточку отклики не меняют: по ним решает отметка администратора. Положительные отклики и снятые
в строку не идут. Участнику вкладка закрыта.
"""

from __future__ import annotations

from oiltech_digest import exchange_packages
from oiltech_digest.db import connection
from tests.digest_user_path_support import SEPT
from tests.digest_user_path_support import issue  # noqa: F401: фикстура выпуска
from tests.exchange_consumer import reactions
from tests.exchange_support import exchange  # noqa: F401: фикстура обмена
from tests.exchange_support import HEADERS, point
from tests.os_journal_support import business, cards
from tests.otbor_support import contour  # noqa: F401: фикстура

DAY = "2026-10-06"


def _send(exchange, number: int, items) -> None:
    sealed = exchange.consumer.seal(reactions(number, items))
    answer = exchange.consumer.send_reactions(point(), HEADERS, number, sealed)
    assert answer.status_code == 200, answer.text


def _consumer_tab(person, **params):
    return person.get("/api/feedback-journal", params={"tab": "consumer", "week": "all", "limit": 200, **params})


def test_negative_consumer_reactions_show_per_card_for_the_admin_and_change_nothing(exchange, contour):
    admin, colleague = exchange.admin, exchange.colleague
    quiet, other = business(exchange.a["hi"]), business(exchange.a["mid"])
    exchange_packages.build_addition([quiet, other], SEPT, by="test")
    exchange.take()
    before = cards(admin)
    _send(exchange, 1, [(quiet, "few_facts", True, DAY), (quiet, "not_oilfield", True, DAY),
                        (other, "save", True, DAY), (other, "not_new", True, DAY), (other, "not_new", False, DAY)])

    response = _consumer_tab(admin)

    assert response.status_code == 200, response.text
    [row] = response.json()["entries"]
    assert (row["signal_id"], row["kind"], row["status_label"], row["role_label"], row["can_decide"]) == (
        quiet, "consumer_reactions", "к сведению", "сотрудник потребителя", False)
    assert row["result"] == "Не про нефтесервис: 1 · Мало фактов: 1"
    assert [(one["reaction"], one["day"]) for one in row["reactions"]] == [
        ("Мало фактов", DAY), ("Не про нефтесервис", DAY)]
    [only] = _consumer_tab(admin, reaction="not_oilfield").json()["entries"]
    assert [one["reaction"] for one in only["reactions"]] == ["Не про нефтесервис"]
    assert _consumer_tab(admin, q=f"#{other}").json()["entries"] == []
    after = cards(admin)
    assert {one: (after[one]["title_ru"], after[one]["summary"]) for one in (quiet, other)} == {
        one: (before[one]["title_ru"], before[one]["summary"]) for one in (quiet, other)}
    assert _consumer_tab(colleague).status_code == 403
    with connection.get_connection() as conn:
        assert conn.execute("SELECT count(*) FROM feedback_actions").fetchone()[0] == 0
