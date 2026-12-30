"""«Мои» конференции: отметка «Я собираюсь» у каждой учётки своя, её список одинаков на сайте и в кабинете Telegram и
выгружается файлом для календаря и таблицей."""

from datetime import date
from io import BytesIO
import re

from fastapi.testclient import TestClient
from openpyxl import load_workbook
import pytest

from oiltech_digest import admission, api, industry_event_files
from oiltech_digest.db import repository
from tests.industry_events_support import PAST, add, admin, clock, fields, listed, member, signed_in, sql  # noqa: F401


def _mark(client, event, on=True):
    response = client.request("PUT" if on else "DELETE", f"/api/industry-events/{event['id']}/plan")
    assert response.status_code == 200, response.text
    return response.json()["planned"]


def _mine(client):
    return [name for name, event in listed(client).items() if event["planned"]]


def _unfold(content: bytes) -> str:
    return content.decode("utf-8").replace("\r\n ", "")


def _rows(content: bytes):
    sheet = load_workbook(BytesIO(content)).active
    return [[cell.value for cell in row] for row in sheet.iter_rows()]


@pytest.fixture()
def spring(admin):
    return add(admin)


@pytest.fixture()
def autumn(admin):
    return add(admin, name="Осенний форум 2027", starts_on=None, ends_on=None, month="2027-09", register=None, venue=None)


def test_each_member_marks_for_themselves(admin, member, spring, autumn):
    other = signed_in("second@example.test")
    assert _mark(member, spring) is True
    _mark(other, autumn)
    assert (_mine(member), _mine(other), _mine(admin)) == (["Буровая неделя 2027"], ["Осенний форум 2027"], [])
    assert _mark(member, spring, on=False) is False
    assert (_mine(member), _mine(other)) == ([], ["Осенний форум 2027"])


def test_removing_my_mark_leaves_the_mark_of_another_member(member, spring):
    other = signed_in("second@example.test")
    _mark(member, spring)
    _mark(other, spring)
    _mark(member, spring, on=False)
    assert (_mine(member), _mine(other)) == ([], ["Буровая неделя 2027"])


def test_mark_survives_a_new_login_and_is_the_same_in_telegram(member, spring):
    _mark(member, spring)
    again = TestClient(api.app)
    assert again.post("/api/auth/login", json={"email": "member@example.test", "password": "Kx7#pLm2qRt9"}).status_code == 200
    assert _mine(again) == ["Буровая неделя 2027"]
    token = repository.create_user_session(member.user_id, kind="cabinet")
    cabinet = TestClient(api.app, headers={"Authorization": f"Bearer {token}"})
    assert _mine(cabinet) == ["Буровая неделя 2027"]
    _mark(cabinet, spring, on=False)
    assert _mine(member) == []


def test_marking_twice_and_unmarking_what_was_not_marked_is_fine(member, spring):
    assert _mark(member, spring) is True and _mark(member, spring) is True
    assert _mine(member) == ["Буровая неделя 2027"]
    assert _mark(member, spring, on=False) is False and _mark(member, spring, on=False) is False


def test_past_event_is_not_marked_but_stays_in_mine_and_can_be_removed(admin, member, clock, spring):
    _mark(member, spring)
    clock["day"] = date(2027, 4, 16)
    assert _mine(member) == ["Буровая неделя 2027"] and listed(member)["Буровая неделя 2027"]["past"] is True
    refused = admin.put(f"/api/industry-events/{spring['id']}/plan")
    assert refused.status_code == 409 and "прошло" in refused.json()["detail"]
    assert _mark(member, spring, on=False) is False and _mine(member) == []


def test_mark_of_an_unknown_event_is_404(member):
    assert member.put("/api/industry-events/77/plan").status_code == 404


def test_edit_keeps_marks_and_delete_removes_them(admin, member, spring):
    _mark(member, spring)
    admin.put(f"/api/industry-events/{spring['id']}", json=fields(venue="Павильон 7"))
    assert _mine(member) == ["Буровая неделя 2027"]
    admin.delete(f"/api/industry-events/{spring['id']}")
    assert sql("SELECT count(*) FROM industry_event_plans") == [(0,)]


def test_calendar_file_has_only_my_events_with_dates(member, admin, spring, autumn):
    add(admin, name="Чужая 2027")
    _mark(member, spring)
    _mark(member, autumn)
    response = member.get("/api/industry-events/files/my.ics")
    assert response.status_code == 200 and response.headers["content-type"].startswith("text/calendar")
    text = _unfold(response.content)
    assert text.startswith("BEGIN:VCALENDAR\r\n") and text.endswith("END:VCALENDAR\r\n")
    assert text.count("BEGIN:VEVENT") == 1 and "SUMMARY:Буровая неделя 2027" in text
    # День окончания в календаре не входит в событие, поэтому на день позже последнего.
    assert "DTSTART;VALUE=DATE:20270412" in text and "DTEND;VALUE=DATE:20270416" in text
    assert "LOCATION:Москва\\, Россия\\, Павильон 2" in text and "https://expo.example/ticket" in text
    assert max(len(line) for line in response.content.split(b"\r\n")) <= 75


def test_table_file_has_all_my_events_and_says_what_is_not_defined(member, admin, spring, autumn):
    add(admin, name="Чужая 2027")
    _mark(member, spring)
    _mark(member, autumn)
    response = member.get("/api/industry-events/files/my.xlsx")
    assert response.status_code == 200 and "spreadsheetml" in response.headers["content-type"]
    head, *rows = _rows(response.content)
    assert head == ["Мероприятие", "Даты", "Город", "Страна", "Площадка", "Организатор", "Тема", "Сайт", "Регистрация"]
    assert [row[0] for row in rows] == ["Буровая неделя 2027", "Осенний форум 2027"]
    assert rows[0][1] == "12-15 апреля 2027" and rows[1][1] == "сентябрь 2027, числа не названы"
    assert rows[1][4] == "не определено" and rows[1][8] == "на сайте организатора"


def test_text_that_looks_like_a_formula_stays_text(admin, member):
    event = add(admin, organizer="=HYPERLINK(\"http://evil.example\",\"нажми\")")
    _mark(member, event)
    sheet = load_workbook(BytesIO(member.get("/api/industry-events/files/my.xlsx").content)).active
    assert sheet["F2"].data_type == "s" and sheet["F2"].value.startswith("=HYPERLINK")


def test_marks_in_the_text_do_not_break_calendar_fields(admin, member):
    event = add(admin, note=None, venue="Зал 1; вход, со двора")
    text = _unfold(member.get(f"/api/industry-events/files/{event['id']}.ics").content)
    assert "LOCATION:Москва\\, Россия\\, Зал 1\\; вход\\, со двора" in text


@pytest.mark.parametrize("line_break", ["\n", "\r\n", "\r"])
def test_line_breaks_cannot_add_calendar_fields(line_break):
    """Форма переносы не принимает, но файл календаря на неё не полагается."""
    event = {"id": 1, "name": "Форум", "starts_on": date(2027, 4, 12), "ends_on": date(2027, 4, 12), "city": "Москва", "country": None,
             "venue": f"Зал 1{line_break}ATTACH:https://evil.example/", "organizer": None, "register_url": None, "site_url": "https://expo.example/"}
    text = _unfold(industry_event_files.calendar([event]))
    assert "LOCATION:Москва\\, Зал 1\\nATTACH:https://evil.example/" in text
    assert not any(line.startswith("ATTACH") for line in re.split(r"[\r\n]+", text))


def test_one_event_can_be_saved_to_the_calendar(member, spring, autumn):
    text = _unfold(member.get(f"/api/industry-events/files/{spring['id']}.ics").content)
    assert text.count("BEGIN:VEVENT") == 1 and "SUMMARY:Буровая неделя 2027" in text
    without = member.get(f"/api/industry-events/files/{autumn['id']}.ics")
    assert without.status_code == 409 and "дат" in without.json()["detail"]
    assert member.get("/api/industry-events/files/77.ics").status_code == 404


def test_files_in_telegram_go_by_a_one_time_link_of_their_owner(admin, member, spring, autumn):
    """Системное окно Telegram скачивает без заголовка входа: файл отдаёт одноразовая ссылка, и в нём список её
    владельца, а не того, кто её открыл."""
    _mark(member, spring)
    _mark(admin, autumn)
    links = {ref: member.post("/api/downloads", json={"kind": "industry_events", "ref": ref}).json()
             for ref in ("my.ics", "my.xlsx", f"{spring['id']}.ics")}
    assert links["my.ics"]["file_name"] == "Мои_конференции.ics" and links["my.xlsx"]["file_name"] == "Мои_конференции.xlsx"
    anonymous = TestClient(api.app)
    calendar = anonymous.get(links["my.ics"]["url"])
    assert calendar.status_code == 200 and "Буровая неделя 2027" in _unfold(calendar.content)
    assert [row[0] for row in _rows(anonymous.get(links["my.xlsx"]["url"]).content)][1:] == ["Буровая неделя 2027"]
    assert "Буровая неделя 2027" in _unfold(anonymous.get(links[f"{spring['id']}.ics"]["url"]).content)
    assert anonymous.get(links["my.ics"]["url"]).status_code == 410
    fresh = member.post("/api/downloads", json={"kind": "industry_events", "ref": "my.ics"}).json()
    assert admin.get(fresh["url"]).status_code == 403


def test_link_dies_with_the_access_of_its_owner(admin, member, spring):
    """Допуск сняли, Telegram отвязали: ссылка, взятая за минуту до этого, файл уже не отдаёт."""
    _mark(member, spring)
    link = member.post("/api/downloads", json={"kind": "industry_events", "ref": "my.ics"}).json()
    admission.revoke(member.user_id)
    refused = TestClient(api.app).get(link["url"])
    assert refused.status_code == 403 and "BEGIN" not in refused.text


@pytest.mark.parametrize("ref", ["77.ics", "my.pdf", "../my.ics", "1.xlsx", ""])
def test_unknown_files_give_no_link(member, spring, ref):
    assert member.post("/api/downloads", json={"kind": "industry_events", "ref": ref}).status_code == 404
