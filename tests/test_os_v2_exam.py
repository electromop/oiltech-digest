"""ОС v2, шов 2: проверка моделей задач по отметке на эталоне с подставной моделью.

Эталон с ядра только чтением: правки текста администратора и согласованные изменения атрибутов, без имён авторов. Сухой
прогон называет цену до запуска, только линейка gpt-6; прогон зовёт модели теми же функциями, что воркер, и считает
теми же проверками, что ядро, а совет называет самую дешёвую из прошедших.
"""

from __future__ import annotations

import json
from datetime import datetime

from oiltech_digest import feedback_marks_exam, feedback_review
from oiltech_digest.db import connection, feedback_store
from oiltech_digest.feed_window import MSK
from tests.digest_user_path_support import issue  # noqa: F401: фикстура
from tests.os_journal_support import business
from tests.os_v2_support import Models, attribute, fitted, mark, marks_contour  # noqa: F401: фикстура
from tests.otbor_support import contour  # noqa: F401: фикстура

TITLE = "Сервисная компания взяла контракт на ремонт 40 скважин в Западной Сибири"
# Подогнанный заголовок берёт «Ямале» только из сути карточки: ни в публикации, ни у эксперта его нет.
FITTED_TITLE = "Сервисная компания взяла контракт на ремонт 40 скважин на Ямале в Западной Сибири"
SINCE = datetime(2026, 11, 13, tzinfo=MSK)


def _agreed_region(admin, signal_id: int) -> int:
    """Согласованное изменение атрибута до ОС v2: предложение разбора ОС по отметке администратора, согласовано."""
    event_id = mark(admin, signal_id, verdict="approved")["event_id"]
    with connection.get_connection() as conn:
        conn.execute("UPDATE signal_feedback_events SET comment = %s WHERE id = %s",
                     ("Регион: Ближний Восток, а не Россия", event_id))
        conn.commit()
    card = feedback_store.review_cards([signal_id])[signal_id]
    change = feedback_review._change("region", {"region": "Ближний Восток"}, card, quote="Регион: Ближний Восток",
                                     event_ids=[event_id])
    feedback_review._write_proposal(signal_id, [change], slice_id=None, model="gpt-6-sol")
    [proposal] = [row for row in admin.get("/api/feedback-journal", params={"kind": "signal_proposal"}).json()["entries"]]
    response = admin.post(f"/api/feedback-journal/proposals/{proposal['id']}/decision", json={"decision": "approve"})
    assert response.status_code == 200, response.text
    return event_id


def test_exam_pack_has_admin_texts_and_agreed_attributes_without_names_and_the_dry_run_names_the_price(
        issue, marks_contour, monkeypatch):
    admin, a = issue["admin"], issue["a"]
    # Суть «Сути и перевода» называет Ямал: имя есть только в карточке, проверка эталона берёт его, как ядро.
    text_card = business(a["hi"], summary="Сервисная компания ремонтирует скважины на Ямале.")
    region_card = business(a["mid"], region="Россия")
    mark(admin, text_card, corrected_title=TITLE)
    event_id = _agreed_region(admin, region_card)

    pack = feedback_marks_exam.build_pack(SINCE)

    assert "@example.test" not in json.dumps(pack, ensure_ascii=False, default=str)
    assert [(row["field"], row["human"]) for row in pack["fit"]] == [("title", TITLE)]
    [row] = pack["agent"]
    assert (row["expected"], row["card"]["Регион"]) == ([{"field": "region", "value": "Ближний Восток"}], "Россия")
    plan = feedback_marks_exam.plan(pack, fit_models=("gpt-6-luna", "gpt-6-sol"), agent_models=("gpt-6-sol",),
                                    reasoning="low")
    luna, sol = plan["fit"]
    assert (luna["calls"], sol["calls"], luna["cost_usd"] < sol["cost_usd"]) == (1, 1, True)
    try:
        feedback_marks_exam.plan(pack, fit_models=("gpt-5-mini",), agent_models=(), reasoning="low")
    except feedback_marks_exam.ExamError as exc:
        assert "не из линейки gpt-6" in str(exc)
    else:
        raise AssertionError("модель не из линейки gpt-6 прошла")

    models = Models(fit={"title": fitted(FITTED_TITLE)},
                    agent={region_card: [attribute("region", "Ближний Восток", event_id, "Регион: Ближний Восток")]})
    report = feedback_marks_exam.run(pack, fit_models=("gpt-6-luna",), agent_models=("gpt-6-sol",), reasoning="low",
                                     client=models)

    assert (report["fit"][0]["passed"], report["agent"][0]["f1"]) == (1.0, 1.0)
    assert report["advice"] == {"fit": "gpt-6-luna", "agent": "gpt-6-sol"}
