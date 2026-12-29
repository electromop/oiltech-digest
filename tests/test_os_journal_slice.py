"""Прежние предложения по карточке и выборка отклонённого: команда среза и HTTP API платформы на тестовой базе.

Правок карточки срез больше не предлагает (их сразу делает отметка администратора), а правила агентам сводит недельное
сведение (tests/test_os_v2_weekly.py). Прежнее согласованное предложение видно в «Уже применено», и его можно отменить,
решать прежние нельзя. В первый понедельник месяца в «Ждут решения» приходит выборка отклонённого «Отбором».
"""

from __future__ import annotations

from datetime import datetime, timedelta

from oiltech_digest import cli, feed_window, feedback_slice
from oiltech_digest.db import connection, repository
from oiltech_digest.feed_window import MSK
from tests.digest_user_path_support import issue  # noqa: F401: фикстура
from tests.digest_user_path_support import msk, set_card
from tests.os_journal_support import applied, business, cards, mark, old_proposal, outcomes, settings, waiting
from tests.otbor_support import contour  # noqa: F401: фикстура
from tests.signal_card_support import tag


def test_the_tab_is_closed_to_participants_until_the_setting_opens_it(issue, contour, monkeypatch):
    """Решение владельца 16.11: вкладку «Обратная связь» видит только администратор, у участника нет пункта меню (флаг
    сессии feedback_tab). Настройки нет, значит раздел закрыт. Значок «ждёт решения» на карточке с ОС v2 только у
    администратора и только при ждущей правке участника (test_os_v2_participant_edits.py): прежнее предложение разбора ОС
    его не даёт."""
    admin, colleague = issue["admin"], issue["colleague"]
    signal_id = business(issue["a"]["hi"], technology_maturity="прототип")
    ids = [mark(colleague, signal_id, comment="Это уже пилот у оператора, не прототип")["event_id"]]
    old = old_proposal(signal_id, "technology_maturity", {"technology_maturity": "пилот/ОПИ"}, ids,
                       "уже пилот у оператора", status="pending")
    assert "больше не решаются" in _refused(admin, old) and waiting(admin)["counts"]["waiting"] == 0

    def seen(person) -> tuple:
        response = person.get("/api/auth/me")
        assert response.status_code == 200, response.text
        return response.json()["user"]["feedback_tab"], cards(person)[signal_id]["feedback_pending"]

    assert (seen(colleague), seen(admin)) == ((False, None), (True, None))
    assert colleague.get("/api/feedback-journal/waiting").status_code == 403
    settings(admin, tab_visible_to="all")
    assert (seen(colleague), seen(admin)) == ((True, None), (True, None))


def _refused(person, proposal_id: int) -> str:
    """Решить прежнее предложение нельзя ни в одну сторону: ответ 409 с причиной."""
    answers = [person.post(f"/api/feedback-journal/proposals/{proposal_id}/decision", json={"decision": decision})
               for decision in ("approve", "dismiss")]
    assert [one.status_code for one in answers] == [409, 409]
    return answers[0].json()["detail"]


def test_old_proposals_are_never_decided_again_and_the_applied_one_can_be_undone(issue, contour):
    admin, colleague, a = issue["admin"], issue["colleague"], issue["a"]
    stage, kind, region = (business(a[key], technology_maturity="прототип", region="Россия")
                           for key in ("hi", "mid", "low"))
    applied_id = old_proposal(stage, "technology_maturity", {"technology_maturity": "пилот/ОПИ"}, [], "уже пилот")
    refused = old_proposal(kind, "event_type", {"event_type": "контракт"}, [], "контракт",
                           status="approved", refused="карточка в выпуске закрытого месяца")
    stale = old_proposal(region, "region", {"region": "Европа"}, [], "в Европе", status="stale")

    before = cards(colleague)
    for proposal_id in (applied_id, refused, stale):
        assert "больше не решаются" in _refused(admin, proposal_id)
    assert cards(colleague) == before

    [row] = applied(admin)
    assert (row["id"], row["changes"][0]["label"], row["changes"][0]["before"], row["changes"][0]["after"]) == (
        applied_id, "Стадия (зрелость)", "прототип", "пилот/ОПИ")
    undone = admin.post(f"/api/feedback-journal/actions/{applied_id}/undo")
    assert undone.status_code == 200, undone.text
    assert cards(colleague)[stage]["technology_maturity"] == "прототип"
    assert applied(admin)[0]["changes"][0]["undone"] is True


def test_old_applied_proposal_is_not_undone_on_a_card_of_a_closed_issue(issue, contour, monkeypatch):
    admin, analyst, colleague, a = issue["admin"], issue["analyst"], issue["colleague"], issue["a"]
    signal_id = business(a["hi"], technology_maturity="прототип")
    analyst.mark(a["hi"])
    applied = old_proposal(signal_id, "technology_maturity", {"technology_maturity": "пилот/ОПИ"}, [], "уже пилот")
    # Сентябрь закрыт: выпуск сентября только на просмотр, его карточку не меняет и отмена.
    monkeypatch.setattr(feed_window, "_now", lambda: msk(2026, 10, 12, 12, 0))

    answer = admin.post(f"/api/feedback-journal/actions/{applied}/undo")

    assert answer.status_code == 409
    assert "закрытый выпуск только на просмотр" in answer.json()["detail"]
    assert cards(colleague)[signal_id]["technology_maturity"] == "пилот/ОПИ"


def _rejected(key: str, theme: str) -> int:
    signal_id = repository.upsert_signal({"signal_key": key, "title": f"Отклонено {key}", "title_ru": f"Отклонено {key}",
                                          "theme": theme, "maturity": "reject", "score": 10})
    set_card(signal_id, otbor_decision="reject", reject_reason="oil_gas_no_link",
             verdict_reason="Нефтегаз без связи с нефтесервисом", signal_category="business")
    return signal_id


def test_first_monday_of_the_month_puts_20_rejected_publications_on_review(
        issue, contour, monkeypatch):
    admin, colleague = issue["admin"], issue["colleague"]
    themes = ["Бурение", "Геофизика", "Добыча", "Энергетика"]
    for name in themes:
        tag(name)
    for number in range(26):
        _rejected(f"rejected-{number}", themes[number % 4])
    first_monday = datetime(2026, 12, 7, 9, 30, tzinfo=MSK)
    settings(admin, slice_weekday="1", slice_time="09:00")

    monkeypatch.setattr(feedback_slice, "_now", lambda: first_monday)
    cli.main(["feedback-slice"])
    cli.main(["feedback-slice"])
    monkeypatch.setattr(feedback_slice, "_now", lambda: first_monday + timedelta(days=7))
    cli.main(["feedback-slice"])

    [task] = waiting(admin)["decisions"]
    assert (task["kind"], task["outcome"], task["month"], len(task["publications"])) == ("sample", None, "2026-12", 20)
    assert sorted({one["theme"] for one in task["publications"]}) == sorted(themes)
    assert {sum(one["theme"] == name for one in task["publications"]) for name in themes} == {5}
    # Ссылка публикации открывается, только если ведёт на сайт: адрес приходит из чужой ленты.
    with connection.get_connection() as conn:
        conn.execute("UPDATE feedback_actions SET details = jsonb_set(jsonb_set(details, '{publications,0,url}',"
                     " '\"javascript:alert(1)\"'), '{publications,1,url}', '\"https://example.test/a\"') WHERE id = %s",
                     (task["id"],))
        conn.commit()
    assert [one["url"] for one in waiting(admin)["decisions"][0]["publications"][:2]] == [None, "https://example.test/a"]
    # Выборка к сведению: в число решений не входит, участнику её нет, даже когда раздел ему открыт.
    settings(admin, tab_visible_to="all")
    assert waiting(colleague)["decisions"] == []
    assert waiting(admin)["counts"]["waiting"] == 0
    assert colleague.post(f"/api/feedback-journal/tasks/{task['id']}/close").status_code == 403
    closed = admin.post(f"/api/feedback-journal/tasks/{task['id']}/close")
    assert closed.status_code == 200, closed.text
    assert outcomes(admin) == {task["key"]: "seen"}


