"""ОС v2, отклики потребителя выпуска в журнале ОС, шов 1: HTTP API платформы на тестовой базе.

Отрицательные отклики потребителя («Не про нефтесервис», «Ошибка в карточке», «Не новое», «Мало фактов») видны
администратору в «Ждут решения» к сведению: строка на карточку с видами и днями откликов. Карточку отклики не меняют: по
ним решает отметка администратора. Положительные отклики и снятые в строку не идут. Участник их не видит.
"""

from __future__ import annotations

from oiltech_digest import exchange_packages
from oiltech_digest.db import connection
from tests.digest_user_path_support import SEPT
from tests.digest_user_path_support import issue  # noqa: F401: фикстура выпуска
from tests.exchange_consumer import reactions
from tests.exchange_support import exchange  # noqa: F401: фикстура обмена
from tests.exchange_support import HEADERS, point
from tests.os_journal_support import business, cards, settings, waiting
from tests.otbor_support import contour  # noqa: F401: фикстура

DAY = "2026-10-06"


def _send(exchange, number: int, items) -> None:
    sealed = exchange.consumer.seal(reactions(number, items))
    answer = exchange.consumer.send_reactions(point(), HEADERS, number, sealed)
    assert answer.status_code == 200, answer.text


def test_negative_consumer_reactions_show_per_card_for_the_admin_and_change_nothing(exchange, contour):
    admin, colleague = exchange.admin, exchange.colleague
    quiet, other = business(exchange.a["hi"]), business(exchange.a["mid"])
    exchange_packages.build_addition([quiet, other], SEPT, by="test")
    exchange.take()
    before = cards(admin)
    _send(exchange, 1, [(quiet, "few_facts", True, DAY), (quiet, "not_oilfield", True, DAY),
                        (other, "save", True, DAY), (other, "not_new", True, DAY), (other, "not_new", False, DAY)])

    found = waiting(admin)

    [row] = found["decisions"]
    assert (row["kind"], row["signal_id"], row["outcome"], found["counts"]["waiting"]) == ("reaction", quiet, None, 0)
    assert row["result"] == "Не про нефтесервис: 1 · Мало фактов: 1"
    assert [(one["reaction"], one["day"]) for one in row["reactions"]] == [
        ("Мало фактов", DAY), ("Не про нефтесервис", DAY)]
    after = cards(admin)
    assert {one: (after[one]["title_ru"], after[one]["summary"]) for one in (quiet, other)} == {
        one: (before[one]["title_ru"], before[one]["summary"]) for one in (quiet, other)}
    settings(admin, tab_visible_to="all")
    assert waiting(colleague)["decisions"] == []
    with connection.get_connection() as conn:
        assert conn.execute("SELECT count(*) FROM feedback_actions").fetchone()[0] == 0
