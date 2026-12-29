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
from tests.os_journal_support import applied_to, business, cards, waiting
from tests.os_v2_support import (BULK, Models, fitted, jobs, mark, marks_contour,  # noqa: F401: фикстура
                                 run_marks)
from tests.otbor_support import contour  # noqa: F401: фикстура

HUMAN_TITLE = "Сервисная компания взяла контракт на ремонт 40 скважин в Западной Сибири"


def _edit(admin) -> dict:
    [found] = [one for one in waiting(admin)["decisions"] if one["kind"] == "edit"]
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
    row = applied_to(admin, signal_id)
    assert (row["participant"], row["changes"][0]["texts"][0]["after"]) == (
        True, "Контракт на ремонт 40 скважин в Западной Сибири")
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
    [change] = applied_to(admin, signal_id)["changes"]
    assert (change["label"], change["before"]) == ("Баллы", "81")


def test_undone_fitted_text_of_an_accepted_edit_leaves_the_os_reference(issue, marks_contour, monkeypatch):
    from oiltech_digest.db import rule_check_rows

    admin, colleague, a = issue["admin"], issue["colleague"], issue["a"]
    signal_id = business(a["hi"])
    mark(colleague, signal_id, corrected_title=HUMAN_TITLE)
    _accept(admin, _edit(admin)["id"])
    run_marks(monkeypatch, Models(fit={"title": fitted("Контракт на ремонт 40 скважин в Западной Сибири")}))
    assert [row["expected"] for row in rule_check_rows.summary_rows(["title"], None, 100)] == [HUMAN_TITLE]

    row = applied_to(admin, signal_id)
    undone = admin.post(f"/api/feedback-journal/actions/{row['id']}/undo", json={"change": 0})

    assert undone.status_code == 200, undone.text
    assert rule_check_rows.summary_rows(["title"], None, 100) == []


def test_text_of_an_edit_accepted_the_second_time_is_in_the_os_reference_again(issue, marks_contour, monkeypatch):
    """Принятие взяли назад и приняли снова: эталон смотрит на последнее применение, а не на отменённое первое."""
    from oiltech_digest.db import rule_check_rows

    admin, colleague, a = issue["admin"], issue["colleague"], issue["a"]
    mark(colleague, business(a["hi"]), corrected_title=HUMAN_TITLE)
    edit_id = _edit(admin)["id"]
    texts = []
    for _ in range(2):
        _accept(admin, edit_id)
        run_marks(monkeypatch, Models(fit={"title": fitted("Контракт на ремонт 40 скважин в Западной Сибири")}))
        texts.append([row["expected"] for row in rule_check_rows.summary_rows(["title"], None, 100)])
        assert admin.post(f"/api/feedback-journal/proposals/{edit_id}/undo").status_code == 200
        texts.append(rule_check_rows.summary_rows(["title"], None, 100))

    assert texts == [[HUMAN_TITLE], [], [HUMAN_TITLE], []]
