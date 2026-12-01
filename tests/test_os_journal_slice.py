"""Журнал ОС (#189, спека #187; ОС v2), шов 2: прежние предложения по карточке и задача выборки недельного среза.

С ОС v2 срез правок карточки не предлагает (их сразу делает отметка администратора), а правила агентам сводит
недельное сведение (tests/test_os_v2_weekly.py). Прежние ждущие предложения по карточке (заведены срезом до выката)
решаются как раньше: согласованное применяется к карточке сразу, изменённое в новой формулировке, отклонённое остаётся в
журнале, без решения 30 дней: «устарело». В первый понедельник месяца: задача выборки отклонённого «Отбором».
"""

from __future__ import annotations

from datetime import datetime, timedelta

from oiltech_digest import cli, feed_window, feedback_review, feedback_slice
from oiltech_digest.db import connection, feedback_store, repository
from oiltech_digest.feed_window import MSK
from tests.digest_user_path_support import issue  # noqa: F401: фикстура
from tests.digest_user_path_support import msk, set_card
from tests.os_journal_support import business, cards, entry, journal, mark, settings
from tests.otbor_support import contour  # noqa: F401: фикстура
from tests.signal_card_support import tag


def _old_proposal(signal_id: int, field: str, value, event_ids: list[int], quote: str, *, slice_id=None) -> int:
    """Предложение по карточке, которое срез завёл до ОС v2 и которое ещё ждёт решения: оно решается как раньше."""
    card = feedback_store.review_cards([signal_id])[signal_id]
    change = feedback_review._change(field, value, card, quote=quote, event_ids=event_ids)
    feedback_review._write_proposal(signal_id, [change], slice_id=slice_id, model="gpt-6-sol")
    with connection.get_connection() as conn:
        return int(conn.execute("SELECT max(id) FROM feedback_actions WHERE signal_id = %s AND kind = 'signal_proposal'",
                                (signal_id,)).fetchone()[0])


def test_tab_closed_to_participants_takes_away_their_menu_item_but_not_the_admins(issue, contour, monkeypatch):
    """Решение владельца 16.11: вкладку «Обратная связь» видит только администратор: у участника уходит пункт меню
    (флаг сессии feedback_tab). Значок «ждёт решения» на карточке с ОС v2 только у администратора и только при ждущей
    правке участника (test_os_v2_participant_edits.py): прежнее предложение разбора ОС его не даёт."""
    admin, colleague = issue["admin"], issue["colleague"]
    signal_id = business(issue["a"]["hi"], technology_maturity="прототип")
    ids = [mark(colleague, signal_id, comment="Это уже пилот у оператора, не прототип")["event_id"]]
    _old_proposal(signal_id, "technology_maturity", {"technology_maturity": "пилот/ОПИ"}, ids, "уже пилот у оператора")
    assert [row["status"] for row in journal(admin, kind="signal_proposal")] == ["pending"]

    def seen(person) -> tuple:
        response = person.get("/api/auth/me")
        assert response.status_code == 200, response.text
        return response.json()["user"]["feedback_tab"], cards(person)[signal_id]["feedback_pending"]

    assert seen(colleague) == (True, None)
    settings(admin, tab_visible_to="admin")
    assert (seen(colleague), seen(admin)) == ((False, None), (True, None))


def _decide(person, proposal_id: int, decision: str, **body) -> dict:
    response = person.post(f"/api/feedback-journal/proposals/{proposal_id}/decision", json={"decision": decision, **body})
    assert response.status_code == 200, response.text
    return response.json()


def _labels(found: dict) -> list[tuple[str, str | None]]:
    return [(step["label"], step["author"]) for step in found["path"]]


def test_approved_improvement_is_applied_at_once_modified_in_new_wording_dismissed_stays_and_stale_after_30_days(
        issue, contour, monkeypatch):
    admin, colleague, a = issue["admin"], issue["colleague"], issue["a"]
    stage, text, theme, kind = (business(a[key], technology_maturity="прототип") for key in ("hi", "mid", "low", "nodate"))
    marks = {signal_id: mark(colleague, signal_id, comment="пилот на месторождении, суть короче, тема бурение, "
                                                            "это контракт")["event_id"]
             for signal_id in (stage, text, theme, kind)}
    quote = "пилот на месторождении"
    # Предложения прежнего среза (до ОС v2), ещё без решения: номер этого среза, а не последнего (в понедельник после
    # времени среза шаг планировщика ниже соберёт ещё один).
    now = feedback_store.db_now()
    slice_id = feedback_store.create_slice(trigger="manual", status="done", window_from=now - timedelta(days=7),
                                           window_to=now)
    for signal_id, field, value, said in (
            (stage, "technology_maturity", {"technology_maturity": "пилот/ОПИ"}, quote),
            (text, "summary", "Суть по отметкам.", quote),
            (theme, "event_type", {"event_type": "пилот"}, quote),
            (kind, "event_type", {"event_type": "контракт"}, "это контракт")):
        _old_proposal(signal_id, field, value, [marks[signal_id]], said, slice_id=slice_id)
    proposals = {row["signal_id"]: row for row in journal(admin, kind="signal_proposal")}

    assert _decide(admin, proposals[stage]["id"], "approve")["status"] == "applied"
    assert _decide(admin, proposals[text]["id"], "modify",
                   changes=[{"field": "summary", "value": "Суть в словах администратора."}])["status"] == "applied"
    assert _decide(admin, proposals[theme]["id"], "dismiss")["status"] == "dismissed"
    with connection.get_connection() as conn:
        conn.execute("UPDATE feedback_actions SET created_at = now() - interval '31 days' WHERE id = %s",
                     (proposals[kind]["id"],))
        conn.commit()
    cli.main(["feedback-slice"])

    shown = cards(colleague)
    assert (shown[stage]["technology_maturity"], shown[text]["summary"], shown[theme]["event_type"]) == (
        "пилот/ОПИ", "Суть в словах администратора.", None)
    assert [shown[one]["feedback_pending"] for one in (stage, text, theme, kind)] == [None] * 4
    statuses = {row["signal_id"]: row["status"] for row in journal(colleague, kind="signal_proposal")}
    assert statuses == {stage: "applied", text: "applied", theme: "dismissed", kind: "stale"}
    approved = entry(admin, f"action:{proposals[stage]['id']}")
    assert _labels(approved) == [(f"Предложено разбором ОС (срез №{slice_id})", None),
                                 ("Согласовано", f"user{admin.id}@example.test"),
                                 ("Применено системой", f"user{admin.id}@example.test")]
    modified = entry(admin, f"action:{proposals[text]['id']}")
    assert [label for label, _ in _labels(modified)][1] == "Изменено"
    assert ([one["shown"] for one in modified["changes"]], [one["shown"] for one in modified["proposed_changes"]]) == (
        ["Суть в словах администратора."], ["Суть по отметкам."])
    # Что стало с отметкой участника: статус её предложения.
    assert {signal_id: entry(colleague, f"mark:{marks[signal_id]}")["status"]
            for signal_id in (stage, text, theme, kind)} == {
        stage: "applied", text: "applied", theme: "dismissed", kind: "stale"}
    stale = entry(admin, f"action:{proposals[kind]['id']}")
    assert (stale["status_label"], stale["result"]) == ("устарело", "Устарело: без решения дольше 30 дней")
    assert admin.post(f"/api/feedback-journal/proposals/{proposals[theme]['id']}/decision",
                      json={"decision": "approve"}).status_code == 409

    undone = admin.post(f"/api/feedback-journal/actions/{proposals[stage]['id']}/undo")
    assert undone.status_code == 200, undone.text
    assert cards(colleague)[stage]["technology_maturity"] == "прототип"
    after_undo = entry(admin, f"action:{proposals[stage]['id']}")
    assert after_undo["status"] == "undone"
    assert [label for label, _ in _labels(after_undo)][1:] == ["Согласовано", "Применено системой", "Отменено"]


def test_improvement_does_not_change_a_card_of_a_closed_issue_and_can_be_decided_again(issue, contour, monkeypatch):
    admin, analyst, colleague, a = issue["admin"], issue["analyst"], issue["colleague"], issue["a"]
    signal_id = business(a["hi"], technology_maturity="прототип")
    analyst.mark(a["hi"])
    event_id = mark(colleague, signal_id, comment="Это уже пилот на месторождении")["event_id"]
    _old_proposal(signal_id, "technology_maturity", {"technology_maturity": "пилот/ОПИ"}, [event_id],
                  "уже пилот на месторождении")
    [proposal] = journal(admin, kind="signal_proposal")
    # Сентябрь закрыт: выпуск сентября только на просмотр, его рубрику, подпись и раздел карточка не меняет.
    monkeypatch.setattr(feed_window, "_now", lambda: msk(2026, 10, 12, 12, 0))

    assert _decide(admin, proposal["id"], "approve")["status"] == "approved"

    assert cards(colleague)[signal_id]["technology_maturity"] == "прототип"
    refused = entry(admin, proposal["key"])
    assert [label for label, _ in _labels(refused)][-1] == (
        "Не применено: Стадия (зрелость): карточка в выпуске закрытого месяца: закрытый выпуск только на просмотр")
    assert refused["can_decide"] is True
    assert _decide(admin, proposal["id"], "dismiss")["status"] == "dismissed"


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


