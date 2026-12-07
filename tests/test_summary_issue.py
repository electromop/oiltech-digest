"""Суть до 600 знаков в выпуске и пакете: выпуск (PDF, DOCX, письмо) печатает начало сути, целые предложения до 330
знаков, в прежнем формате; пакет потребителю отдаёт суть целиком. Правка администратора с экрана «Дайджест» правит
весь текст, не длиннее 600: выпуск печатает начало правленого, пакет: правленый целиком. Начало печатают выпуски с
ноября 2026 (digest_materials.SUMMARY_LEAD_SINCE); прежние выпуски печатаются как раньше (test_digest_issue_pdf,
отпечатки письма и DOCX в test_digest_user_export)."""

from __future__ import annotations

from io import BytesIO
from zipfile import ZipFile

from oiltech_digest import exchange_packages
from oiltech_digest.db import connection
from oiltech_digest.processing import digest_pdf
from tests.digest_user_path_support import add_signal, msk, set_card
from tests.digest_user_path_support import issue  # noqa: F401: фикстура выпуска
from tests.exchange_support import exchange  # noqa: F401: фикстура обмена
from tests.exchange_support import freeze, ready

NOV = "2026-11"
# Пять предложений: первые три вместе 251 знак (начало), с четвёртым 333.
FIRST = "Подрядчик начал бурение двадцати скважин на шельфовом месторождении в Северном море."
SECOND = "Работы ведут с самоподъёмной установки, заказчик расширяет программу заканчивания."
THIRD = "Компания планирует закончить первую очередь к весне, испытания новых долот впереди."
FOURTH = "По данным компании, бюджет программы вырос на треть по сравнению с прошлым годом."
FIFTH = "Участники проекта называют сроки поставки оборудования главным риском программы."
LEAD = f"{FIRST} {SECOND} {THIRD}"
WHOLE = f"{LEAD} {FOURTH} {FIFTH}"

EDITED_LEAD = f"Эксперт уточнил суть. {LEAD}"
DETAIL = "Подробности правки эксперта, которые идут в карточку и пакет потребителю."
EDITED = f"{EDITED_LEAD} {' '.join([DETAIL] * 4)}"


def _materials(person) -> dict[int, dict]:
    return {material["signal_id"]: material
            for section in person.issue_content(NOV)["sections"] for material in section["materials"]}


def _pdf_html(person) -> str:
    return digest_pdf.html(person.issue_content(NOV), files_dir=None)


def _letter(person) -> str:
    return person.get("/api/digest-email", params={"month": NOV, "limit": 500, "min_score": 0}).text


def _docx(person) -> str:
    with ZipFile(BytesIO(person.export("docx", NOV))) as archive:
        return archive.read("word/document.xml").decode("utf-8")


def test_issue_prints_the_lead_and_the_package_sends_the_whole_summary_also_after_an_admin_edit(
        exchange, monkeypatch):
    assert len(LEAD) <= 330 < len(f"{LEAD} {FOURTH}") and len(WHOLE) <= 600
    assert len(EDITED_LEAD) <= 330 < len(f"{EDITED_LEAD} {DETAIL}") and len(EDITED) <= 600
    freeze(monkeypatch, msk(2026, 11, 20, 12, 0))
    analyst, admin = exchange.analyst, exchange.admin
    nov = add_signal("nov", first_seen=msk(2026, 11, 12, 10, 0), evidence_published=msk(2026, 11, 11, 9, 0))
    set_card(nov, summary=WHOLE)
    analyst.mark_signal(nov)
    ready(nov)

    # Экран «Дайджест» правит суть целиком; PDF печатает начало; письмо и DOCX, как раньше, режут по площади карточки
    # (до 250 знаков целыми предложениями), но из начала.
    assert _materials(analyst)[nov]["summary"] == WHOLE
    pdf = _pdf_html(analyst)
    assert LEAD in pdf and FOURTH not in pdf
    for printed in (_letter(analyst), _docx(analyst)):
        assert f"{FIRST} {SECOND}" in printed and THIRD not in printed and FOURTH not in printed

    # Правка администратора с экрана «Дайджест»: весь текст, не длиннее 600 знаков; длиннее отказ, текст не режется.
    too_long = admin.patch(f"/api/signals/{nov}/issue-material", json={"summary": f"{EDITED} {'Слово. ' * 10}"})
    assert too_long.status_code == 422
    edited = admin.patch(f"/api/signals/{nov}/issue-material", json={"summary": EDITED})
    assert edited.status_code == 200, edited.text
    # Часы базы не заморожены: правка подана в ноябре, до закрытия месяца, как на проде.
    with connection.get_connection() as conn:
        conn.execute("UPDATE signal_feedback_events SET created_at = %s WHERE signal_id = %s",
                     (msk(2026, 11, 20, 13, 0), nov))
        conn.commit()
    assert _materials(analyst)[nov]["summary"] == EDITED
    freeze(monkeypatch, msk(2026, 12, 12, 9, 0))

    pdf = _pdf_html(analyst)
    assert EDITED_LEAD in pdf and DETAIL not in pdf
    exchange_packages.build_release(NOV, by="test")
    [package] = exchange.take()
    [card] = package["cards"]
    assert card["summary"] == EDITED
