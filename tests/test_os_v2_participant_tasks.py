"""ОС v2, правки участников, шов 2: принятая правка участника идёт к моделям тем же путём, что отметка
администратора, через настоящий клиент воркера NL с подставной моделью (tests/os_v2_support.py).

До решения администратора задач по отметке участника нет. «Принять» ставит их как по отметке администратора: текст
участника подгоняет «Суть и перевод» (текст участника за основу, итог записью правки с автором отметки), «Оценка
завышена» пересчитывает баллы с обоснованием участника во входе и не поднимает ступень.
"""

from __future__ import annotations

from oiltech_digest.db import connection
from tests.card_pipeline_support import even, scores
from tests.digest_user_path_support import issue  # noqa: F401: фикстура
from tests.os_journal_support import business, cards
from tests.os_v2_support import (BULK, Models, applied_entry, fitted, jobs, mark, marks_contour,  # noqa: F401: фикстура
                                 run_marks)
from tests.otbor_support import contour  # noqa: F401: фикстура

HUMAN_TITLE = "Сервисная компания взяла контракт на ремонт 40 скважин в Западной Сибири"


def _edit(admin) -> dict:
    response = admin.get("/api/feedback-journal", params={"tab": "proposed", "week": "all", "limit": 200})
    assert response.status_code == 200, response.text
    [found] = response.json()["entries"]
    return found


def _accept(admin, edit_id: int) -> dict:
    response = admin.post(f"/api/feedback-journal/proposals/{edit_id}/decision", json={"decision": "approve"})
    assert response.status_code == 200, response.text
    return response.json()


def test_participant_title_goes_to_the_summary_agent_only_after_the_admin_accepts_it_and_lands_fitted(
        issue, marks_contour, monkeypatch):
    admin, colleague, analyst, a = issue["admin"], issue["colleague"], issue["analyst"], issue["a"]
    signal_id = business(a["hi"])
    mark(colleague, signal_id, corrected_title=HUMAN_TITLE)
    assert jobs("signal_summary") == []

    assert _accept(admin, _edit(admin)["id"])["pending"] == ["fit"]
    [job] = jobs("signal_summary")
    assert (job["queue"], job["payload"]["mode"], job["payload"]["trigger"]) == (BULK, "fit", "feedback")
    models = Models(fit={"title": fitted("Контракт на ремонт 40 скважин в Западной Сибири")})

    run_marks(monkeypatch, models)

    assert cards(analyst)[signal_id]["title_ru"] == "Контракт на ремонт 40 скважин в Западной Сибири"
    [call] = [one for one in models.calls if one["name"] != "feedback_mark"]
    assert f"Заголовок эксперта: {HUMAN_TITLE}" in call["input"]
    row = applied_entry(admin, signal_id)
    assert (row["result"], row["accepted_from"]["author"]) == ("Заголовок подогнан", "colleague@example.test")
    assert row["changes"][0]["layers"]["title"]["human"] == HUMAN_TITLE
    # Итог подгонки: запись правки с автором отметки, участником.
    with connection.get_connection() as conn:
        [author] = conn.execute("SELECT user_id FROM signal_feedback_events WHERE event_type = 'text_fit'").fetchone()
    assert author == colleague.id
    assert _edit(admin)["result"] == "Принято: Заголовок подогнан"


def test_accepted_overrated_rescores_with_the_participant_reason_and_never_writes_a_higher_band(
        issue, marks_contour, monkeypatch):
    admin, colleague, analyst, a = issue["admin"], issue["colleague"], issue["analyst"], issue["a"]
    signal_id = business(a["hi"], score=81, score_band="strong", score_profile="business",
                         scores_recipe={"agent": "signal_scores"})
    mark(colleague, signal_id, verdict="overrated", reason="Масштаб скромный")
    assert jobs("signal_scores") == []

    assert _accept(admin, _edit(admin)["id"])["pending"] == ["scores"]
    models = Models(scores={"Материал hi": scores(even("business", 50))})

    run_marks(monkeypatch, models)

    [call] = [one for one in models.calls if one["name"] != "feedback_mark"]
    assert "Оценка эксперта: «Оценка завышена»" in call["input"]
    assert "Обоснование эксперта: Масштаб скромный" in call["input"]
    assert cards(analyst)[signal_id]["score"] < 81
    assert applied_entry(admin, signal_id)["result"].startswith("Баллы: 81 → ")


def test_undone_fitted_text_of_an_accepted_edit_leaves_the_os_reference(issue, marks_contour, monkeypatch):
    from oiltech_digest.db import rule_check_rows

    admin, colleague, a = issue["admin"], issue["colleague"], issue["a"]
    signal_id = business(a["hi"])
    mark(colleague, signal_id, corrected_title=HUMAN_TITLE)
    _accept(admin, _edit(admin)["id"])
    run_marks(monkeypatch, Models(fit={"title": fitted("Контракт на ремонт 40 скважин в Западной Сибири")}))
    assert [row["expected"] for row in rule_check_rows.summary_rows(["title"], None, 100)] == [HUMAN_TITLE]

    row = applied_entry(admin, signal_id)
    undone = admin.post(f"/api/feedback-journal/actions/{row['action_id']}/undo", json={"change": 0})

    assert undone.status_code == 200, undone.text
    assert rule_check_rows.summary_rows(["title"], None, 100) == []
