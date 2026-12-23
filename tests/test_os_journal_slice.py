"""Журнал ОС (#189, спека #187; ОС v2), шов 2: прежние предложения по карточке и задача выборки недельного среза.

С ОС v2 срез правок карточки не предлагает (их сразу делает отметка администратора), а правила агентам сводит
недельное сведение (tests/test_os_v2_weekly.py). Прежние предложения по карточке остались в «Истории»: их видно с путём,
применённое можно отменить, решать их больше нельзя. В первый понедельник месяца: задача выборки отклонённого «Отбором».
"""

from __future__ import annotations

from datetime import datetime, timedelta

from oiltech_digest import cli, feed_window, feedback_slice
from oiltech_digest.db import feedback_store, repository
from oiltech_digest.feed_window import MSK
from tests.digest_user_path_support import issue  # noqa: F401: фикстура
from tests.digest_user_path_support import msk, set_card
from tests.os_journal_support import business, cards, entry, journal, mark, old_proposal, settings
from tests.otbor_support import contour  # noqa: F401: фикстура
from tests.signal_card_support import tag


def test_tab_closed_to_participants_takes_away_their_menu_item_but_not_the_admins(issue, contour, monkeypatch):
    """Решение владельца 16.11: вкладку «Обратная связь» видит только администратор: у участника уходит пункт меню
    (флаг сессии feedback_tab). Значок «ждёт решения» на карточке с ОС v2 только у администратора и только при ждущей
    правке участника (test_os_v2_participant_edits.py): прежнее предложение разбора ОС его не даёт."""
    admin, colleague = issue["admin"], issue["colleague"]
    signal_id = business(issue["a"]["hi"], technology_maturity="прототип")
    ids = [mark(colleague, signal_id, comment="Это уже пилот у оператора, не прототип")["event_id"]]
    waiting = old_proposal(signal_id, "technology_maturity", {"technology_maturity": "пилот/ОПИ"}, ids,
                           "уже пилот у оператора", status="pending")
    assert [row["status"] for row in journal(admin, kind="signal_proposal")] == ["pending"]
    assert "больше не решаются" in _refused(admin, waiting)

    def seen(person) -> tuple:
        response = person.get("/api/auth/me")
        assert response.status_code == 200, response.text
        return response.json()["user"]["feedback_tab"], cards(person)[signal_id]["feedback_pending"]

    assert seen(colleague) == (True, None)
    settings(admin, tab_visible_to="admin")
    assert (seen(colleague), seen(admin)) == ((False, None), (True, None))


def _labels(found: dict) -> list[tuple[str, str | None]]:
    return [(step["label"], step["author"]) for step in found["path"]]


def _refused(person, proposal_id: int) -> str:
    """Решить прежнее предложение нельзя ни в одну сторону: ответ 409 с причиной."""
    answers = [person.post(f"/api/feedback-journal/proposals/{proposal_id}/decision", json={"decision": decision})
               for decision in ("approve", "dismiss")]
    assert [one.status_code for one in answers] == [409, 409]
    return answers[0].json()["detail"]


def test_old_proposals_stay_in_the_history_can_be_undone_and_are_never_decided_again(issue, contour):
    admin, colleague, a = issue["admin"], issue["colleague"], issue["a"]
    stage, kind, region = (business(a[key], technology_maturity="прототип", region="Россия")
                           for key in ("hi", "mid", "low"))
    marks = {one: mark(colleague, one, comment="это уже пилот на месторождении, контракт в Европе")["event_id"]
             for one in (stage, kind, region)}
    now = feedback_store.db_now()
    slice_id = feedback_store.create_slice(trigger="manual", status="done", window_from=now - timedelta(days=7),
                                           window_to=now)
    applied = old_proposal(stage, "technology_maturity", {"technology_maturity": "пилот/ОПИ"}, [marks[stage]],
                           "уже пилот на месторождении", slice_id=slice_id)
    refused = old_proposal(kind, "event_type", {"event_type": "контракт"}, [marks[kind]], "контракт",
                           status="approved", refused="карточка в выпуске закрытого месяца")
    stale = old_proposal(region, "region", {"region": "Европа"}, [marks[region]], "в Европе", status="stale")
    cli.main(["feedback-slice"])

    assert {row["id"]: row["status"] for row in journal(colleague, kind="signal_proposal")} == {
        applied: "applied", refused: "approved", stale: "stale"}
    shown = entry(admin, f"action:{applied}")
    assert (shown["author"], shown["result"], shown["can_undo"]) == (
        "Разбор ОС", "Стадия (зрелость): прототип → пилот/ОПИ", True)
    assert _labels(shown) == [(f"Предложено разбором ОС (срез №{slice_id})", None),
                              ("Согласовано", "admin@example.test"), ("Применено системой", "admin@example.test")]
    assert _labels(entry(admin, f"action:{refused}"))[-1][0] == (
        "Не применено: Тип события: карточка в выпуске закрытого месяца")
    old = entry(admin, f"action:{stale}")
    assert (old["status_label"], old["result"]) == ("устарело", "Устарело: без решения дольше 30 дней")
    # Что стало с отметкой участника: статус её предложения.
    assert [entry(colleague, f"mark:{marks[one]}")["status"] for one in (stage, kind, region)] == [
        "applied", "approved", "stale"]

    before = cards(colleague)
    for proposal_id in (applied, refused, stale):
        assert not entry(admin, f"action:{proposal_id}").get("can_decide")
        assert "больше не решаются" in _refused(admin, proposal_id)
    assert cards(colleague) == before

    undone = admin.post(f"/api/feedback-journal/actions/{applied}/undo")
    assert undone.status_code == 200, undone.text
    assert cards(colleague)[stage]["technology_maturity"] == "прототип"
    after = entry(admin, f"action:{applied}")
    assert (after["status"], after["can_undo"]) == ("undone", False)
    assert [label for label, _ in _labels(after)][1:] == ["Согласовано", "Применено системой", "Отменено"]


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


def test_first_monday_of_the_month_puts_a_task_with_20_rejected_publications_in_the_journal(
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

    [task] = journal(colleague, kind="sample_task")
    assert (task["status"], task["month"], len(task["publications"])) == ("pending", "2026-12", 20)
    assert sorted({one["theme"] for one in task["publications"]}) == sorted(themes)
    assert {sum(one["theme"] == name for one in task["publications"]) for name in themes} == {5}
    assert task["agents"] == ["otbor"]
    closed = admin.post(f"/api/feedback-journal/tasks/{task['id']}/close")
    assert closed.status_code == 200, closed.text
    assert entry(admin, task["key"])["status"] == "done"


