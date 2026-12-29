"""Раздел «Уже применено» экрана «Обратная связь»: HTTP API платформы на тестовой базе.

Что отметки поменяли в карточках: было и стало, слова эксперта, почему не применилось. Любое изменение отменяется, а
отменённое по ошибке применяется снова. Открывается последняя неделя, в которую что-то менялось; поиск идёт по всем.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from oiltech_digest import feed_window, feedback_changes, feedback_undo
from oiltech_digest.db import connection, feedback_store
from oiltech_digest.feed_window import MSK
from tests.digest_user_path_support import issue  # noqa: F401: фикстура
from tests.digest_user_path_support import msk
from tests.os_journal_support import business, cards, old_proposal, settings
from tests.os_v2_support import Models, fitted, mark, marks_contour, run_marks  # noqa: F401: фикстура
from tests.otbor_support import contour  # noqa: F401: фикстура


def listing(person, **params) -> dict:
    response = person.get("/api/feedback-journal/applied", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def changes(person, **params) -> dict[int, list[dict]]:
    """Изменения по карточкам."""
    return {row["signal_id"]: row["changes"] for row in listing(person, **params)["rows"]}


def press(person, action_id: int, what: str, change: int = 0):
    return person.post(f"/api/feedback-journal/actions/{action_id}/{what}", json={"change": change})


def monday(weeks_ago: int = 0) -> str:
    today = datetime.now(MSK).date()
    return (today - timedelta(days=today.isoweekday() - 1 + 7 * weeks_ago)).isoformat()


def test_a_change_shows_what_was_and_what_became_with_the_words_of_the_expert(issue, marks_contour, monkeypatch):
    admin, a = issue["admin"], issue["a"]
    text, field, noise = business(a["hi"]), business(a["mid"], region="Россия"), business(a["low"])
    mark(admin, text, corrected_title="Сервисная компания взяла контракт на ремонт 40 скважин в Западной Сибири")
    saved = mark(admin, field, reason="Работы идут в Норвегии.", attributes={"region": "Европа"})
    # Рекомендации у карточки, которую эта же отметка убрала, агенту не нужны: это не отказ.
    mark(admin, noise, verdict="reject", reason="Реклама семинара.", comment="Семинары не брать.")
    run_marks(monkeypatch, Models(fit={"title": fitted("Контракт на ремонт 40 скважин в Западной Сибири")}))

    found = changes(admin)

    [title], [region], [removed] = found[text], found[field], found[noise]
    assert [row["refused"] for row in listing(admin)["rows"]] == [[], [], []] and listing(admin)["weeks"][0]["changes"] == 3
    assert (title["group"], title["texts"]) == ("text", [
        {"label": "Заголовок", "before": "Материал hi", "after": "Контракт на ремонт 40 скважин в Западной Сибири"}])
    assert (region["group"], region["label"], region["before"], region["after"]) == ("field", "Регион", "Россия", "Европа")
    assert (removed["group"], removed["label"], removed["note"]) == ("removed", "Убрано из лент", "шум")
    row = next(one for one in listing(admin)["rows"] if one["signal_id"] == field)
    assert (row["mark"], row["reason"], row["showcase"]) == (saved["event_id"], "Работы идут в Норвегии.", "business")
    assert region["can_undo"] is True
    settings(admin, tab_visible_to="all")
    assert not any(one["can_undo"] for rows in changes(issue["colleague"]).values() for one in rows)


def test_what_did_not_apply_says_why(issue, marks_contour, monkeypatch):
    admin = issue["admin"]
    signal_id = business(issue["a"]["hi"])
    mark(admin, signal_id, corrected_title="Сервисная компания взяла контракт на ремонт 40 скважин в Западной Сибири")
    [waits] = [row["pending"] for row in listing(admin)["rows"]]
    assert [one["label"] for one in waits] == ["подгонка текста «Сутью и переводом»"]

    run_marks(monkeypatch, Models(fit={"title": fitted("Контракт на ремонт 55 скважин у Примернефти")}))

    [row] = listing(admin)["rows"]
    assert (row["pending"], row["changes"]) == ([], [])
    assert row["refused"] == [
        {"field": "title", "label": "Заголовок", "reason": "числа 55 нет ни в публикации, ни в тексте эксперта"}]


def test_the_last_week_with_changes_opens_and_search_looks_through_all_weeks(issue):
    admin, a = issue["admin"], issue["a"]
    assert listing(admin) == {"week": None, "weeks": [], "rows": []}
    old, older = business(a["hi"]), business(a["mid"])
    for signal_id in (old, older):
        mark(admin, signal_id, attributes={"region": "Европа"})
    mark(admin, older, attributes={"event_type": "нет такого"})
    with connection.get_connection() as conn:
        for signal_id, weeks in ((old, 2), (older, 5)):
            conn.execute("UPDATE feedback_actions SET created_at = now() - make_interval(weeks => %s) WHERE signal_id = %s",
                         (weeks, signal_id))
        conn.commit()

    found = listing(admin)

    assert found["week"] == monday(2) and [row["signal_id"] for row in found["rows"]] == [old]
    # Число недели считает и то, что не применилось.
    assert found["weeks"] == [{"start": monday(2), "changes": 1}, {"start": monday(5), "changes": 2}]
    assert admin.get("/api/feedback-journal/waiting").json()["counts"]["applied"] == 1
    assert set(changes(admin, week=monday(5))) == {older}
    # Номер карточки, слова заголовка и слова самого изменения.
    for query, wanted in ((f"№{older}", {older}), ("материал mid", {older}), ("европа", {old, older}), ("буровая", set())):
        assert set(changes(admin, q=query)) == wanted
    for wrong in ({"week": "вчера"}, {"week": "9999-12-31"}, {"q": "нулевой символ \x00"}):
        assert admin.get("/api/feedback-journal/applied", params=wrong).status_code == 422, wrong


def test_an_undone_change_can_be_applied_again(issue):
    admin, colleague, a = issue["admin"], issue["colleague"], issue["a"]
    region, noise = business(a["hi"], region="Россия"), business(a["mid"])
    first = mark(admin, region, attributes={"region": "Европа"})["action_id"]
    second = mark(admin, noise, verdict="reject", reason="Реклама семинара.")["action_id"]
    for action_id in (first, second):
        assert press(admin, action_id, "undo").status_code == 200
    assert cards(admin)[region]["region"] == "Россия" and noise in cards(admin)
    assert all((one["undone"], one["can_undo"], one["can_redo"]) == (True, False, True)
               for rows in changes(admin).values() for one in rows)
    assert press(colleague, first, "redo").status_code == 403 and press(admin, first, "redo", change=5).status_code == 409

    assert [press(admin, one, "redo").status_code for one in (first, second)] == [200, 200]

    assert cards(admin)[region]["region"] == "Европа" and noise not in cards(admin)
    assert press(admin, first, "redo").status_code == 409
    # Круг замкнулся: применённое снова отменяется.
    assert press(admin, first, "undo").status_code == 200
    assert cards(admin)[region]["region"] == "Россия"


def test_a_field_changed_since_the_undo_is_not_overwritten(issue):
    admin = issue["admin"]
    signal_id = business(issue["a"]["hi"], region="Россия")
    action_id = mark(admin, signal_id, attributes={"region": "Европа"})["action_id"]
    assert press(admin, action_id, "undo").status_code == 200
    mark(admin, signal_id, attributes={"region": "Ближний Восток"})

    refused = press(admin, action_id, "redo")

    assert (refused.status_code, refused.json()["detail"]) == (409, "поле «Регион» с тех пор поменяли")
    assert cards(admin)[signal_id]["region"] == "Ближний Восток"


def test_a_text_changed_since_the_undo_is_not_called_applied_again(issue):
    """На карточке лежит последняя правка: прежняя, применённая снова, осталась бы под ней, а экран сказал бы «готово»."""
    admin = issue["admin"]
    signal_id = business(issue["a"]["hi"])
    issue["analyst"].mark(issue["a"]["hi"])

    def write(title: str) -> int:
        response = admin.patch(f"/api/signals/{signal_id}/issue-material", json={"title": title})
        assert response.status_code == 200, response.text
        return next(row["id"] for row in listing(admin)["rows"] if any(not one["undone"] for one in row["changes"]))

    first = write("Первая правка заголовка")
    assert press(admin, first, "undo").status_code == 200
    second = write("Вторая правка заголовка")

    refused = press(admin, first, "redo")

    assert (refused.status_code, refused.json()["detail"]) == (409, "заголовок с тех пор поменяли")
    assert cards(admin)[signal_id]["title_ru"] == "Вторая правка заголовка"
    assert press(admin, second, "undo").status_code == 200 and press(admin, first, "redo").status_code == 200
    assert cards(admin)[signal_id]["title_ru"] == "Первая правка заголовка"


def test_a_step_cut_off_in_the_middle_is_finished_by_pressing_again(issue, monkeypatch):
    """Приложение перезапустили между карточкой и журналом: значение уже на карточке, строка ещё «отменено». Второе
    нажатие закрывает строку, а не говорит «поле поменяли»."""
    admin, a = issue["admin"], issue["a"]
    region, noise = business(a["hi"], region="Россия"), business(a["mid"])
    rows = [mark(admin, region, attributes={"region": "Европа"})["action_id"],
            mark(admin, noise, verdict="reject", reason="Реклама семинара.")["action_id"]]
    assert [press(admin, one, "undo").status_code for one in rows] == [200, 200]

    def broken(*_args, **_kwargs):
        raise RuntimeError("соединение оборвалось")

    with monkeypatch.context() as cut:
        cut.setattr(feedback_undo, "_mark", broken)
        for one in rows:
            with pytest.raises(RuntimeError):
                press(admin, one, "redo")
    assert cards(admin)[region]["region"] == "Европа" and noise not in cards(admin)
    assert all(one["can_redo"] for found in changes(admin).values() for one in found)

    assert [press(admin, one, "redo").status_code for one in rows] == [200, 200]

    assert all(one["can_undo"] for found in changes(admin).values() for one in found)
    assert [press(admin, one, "undo").status_code for one in rows] == [200, 200]
    assert cards(admin)[region]["region"] == "Россия" and noise in cards(admin)


def test_an_undo_that_failed_leaves_the_change_in_force(issue, monkeypatch):
    admin = issue["admin"]
    signal_id = business(issue["a"]["hi"], region="Россия")
    action_id = mark(admin, signal_id, attributes={"region": "Европа"})["action_id"]

    def broken(*_args, **_kwargs):
        raise RuntimeError("соединение оборвалось")

    with monkeypatch.context() as cut:
        cut.setattr(feedback_changes, "undo_change", broken)
        with pytest.raises(RuntimeError):
            press(admin, action_id, "undo")

    [change] = changes(admin)[signal_id]
    assert (cards(admin)[signal_id]["region"], change["undone"], change["can_undo"]) == ("Европа", False, True)
    assert press(admin, action_id, "undo").status_code == 200


def test_a_change_is_not_applied_again_to_a_card_of_a_closed_issue(issue, monkeypatch):
    admin, analyst, article_id = issue["admin"], issue["analyst"], issue["a"]["hi"]
    signal_id = business(article_id, region="Россия")
    action_id = mark(admin, signal_id, attributes={"region": "Европа"})["action_id"]
    assert press(admin, action_id, "undo").status_code == 200
    analyst.mark(article_id)
    # Сентябрь закрыт: выпуск сентября только на просмотр.
    monkeypatch.setattr(feed_window, "_now", lambda: msk(2026, 10, 12, 12, 0))

    refused = press(admin, action_id, "redo")

    assert (refused.status_code, refused.json()["detail"]) == (
        409, "карточка в выпуске закрытого месяца: закрытый выпуск только на просмотр")
    assert cards(analyst)[signal_id]["region"] == "Россия"


def test_a_change_from_the_earlier_weekly_proposals_is_here_too(issue):
    """До отметок с действием карточку меняли согласованные предложения разбора: их изменения видны и отменяются."""
    admin = issue["admin"]
    signal_id = business(issue["a"]["hi"], region="Россия")
    event = mark(admin, signal_id, reason="Работы в Норвегии.")["event_id"]
    action_id = old_proposal(signal_id, "region", {"region": "Европа"}, [event], "Работы в Норвегии")

    [row] = listing(admin)["rows"]

    [change] = row["changes"]
    assert (row["id"], row["mark"], change["before"], change["after"], change["quote"]) == (
        action_id, event, "Россия", "Европа", "Работы в Норвегии")
    assert press(admin, action_id, "undo").status_code == 200
    assert cards(admin)[signal_id]["region"] == "Россия"
    assert press(admin, action_id, "redo").status_code == 200
    assert cards(admin)[signal_id]["region"] == "Европа"
