"""ОС v2, правки участников, шов 1: HTTP API платформы на тестовой базе.

Отметка участника карточку не меняет: всё, что она поменяла бы, будь она отметкой администратора (уборка, категория,
склейка, пересчёт баллов, заголовок, суть, атрибуты из поля «Атрибуты сигнала»), становится правкой участника и ждёт
решения администратора в «Ждут решения». «Принять» применяет правку тем же путём, что отметку
администратора, и изменение появляется в «Уже применено» с отменой; «Отклонить» ничего не меняет; без решения
дольше срока правка «устарело». Участник видит статус под своей отметкой, значок «ждёт решения» видит только
администратор.

Часы окна ленты заморожены на 29.09 12:00 МСК (фикстура issue): сентябрь открыт, август в архиве.
"""

from __future__ import annotations

import json

from oiltech_digest import cli, feed_window
from oiltech_digest.db import connection
from tests.digest_user_path_support import issue  # noqa: F401: фикстура
from tests.digest_user_path_support import msk
from tests.expert_rules_support import approve, checked, proposal, take_back
from tests.os_journal_support import applied_to, business, card, cards, settings, waiting
from tests.os_v2_support import mark, marks_contour  # noqa: F401: фикстура
from tests.otbor_support import contour  # noqa: F401: фикстура


def _proposed(person, *, only_waiting: bool = False) -> list[dict]:
    """Правки участников раздела «Ждут решения»: ждущие и решённые с последнего списка правил."""
    return [one for one in waiting(person)["decisions"] if one["kind"] == "edit" and not (only_waiting and one["outcome"])]


def test_participant_mark_becomes_an_edit_waiting_for_the_admin_and_the_card_stays_as_it_was(issue, marks_contour):
    admin, colleague, a = issue["admin"], issue["colleague"], issue["a"]
    signal_id = business(a["hi"], region="Россия")

    saved = mark(colleague, signal_id, verdict="reject", reason="Без новой ценности", attributes={"region": "Европа"})

    assert (saved["applied"], saved["block"]["edit_status"]) == (False, "pending")
    shown = cards(admin)[signal_id]
    assert (shown["region"], shown["feedback_blocks"][-1]["edit_status"]) == ("Россия", "pending")
    [row] = _proposed(admin)
    assert (row["outcome"], row["author"]) == (None, "colleague@example.test")
    # Что предлагает, рядом с тем, что на карточке сейчас.
    assert row["result"] == "Убрать (шум); Регион: Россия → Европа"
    assert (row["signal_id"], row["event_id"], row["can_decide"]) == (signal_id, saved["event_id"], True)
    assert waiting(admin)["counts"]["waiting"] == 1


def _decide(person, edit_id: int, decision: str):
    return person.post(f"/api/feedback-journal/proposals/{edit_id}/decision", json={"decision": decision})


def test_accepting_an_edit_applies_it_the_admin_way_and_the_change_shows_in_applied_automatically_with_undo(
        issue, marks_contour):
    admin, colleague, a = issue["admin"], issue["colleague"], issue["a"]
    signal_id = business(a["hi"], region="Россия")
    mark(colleague, signal_id, verdict="wrong_block", reason="Это технология, а не сделка",
         attributes={"region": "Европа"})
    [edit] = _proposed(admin)
    assert edit["result"] == "Категория: бизнес → технология; Регион: Россия → Европа"

    response = _decide(admin, edit["id"], "approve")

    assert response.status_code == 200, response.text
    shown = cards(admin, "technology")[signal_id]
    assert (shown["region"], shown["feedback_blocks"][-1]["edit_status"]) == ("Европа", "approved")
    [row] = _proposed(admin)
    assert (row["outcome"]["id"], row["can_decide"]) == ("accept", False)
    assert row["result"] == "Принято: Категория: технология; Регион: Россия → Европа"
    assert waiting(admin)["counts"]["waiting"] == 0
    row = applied_to(admin, signal_id)
    assert row["participant"] is True and [one["label"] for one in row["changes"]] == ["Лента", "Регион"]

    undone = admin.post(f"/api/feedback-journal/actions/{row['id']}/undo", json={"change": 1})

    assert undone.status_code == 200, undone.text
    assert cards(admin, "technology")[signal_id]["region"] == "Россия"


def test_an_accepted_edit_taken_back_waits_as_if_it_had_never_been_accepted(issue, marks_contour):
    """Её же принятие и отмена не делают поле «уже меняли», а снова применить её можно только решением."""
    admin, colleague = issue["admin"], issue["colleague"]
    signal_id = business(issue["a"]["hi"], region="Россия")
    mark(colleague, signal_id, attributes={"region": "Европа"})
    [edit] = _proposed(admin)
    assert _decide(admin, edit["id"], "approve").status_code == 200
    assert take_back(admin, edit["id"]).status_code == 200

    [again] = _proposed(admin)
    row = applied_to(admin, signal_id)
    refused = admin.post(f"/api/feedback-journal/actions/{row['id']}/redo", json={"change": 0})

    assert again["outcome"] is None and [one["admin_changed"] for one in again["changes"]] == [False]
    assert (row["changes"][0]["undone"], row["changes"][0]["can_redo"]) == (True, False)
    assert (refused.status_code, "примите её в «Ждут решения»" in refused.json()["detail"]) == (409, True)
    assert cards(admin)[signal_id]["region"] == "Россия"
    assert _decide(admin, edit["id"], "dismiss").status_code == 200
    refused = admin.post(f"/api/feedback-journal/actions/{row['id']}/redo", json={"change": 0})
    assert (refused.status_code, "отклонили" in refused.json()["detail"]) == (409, True)


def test_a_failed_accept_keeps_the_earlier_decisions_of_the_edit(issue, marks_contour, monkeypatch):
    """Решение, взятое назад, остаётся в пути правки: сбой второго «Принять» стирает только свою строку."""
    from oiltech_digest import feedback_marks

    admin, colleague = issue["admin"], issue["colleague"]
    signal_id = business(issue["a"]["hi"], region="Россия")
    mark(colleague, signal_id, attributes={"region": "Европа"})
    [edit] = _proposed(admin)
    assert _decide(admin, edit["id"], "approve").status_code == 200 and take_back(admin, edit["id"]).status_code == 200

    def broken(*_args, **_kwargs):
        raise RuntimeError("база недоступна")

    with monkeypatch.context() as cut:
        cut.setattr(feedback_marks, "apply", broken)
        assert _decide(admin, edit["id"], "approve").status_code == 409

    with connection.get_connection() as conn:
        steps = conn.execute("SELECT kind, status FROM feedback_actions WHERE parent_id = %s AND kind <> 'immediate'"
                             " ORDER BY id", (edit["id"],)).fetchall()
    assert steps == [("decision", "approved"), ("undo", "done")]
    [again] = _proposed(admin)
    assert again["outcome"] is None


def test_dismissed_edit_changes_nothing_stays_in_the_journal_and_cannot_be_decided_again(issue, marks_contour):
    admin, colleague, a = issue["admin"], issue["colleague"], issue["a"]
    signal_id = business(a["hi"], region="Россия")
    mark(colleague, signal_id, verdict="wrong_domain", reason="Не про нефтесервис", attributes={"region": "Европа"})
    [edit] = _proposed(admin)

    response = _decide(admin, edit["id"], "dismiss")

    assert (response.status_code, response.json()["status"]) == (200, "dismissed")
    shown = cards(admin)[signal_id]
    assert (shown["region"], shown["feedback_blocks"][-1]["edit_status"]) == ("Россия", "dismissed")
    [row] = _proposed(admin)
    assert (row["outcome"]["id"], row["result"]) == (
        "reject", "Отклонено, карточка без изменений: Убрать (не релевантно); Регион: Европа")
    assert _decide(admin, edit["id"], "approve").status_code == 409


def test_edit_without_a_decision_for_30_days_goes_stale_and_changes_nothing(issue, marks_contour):
    admin, colleague, a = issue["admin"], issue["colleague"], issue["a"]
    signal_id = business(a["hi"], region="Россия")
    mark(colleague, signal_id, attributes={"region": "Европа"})
    [edit] = _proposed(admin)
    with connection.get_connection() as conn:
        conn.execute("UPDATE feedback_actions SET created_at = now() - interval '31 days' WHERE id = %s", (edit["id"],))
        conn.commit()

    cli.main(["feedback-slice"])

    # Из «Ждут решения» ушла, участник видит под отметкой, что она устарела.
    assert _proposed(admin) == []
    shown = cards(colleague)[signal_id]
    assert (shown["region"], shown["feedback_blocks"][-1]["edit_status"]) == ("Россия", "stale")
    assert _decide(admin, edit["id"], "approve").status_code == 409


def test_only_the_admin_decides_an_edit_and_the_journal_stays_closed_to_participants(issue, marks_contour):
    admin, colleague, a = issue["admin"], issue["colleague"], issue["a"]
    signal_id = business(a["hi"], region="Россия")
    mark(colleague, signal_id, attributes={"region": "Европа"})
    [edit] = _proposed(admin)

    assert _decide(colleague, edit["id"], "approve").status_code == 403
    settings(admin, tab_visible_to="admin")
    assert colleague.get("/api/feedback-journal/waiting").status_code == 403
    assert [row["outcome"] for row in _proposed(admin)] == [None]
    assert cards(admin)[signal_id]["region"] == "Россия"


def test_field_the_admin_changed_after_the_participant_mark_is_flagged_and_shows_the_admin_value(
        issue, marks_contour):
    admin, colleague, a = issue["admin"], issue["colleague"], issue["a"]
    signal_id = business(a["hi"], region="Россия")
    mark(colleague, signal_id, attributes={"region": "Европа", "event_date": "2025-03"},
         corrected_title="Сервисная компания взяла контракт на ремонт скважин")
    mark(admin, signal_id, attributes={"region": "Ближний Восток"})

    [edit] = _proposed(admin)

    flags = {one["field"]: one["admin_changed"] for one in edit["changes"]}
    assert flags == {"title": False, "region": True, "event_date": False}
    region = next(one for one in edit["changes"] if one["field"] == "region")
    assert (region["previous"], region["shown"], region["text"]) == (
        "Ближний Восток", "Европа", "Регион: Ближний Восток → Европа")


def test_waiting_badge_on_the_card_is_for_the_admin_only_and_only_while_a_participant_edit_waits(
        issue, marks_contour):
    admin, colleague, a = issue["admin"], issue["colleague"], issue["a"]
    signal_id, other = business(a["hi"], region="Россия"), business(a["mid"], region="Россия")
    mark(colleague, signal_id, attributes={"region": "Европа"})
    # Отметка участника без правки (одна оценка) значка не даёт.
    mark(colleague, other, verdict="strong_signal", reason="Сильный сигнал")
    [edit] = _proposed(admin)

    def badge(person, card: int):
        return cards(person)[card]["feedback_pending"]

    assert (badge(admin, signal_id), badge(admin, other), badge(colleague, signal_id)) == (edit["id"], None, None)
    settings(admin, card_badge=False)
    assert badge(admin, signal_id) is None
    settings(admin, card_badge=True)
    assert _decide(admin, edit["id"], "dismiss").status_code == 200
    assert badge(admin, signal_id) is None


def test_accepted_noise_removes_the_card_and_an_accepted_duplicate_glues_it_into_the_earlier_one(issue, marks_contour):
    admin, colleague, analyst, a = issue["admin"], issue["colleague"], issue["analyst"], issue["a"]
    noisy, early, late = business(a["hi"]), business(a["mid"]), business(a["low"])
    mark(colleague, noisy, verdict="reject", reason="Рядовой контракт")
    mark(colleague, late, verdict="merge_duplicate", duplicate_of_signal_id=early, reason="То же событие")
    edits = {row["signal_id"]: row for row in _proposed(admin)}
    assert (edits[noisy]["result"], edits[late]["result"]) == ("Убрать (шум)", f"Склеить с №{early}")

    for row in edits.values():
        assert _decide(admin, row["id"], "approve").status_code == 200

    shown = cards(analyst)
    assert (noisy in shown, early in shown, late in shown, shown[early]["merged_count"]) == (False, True, False, 1)
    removed = {row["id"]: row for row in admin.get("/api/signals", params={"limit": 200, "section": "all"}).json()}
    assert removed[noisy]["section_reason"].endswith(": шум: Рядовой контракт")


def test_no_edit_for_a_card_of_a_closed_issue_and_an_edit_accepted_after_the_month_closed_is_refused(
        issue, marks_contour, monkeypatch):
    admin, colleague, analyst, a = issue["admin"], issue["colleague"], issue["analyst"], issue["a"]
    early, late = business(a["hi"], region="Россия"), business(a["mid"], region="Россия")
    analyst.mark(a["hi"])
    analyst.mark(a["mid"])
    mark(colleague, early, attributes={"region": "Европа"})
    # Сентябрь закрыт: выпуск сентября только на просмотр.
    monkeypatch.setattr(feed_window, "_now", lambda: msk(2026, 10, 12, 12, 0))

    assert "participant_edit" not in mark(colleague, late, attributes={"region": "Европа"})
    [edit] = _proposed(admin)
    assert _decide(admin, edit["id"], "approve").status_code == 200

    [row] = _proposed(admin)
    assert row["result"] == ("Принято, не применено: Регион: карточка в выпуске закрытого месяца: закрытый выпуск "
                             "только на просмотр")
    assert cards(analyst)[early]["region"] == "Россия"


def test_accepted_participant_edits_enter_the_os_reference_of_their_agent_and_others_do_not(issue, marks_contour):
    """Эталон ОС автопроверки: принятая правка участника по правилам своего агента, как согласованное улучшение;
    отклонённая и ждущая в эталон не входят."""
    from oiltech_digest.db import rule_check_rows

    admin, colleague, a = issue["admin"], issue["colleague"], issue["a"]
    removed, regional, early, late = business(a["hi"]), business(a["mid"], region="Россия"), business(
        a["low"]), business(a["unscored"])
    scored = business(a["nodate"], score=81, score_band="strong", score_profile="business",
                      scores_recipe={"agent": "signal_scores"})
    dismissed, undecided = business(a["aug"]), card(issue["s"]["sep"], category="technology", region="Россия")
    mark(colleague, removed, verdict="wrong_domain", reason="Не про нефтесервис")
    mark(colleague, regional, attributes={"region": "Европа"},
         corrected_title="Сервисная компания взяла контракт на ремонт скважин")
    mark(colleague, late, verdict="merge_duplicate", duplicate_of_signal_id=early)
    mark(colleague, scored, verdict="overrated", reason="Масштаб скромный")
    mark(colleague, dismissed, verdict="wrong_domain", reason="Не про нефтесервис")
    mark(colleague, undecided, attributes={"region": "Европа"})
    edits = {row["signal_id"]: row["id"] for row in _proposed(admin)}
    for signal_id in (removed, regional, late, scored):
        assert _decide(admin, edits[signal_id], "approve").status_code == 200
    assert _decide(admin, edits[dismissed], "dismiss").status_code == 200

    otbor = {row["signal_id"]: row["expected"] for row in rule_check_rows.otbor_rows(["decision"], None, 100,
                                                                                    reasons={})}
    assert otbor == {removed: "reject"}
    assert {row["signal_id"]: row["expected"] for row in rule_check_rows.scores_rows(None, 100)} == {scored: "useful"}
    fields = {row["signal_id"]: row["expected"] for row in rule_check_rows.card_rows(["region"], None, 100)}
    assert fields == {regional: {"region": "Европа"}}
    assert [row["pair"] for row in rule_check_rows.dedup_rows(100)] == [sorted([early, late])]
    summary = {row["signal_id"]: row["expected"] for row in rule_check_rows.summary_rows(["title"], None, 100)}
    assert summary == {regional: "Сервисная компания взяла контракт на ремонт скважин"}


def _past_mark(person, signal_id: int, **fields) -> int:
    """Отметка участника до правок участников: записана, правки по ней нет."""
    from oiltech_digest.db import repository

    return repository.record_signal_feedback_event(None, "comment_added", signal_id=signal_id, user_id=person.id,
                                                   applied=False, comment="", **fields)


def test_one_off_backfill_turns_past_participant_marks_into_edits_only_by_the_listed_names(
        issue, marks_contour, tmp_path):
    from oiltech_digest.db import feedback_store

    admin, colleague, a = issue["admin"], issue["colleague"], issue["a"]
    first, second, slice_card = business(a["hi"], region="Россия"), business(a["mid"]), business(a["low"])
    past = [_past_mark(colleague, first, attributes={"region": "Европа"}),
            _past_mark(colleague, second, verdict="reject", reason="Рядовой контракт")]
    # Отметку, которую уже предложил недельный срез, команда не берёт; одну оценку без правки тоже.
    proposed = _past_mark(colleague, slice_card, corrected_thesis="Суть в словах участника.")
    feedback_store.create_action("signal_proposal", "pending", signal_id=slice_card, event_ids=[proposed])
    _past_mark(colleague, slice_card, verdict="strong_signal", reason="Сильный сигнал")
    listing = tmp_path / "participant_edits.json"

    cli.main(["participant-edits-backfill", "--since", "2026-11-23", "--json", str(listing)])

    assert [one["event_id"] for one in json.loads(listing.read_text(encoding="utf-8"))] == past
    assert _proposed(admin) == []
    # Отметка после сухого прогона в список не вошла: --apply её не берёт.
    _past_mark(colleague, second, attributes={"region": "Европа"})
    cli.main(["participant-edits-backfill", "--since", "2026-11-23", "--json", str(listing), "--apply"])

    assert sorted(row["event_id"] for row in _proposed(admin)) == past
    assert cards(admin)[first]["region"] == "Россия"


def test_wrong_block_edit_keeps_its_target_category_and_a_second_accept_does_not_flip_the_card_back(
        issue, marks_contour):
    admin, colleague, analyst, a = issue["admin"], issue["colleague"], issue["analyst"], issue["a"]
    signal_id = business(a["hi"])
    mark(colleague, signal_id, verdict="wrong_block", reason="Это технология")
    mark(analyst, signal_id, verdict="wrong_block", reason="Технология, а не сделка")
    first, second = sorted(_proposed(admin), key=lambda row: row["id"])
    assert first["result"] == second["result"] == "Категория: бизнес → технология"

    assert _decide(admin, first["id"], "approve").status_code == 200
    [left] = _proposed(admin, only_waiting=True)
    assert left["result"] == "Категория: технология (на карточке уже так)"
    assert _decide(admin, second["id"], "approve").status_code == 200

    assert signal_id in cards(admin, "technology")
    results = {one["id"]: one["result"] for one in _proposed(admin)}
    assert results[second["id"]] == "Принято: на карточке уже так, менять нечего"


def test_an_old_edit_waits_until_it_is_decided(issue, marks_contour):
    admin, colleague, a = issue["admin"], issue["colleague"], issue["a"]
    mark(colleague, business(a["hi"], region="Россия"), attributes={"region": "Европа"})
    with connection.get_connection() as conn:
        conn.execute("UPDATE feedback_actions SET created_at = now() - interval '10 days'")
        conn.commit()

    [edit] = _proposed(admin, only_waiting=True)

    assert _decide(admin, edit["id"], "dismiss").status_code == 200
    assert _proposed(admin, only_waiting=True) == []


def test_edit_rows_show_the_current_scores_merge_and_removal_next_to_what_they_propose(issue, marks_contour):
    admin, colleague, a = issue["admin"], issue["colleague"], issue["a"]
    scored = business(a["hi"], score=81, score_band="strong", score_profile="business",
                      scores_recipe={"agent": "signal_scores"})
    early, late = business(a["mid"]), business(a["low"])
    mark(colleague, scored, verdict="overrated", reason="Масштаб скромный")
    mark(colleague, late, verdict="merge_duplicate", duplicate_of_signal_id=early)
    mark(admin, late, verdict="merge_duplicate", duplicate_of_signal_id=early)

    rows = {row["signal_id"]: row for row in _proposed(admin)}

    assert rows[scored]["result"] == "Пересчитать баллы: оценка завышена (сейчас 81, сильный)"
    assert rows[late]["result"] == f"Склеить с №{early} (карточка уже склеена с №{early})"
    # Карточку склеили: её ждущую правку видно значком на главной карточке.
    assert cards(admin)[early]["feedback_pending"] == rows[late]["id"]


def test_participant_mark_on_a_card_of_a_closed_issue_tells_why_no_edit(issue, marks_contour, monkeypatch):
    colleague, analyst, a = issue["colleague"], issue["analyst"], issue["a"]
    signal_id = business(a["hi"], region="Россия")
    analyst.mark(a["hi"])
    monkeypatch.setattr(feed_window, "_now", lambda: msk(2026, 10, 12, 12, 0))

    saved = mark(colleague, signal_id, attributes={"region": "Европа"})

    assert "participant_edit" not in saved
    assert saved["edit_refused"] == "карточка в выпуске закрытого месяца: закрытый выпуск только на просмотр"


def test_admin_value_set_after_an_accepted_participant_edit_is_the_card_reference(issue, marks_contour):
    from oiltech_digest.db import rule_check_rows

    admin, colleague, a = issue["admin"], issue["colleague"], issue["a"]
    signal_id = business(a["hi"], region="Россия")
    mark(colleague, signal_id, attributes={"region": "Европа"})
    [edit] = _proposed(admin)
    assert _decide(admin, edit["id"], "approve").status_code == 200
    mark(admin, signal_id, attributes={"region": "Ближний Восток"})

    rows = {row["signal_id"]: row["expected"] for row in rule_check_rows.card_rows(["region"], None, 100)}

    assert rows == {signal_id: {"region": "Ближний Восток"}}


def test_participant_sees_under_the_mark_whether_an_acting_rule_took_it_into_account(issue, marks_contour):
    admin, colleague, a = issue["admin"], issue["colleague"], issue["a"]
    signal_id = business(a["hi"])
    saved = mark(colleague, signal_id, verdict="reject", reason="Рядовой этап работ без нового результата")

    def under_mark() -> list[str]:
        [block] = [one for one in cards(colleague)[signal_id]["feedback_blocks"] if one["id"] == saved["event_id"]]
        return block["in_rules"]

    assert under_mark() == []
    action_id = proposal("otbor", "decision", "Рядовой этап работ без нового результата: не брать.",
                         event_ids=(saved["event_id"],), quote="Рядовой этап работ")
    # Предложение ещё не согласовано: отметка ни в одном действующем правиле.
    assert under_mark() == []
    checked(action_id, "otbor")
    approve(admin, action_id)
    assert under_mark() == ["«Отбор»"]
    # Решение взяли назад: правило больше не действует, отметка в действующем правиле не учтена.
    assert take_back(admin, action_id).status_code == 200
    assert under_mark() == []


def test_a_mark_stays_taken_into_account_while_its_rule_lives_on_in_a_refined_rule_and_leaves_with_removal(
        issue, marks_contour):
    admin, colleague, a = issue["admin"], issue["colleague"], issue["a"]
    first_card, second_card = business(a["hi"]), business(a["mid"])
    first = mark(colleague, first_card, verdict="reject", reason="Рядовой этап работ без нового результата")
    second = mark(colleague, second_card, verdict="reject", reason="Рядовой этап работ без цифр")

    def under_marks() -> tuple[list[str], list[str]]:
        shown = cards(colleague)
        return tuple(next(block["in_rules"] for block in shown[signal_id]["feedback_blocks"]
                          if block["id"] == saved["event_id"])
                     for signal_id, saved in ((first_card, first), (second_card, second)))

    rule = proposal("otbor", "decision", "Рядовой этап работ без нового результата: не брать.",
                    event_ids=(first["event_id"],), quote="Рядовой этап работ")
    checked(rule, "otbor")
    rule_id = approve(admin, rule)["rule_id"]
    assert under_marks() == (["«Отбор»"], [])
    # Правило уточнили по новой отметке: смысл прежнего правила живёт в новом, обе отметки учтены.
    refined = proposal("otbor", "decision", "Рядовой этап работ без нового результата и без цифр: не брать.",
                       kind="refine", replaces=(rule_id,), event_ids=(second["event_id"],), quote="Рядовой этап работ")
    checked(refined, "otbor")
    refined_id = approve(admin, refined)["rule_id"]
    assert under_marks() == (["«Отбор»"], ["«Отбор»"])
    # Правило сняли: ни одна отметка больше не учтена; снятие взяли назад, и учтены обе.
    removal = proposal("otbor", "decision", "Рядовой этап работ без нового результата и без цифр: не брать.",
                       kind="remove", replaces=(refined_id,))
    checked(removal, "otbor")
    approve(admin, removal)
    assert under_marks() == ([], [])
    assert take_back(admin, removal).status_code == 200
    assert under_marks() == (["«Отбор»"], ["«Отбор»"])


def test_marks_of_two_rules_stay_taken_into_account_when_the_rules_are_merged_into_one(issue, marks_contour):
    admin, colleague, a = issue["admin"], issue["colleague"], issue["a"]
    found = [business(a[key]) for key in ("hi", "mid", "low")]
    saved = [mark(colleague, signal_id, verdict="reject", reason=f"Рядовой этап работ, карточка {signal_id}")
             for signal_id in found]

    def under_marks() -> list[list[str]]:
        shown = cards(colleague)
        return [next(block["in_rules"] for block in shown[signal_id]["feedback_blocks"]
                     if block["id"] == one["event_id"]) for signal_id, one in zip(found, saved)]

    rules = []
    for one, text in zip(saved[:2], ("Рядовой этап работ: не брать.", "Этап работ без результата: не брать.")):
        action_id = proposal("otbor", "decision", text, event_ids=(one["event_id"],), quote="Рядовой этап работ")
        checked(action_id, "otbor")
        rules.append(approve(admin, action_id)["rule_id"])
    assert under_marks() == [["«Отбор»"], ["«Отбор»"], []]
    # Оба правила свели в одно по новой отметке: смысл обоих живёт в новом, все три отметки учтены.
    merged = proposal("otbor", "decision", "Рядовой этап работ без результата: не брать.", kind="merge",
                      replaces=tuple(rules), event_ids=(saved[2]["event_id"],), quote="Рядовой этап работ")
    checked(merged, "otbor")
    approve(admin, merged)
    assert under_marks() == [["«Отбор»"], ["«Отбор»"], ["«Отбор»"]]
