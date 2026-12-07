"""Суть до 600 знаков в выпуске и пакете: выпуск (PDF, DOCX, письмо) печатает начало сути, целые предложения до 330
знаков, в прежнем формате; пакет потребителю отдаёт суть целиком. Правка администратора правит весь текст: выпуск
печатает начало правленого, пакет: правленый целиком. Экран «Дайджест» правит суть целиком."""

from __future__ import annotations

from io import BytesIO
from zipfile import ZipFile

from oiltech_digest import exchange_packages
from oiltech_digest.db import connection, repository
from oiltech_digest.processing import digest_pdf
from tests.digest_user_path_support import SEPT, msk, set_card
from tests.digest_user_path_support import issue  # noqa: F401: фикстура выпуска
from tests.exchange_support import exchange  # noqa: F401: фикстура обмена
from tests.exchange_support import freeze, ready

# Пять предложений: первые три вместе 299 знаков (начало), с четвёртым больше 330.
FIRST = "Подрядчик начал бурение двадцати скважин на шельфовом месторождении в Северном море."
SECOND = "Работы ведут с самоподъёмной установки, заказчик расширяет программу заканчивания."
THIRD = "Компания планирует закончить первую очередь к весне, испытания новых долот впереди."
FOURTH = "По данным компании, бюджет программы вырос на треть по сравнению с прошлым годом."
FIFTH = "Участники проекта называют сроки поставки оборудования главным риском программы."
LEAD = f"{FIRST} {SECOND} {THIRD}"
WHOLE = f"{LEAD} {FOURTH} {FIFTH}"

EDITED_LEAD = f"Эксперт уточнил суть. {LEAD}"
EDITED = f"{EDITED_LEAD} {'Подробности правки эксперта, которые идут в карточку и пакет потребителю. ' * 4}".strip()


def _materials(person) -> dict[int, dict]:
    return {material["signal_id"]: material
            for section in person.issue_content(SEPT)["sections"] for material in section["materials"]}


def _pdf_html(person) -> str:
    return digest_pdf.html(person.issue_content(SEPT), files_dir=None)


def _letter(person) -> str:
    return person.get("/api/digest-email", params={"month": SEPT, "limit": 500, "min_score": 0}).text


def _docx(person) -> str:
    with ZipFile(BytesIO(person.export("docx"))) as archive:
        return archive.read("word/document.xml").decode("utf-8")


def test_issue_prints_the_lead_and_the_package_sends_the_whole_summary_also_after_an_admin_edit(
        exchange, monkeypatch):
    assert len(LEAD) <= 330 < len(f"{LEAD} {FOURTH}") and len(WHOLE) <= 600
    assert len(EDITED_LEAD) <= 330 < len(EDITED) <= 600
    analyst, admin, sep = exchange.analyst, exchange.admin, exchange.s["sep"]
    set_card(sep, summary=WHOLE)
    analyst.mark_signal(sep)
    ready(sep)

    # Экран «Дайджест» правит суть целиком; PDF печатает начало; письмо и DOCX, как раньше, из начала по площади
    # карточки (до 250 знаков целыми предложениями).
    assert _materials(analyst)[sep]["summary"] == WHOLE
    pdf = _pdf_html(analyst)
    assert LEAD in pdf and FOURTH not in pdf
    for printed in (_letter(analyst), _docx(analyst)):
        assert f"{FIRST} {SECOND}" in printed and THIRD not in printed and FOURTH not in printed

    # Правка администратора до закрытия месяца: весь текст.
    event_id = repository.record_signal_feedback_event(None, "comment_added", signal_id=sep, user_id=admin.id,
                                                       corrected_thesis=EDITED)
    with connection.get_connection() as conn:
        conn.execute("UPDATE signal_feedback_events SET created_at = %s WHERE id = %s",
                     (msk(2026, 9, 29, 13), event_id))
        conn.commit()
    freeze(monkeypatch, exchange.after_close)

    pdf = _pdf_html(analyst)
    assert EDITED_LEAD in pdf and "Подробности правки" not in pdf
    exchange_packages.build_release(SEPT, by="test")
    [package] = exchange.take()
    [card] = package["cards"]
    assert card["summary"] == EDITED
