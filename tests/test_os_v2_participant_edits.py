"""ОС v2, правки участников, шов 1: HTTP API платформы на тестовой базе.

Отметка участника карточку не меняет: всё, что она поменяла бы, будь она отметкой администратора (уборка, категория,
склейка, пересчёт баллов, заголовок, суть, атрибуты из поля «Атрибуты сигнала»), становится правкой участника и ждёт
решения администратора во вкладке «Предложено пользователями». «Принять» применяет правку тем же путём, что отметку
администратора, и изменение появляется в «Применено автоматически» с отменой; «Отклонить» ничего не меняет; без решения
дольше срока правка «устарело». Участник видит статус под своей отметкой, значок «ждёт решения» видит только
администратор.

Часы окна ленты заморожены на 29.09 12:00 МСК (фикстура issue): сентябрь открыт, август в архиве.
"""

from __future__ import annotations

from oiltech_digest import cli
from oiltech_digest.db import connection
from tests.digest_user_path_support import issue  # noqa: F401: фикстура
from tests.os_journal_support import business, cards, settings
from tests.os_v2_support import applied_entry, mark, marks_contour  # noqa: F401: фикстура
from tests.otbor_support import contour  # noqa: F401: фикстура


def _page(person, **params) -> dict:
    response = person.get("/api/feedback-journal", params={"limit": 200, "week": "all", **params})
    assert response.status_code == 200, response.text
    return response.json()


def _proposed(person, **params) -> list[dict]:
    return _page(person, tab="proposed", **params)["entries"]


def test_participant_mark_becomes_an_edit_waiting_for_the_admin_and_the_card_stays_as_it_was(issue, marks_contour):
    admin, colleague, a = issue["admin"], issue["colleague"], issue["a"]
    signal_id = business(a["hi"], region="Россия")

    saved = mark(colleague, signal_id, verdict="reject", reason="Без новой ценности", attributes={"region": "Европа"})

    assert (saved["applied"], saved["block"]["edit_status"]) == (False, "pending")
    shown = cards(admin)[signal_id]
    assert (shown["region"], shown["feedback_blocks"][-1]["edit_status"]) == ("Россия", "pending")
    page = _page(admin, tab="proposed")
    [row] = page["entries"]
    assert (row["kind"], row["status"], row["status_label"], row["author"], row["role_label"]) == (
        "participant_edit", "pending", "ждёт администратора", "colleague@example.test", "участник")
    # Что предлагает, рядом с тем, что на карточке сейчас.
    assert row["result"] == "Убрать (шум); Регион: Россия → Европа"
    assert (row["signal_id"], row["event_id"], row["can_decide"]) == (signal_id, saved["event_id"], True)
    assert page["counts"]["proposed"] == 1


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
    assert (row["status"], row["status_label"], row["can_decide"]) == ("approved", "принято", False)
    assert row["result"] == "Принято: Категория: технология; Регион: Россия → Европа"
    assert _page(admin, tab="proposed")["counts"]["proposed"] == 0
    applied = applied_entry(admin, signal_id)
    assert applied["accepted_from"] == {"edit_id": edit["id"], "author": "colleague@example.test",
                                        "role_label": "участник"}
    assert [one["label"] for one in applied["undo"]] == ["Вернуть категорию", "Вернуть: регион"]

    undone = admin.post(f"/api/feedback-journal/actions/{applied['action_id']}/undo", json={"change": 1})

    assert undone.status_code == 200, undone.text
    assert cards(admin, "technology")[signal_id]["region"] == "Россия"


def test_dismissed_edit_changes_nothing_stays_in_the_journal_and_cannot_be_decided_again(issue, marks_contour):
    admin, colleague, a = issue["admin"], issue["colleague"], issue["a"]
    signal_id = business(a["hi"], region="Россия")
    mark(colleague, signal_id, verdict="wrong_domain", reason="Не про нефтесервис", attributes={"region": "Европа"})
    [edit] = _proposed(admin)

    response = _decide(admin, edit["id"], "dismiss")

    assert (response.status_code, response.json()["status"]) == (200, "dismissed")
    shown = cards(admin)[signal_id]
    assert (shown["region"], shown["feedback_blocks"][-1]["edit_status"]) == ("Россия", "dismissed")
    [row] = _proposed(admin, status="dismissed")
    assert (row["status_label"], row["result"]) == (
        "отклонено", "Отклонено, карточка без изменений: Убрать (не релевантно); Регион: Европа")
    assert _proposed(admin, status="pending") == []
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

    [row] = _proposed(admin)
    assert (row["status"], row["status_label"], row["result"]) == (
        "stale", "устарело", "Устарело: без решения дольше 30 дней")
    assert cards(admin)[signal_id]["region"] == "Россия"
    assert _decide(admin, edit["id"], "approve").status_code == 409


def test_only_the_admin_decides_an_edit_and_the_journal_stays_closed_to_participants(issue, marks_contour):
    admin, colleague, a = issue["admin"], issue["colleague"], issue["a"]
    signal_id = business(a["hi"], region="Россия")
    mark(colleague, signal_id, attributes={"region": "Европа"})
    [edit] = _proposed(admin)

    assert _decide(colleague, edit["id"], "approve").status_code == 403
    settings(admin, tab_visible_to="admin")
    assert colleague.get("/api/feedback-journal", params={"tab": "proposed"}).status_code == 403
    assert [row["status"] for row in _proposed(admin)] == ["pending"]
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
