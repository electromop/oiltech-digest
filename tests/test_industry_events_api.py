"""Раздел «Конференции»: список видят все вошедшие, ведёт его администратор; поля проверены, прошедшее уходит в прошедшие
само на следующий день после окончания, по Москве."""

from datetime import date

import pytest
from fastapi.testclient import TestClient

from oiltech_digest import api
from tests.industry_events_support import PAST, add, admin, clock, fields, listed, member  # noqa: F401: фикстуры


def test_admin_adds_an_event_and_every_member_sees_it(admin, member):
    saved = add(admin)
    seen = listed(member)["Буровая неделя 2027"]
    assert seen["id"] == saved["id"]
    assert (seen["starts_on"], seen["ends_on"], seen["city"], seen["country"]) == (
        "2027-04-12", "2027-04-15", "Москва", "Россия")
    assert (seen["organizer"], seen["theme"], seen["site"]) == ("Оргкомитет", "Бурение", "https://expo.example/")
    assert seen["register"] == "https://expo.example/ticket" and seen["past"] is False and seen["planned"] is False


def test_member_reads_but_changes_nothing(admin, member):
    event = add(admin)
    url = f"/api/industry-events/{event['id']}"
    refused = [member.post("/api/industry-events", json=fields(name="Своя конференция 2027")),
               member.put(url, json=fields(name="Чужое имя 2027")), member.delete(url)]
    assert [response.status_code for response in refused] == [403, 403, 403]
    assert list(listed(admin)) == ["Буровая неделя 2027"]
    assert member.get("/api/industry-events").json()["can_edit"] is False
    assert admin.get("/api/industry-events").json()["can_edit"] is True


def test_spellings_and_editor_are_shown_only_to_the_admin(admin, member):
    add(admin)
    assert listed(admin)["Буровая неделя 2027"]["variants"] == ["Буровая неделя"]
    assert "variants" not in listed(member)["Буровая неделя 2027"]


@pytest.mark.parametrize(("method", "path"), [
    ("GET", "/api/industry-events"), ("POST", "/api/industry-events"), ("PUT", "/api/industry-events/1"),
    ("DELETE", "/api/industry-events/1"), ("GET", "/api/industry-events/1/signals"),
    ("PUT", "/api/industry-events/1/plan"), ("DELETE", "/api/industry-events/1/plan"),
    ("GET", "/api/industry-events/files/my.ics"), ("GET", "/api/industry-events/files/my.xlsx"),
    ("GET", "/api/industry-events/files/1.ics")])
def test_nothing_is_open_without_a_session(admin, method, path):
    add(admin)
    assert TestClient(api.app).request(method, path, json=fields() if method in ("POST", "PUT") else None).status_code == 401


def test_admin_edits_and_deletes(admin):
    event = add(admin)
    url = f"/api/industry-events/{event['id']}"
    changed = admin.put(url, json=fields(venue="Павильон 7", register=None, organizer=None))
    assert changed.status_code == 200
    seen = listed(admin)["Буровая неделя 2027"]
    assert (seen["venue"], seen["register"], seen["organizer"]) == ("Павильон 7", None, None)
    assert admin.delete(url).status_code == 200 and listed(admin) == {}
    assert admin.delete(url).status_code == 404 and admin.put(url, json=fields()).status_code == 404


def test_same_name_twice_is_refused(admin):
    add(admin)
    again = admin.post("/api/industry-events", json=fields(name="  буровая   неделя 2027 "))
    assert again.status_code == 409 and "уже есть" in again.json()["detail"]
    other = add(admin, name="Буровая неделя 2028", starts_on="2028-04-10", ends_on="2028-04-12")
    renamed = admin.put(f"/api/industry-events/{other['id']}", json=fields(name="Буровая неделя 2027"))
    assert renamed.status_code == 409


def test_dates_may_be_a_month_or_unknown_and_the_list_goes_by_date(admin):
    add(admin, name="Без даты 2027", starts_on=None, ends_on=None)
    add(admin, name="Осенняя 2027", starts_on=None, ends_on=None, month="2027-09")
    add(admin, name="Майская 2027", starts_on="2027-05-20", ends_on="2027-05-20")
    add(admin)
    add(admin, name="Сентябрьская 2027", starts_on="2027-09-28", ends_on="2027-10-01")
    assert list(listed(admin)) == ["Буровая неделя 2027", "Майская 2027", "Сентябрьская 2027", "Осенняя 2027", "Без даты 2027"]
    seen = listed(admin)
    assert seen["Осенняя 2027"]["month"] == "2027-09" and seen["Осенняя 2027"]["starts_on"] is None
    assert seen["Без даты 2027"]["month"] is None


@pytest.mark.parametrize(("changes", "word"), [
    ({"name": " "}, "Название"),
    ({"name": "x" * 201}, "не длиннее 200"),
    ({"name": "<b>Форум</b>"}, "< и >"),
    ({"name": "Форум\u202e2027"}, "видимые"),
    ({"starts_on": "2027-04-15", "ends_on": "2027-04-12"}, "Последний день раньше первого"),
    ({"ends_on": None}, "первый и последний день"),
    ({"ends_on": "2027-06-20"}, "не дольше"),
    ({"starts_on": "2026-08-20", "ends_on": "2026-08-22"}, "с 1 сентября 2026 года"),
    ({"month": "2027-04"}, "или даты, или месяц"),
    ({"starts_on": None, "ends_on": None, "month": "2027-13"}, "Месяц"),
    ({"theme": "Садоводство"}, "Тема"),
    ({"country": "Атлантида"}, "Страна"),
    ({"site": ""}, "официальный сайт"),
    ({"site": "javascript:alert(1)"}, "https://"),
    ({"site": "https://user:secret@expo.example/"}, "без имени и пароля"),
    ({"register": "ftp://expo.example/form"}, "https://"),
    ({"checked_on": "2027-01-01"}, "позже сегодняшнего"),
    ({"variants": []}, "Как пишут"),
    ({"variants": ["я"]}, "двух букв"),
    ({"variants": ["Буровая неделя", "..."]}, "двух букв"),
    ({"variants": ["--"]}, "двух букв"),
    ({"variants": ["2027"]}, "двух букв"),
    ({"variants": ["Буровая неделя 2026"]}, "год"),
    ({"variants": ["имя " + str(number) for number in range(21)]}, "не больше 20"),
])
def test_wrong_fields_are_refused_with_a_reason(admin, changes, word):
    response = admin.post("/api/industry-events", json=fields(**changes))
    assert response.status_code == 422, response.text
    assert word in response.json()["detail"]
    assert listed(admin) == {}


def test_quotes_around_a_spelling_are_not_a_part_of_it(admin):
    """С кавычками внутри имени правило прописной буквы не сработало бы, и «геомодель месторождения» стала бы выставкой."""
    add(admin, variants=["«Геомодель»", "выставка «Нефтегаз»", "\"Буровая неделя\"", "Геомодель"])
    assert listed(admin)["Буровая неделя 2027"]["variants"] == ["Геомодель", "выставка «Нефтегаз»", "Буровая неделя"]


def test_event_goes_to_the_past_on_the_day_after_its_end(admin, clock):
    add(admin)
    add(admin, name="Осенняя 2027", starts_on=None, ends_on=None, month="2027-09")
    add(admin, name="Без даты 2027", starts_on=None, ends_on=None)
    def past():
        return [name for name, event in listed(admin).items() if event["past"]]

    clock["day"] = date(2027, 4, 15)
    assert past() == []
    clock["day"] = date(2027, 4, 16)
    assert past() == ["Буровая неделя 2027"]
    clock["day"] = date(2027, 9, 30)
    assert past() == ["Буровая неделя 2027"]
    clock["day"] = date(2027, 10, 1)
    assert past() == ["Буровая неделя 2027", "Осенняя 2027"]


def test_day_is_counted_by_moscow():
    from datetime import datetime, timezone

    from oiltech_digest import industry_events

    assert industry_events.moscow_day(datetime(2027, 4, 15, 20, 59, tzinfo=timezone.utc)) == date(2027, 4, 15)
    assert industry_events.moscow_day(datetime(2027, 4, 15, 21, 0, tzinfo=timezone.utc)) == date(2027, 4, 16)


def test_editions_of_one_series_keep_one_spelling(admin):
    add(admin, **PAST)
    add(admin, **{**PAST, "name": "ADIPEC 2027", "series": " adipec ", "starts_on": "2027-11-01", "ends_on": "2027-11-04"})
    seen = listed(admin)
    assert seen["ADIPEC 2026"]["series"] == seen["ADIPEC 2027"]["series"] == "ADIPEC"


def test_short_name_and_series_come_from_the_name_when_left_empty(admin):
    add(admin, name="Нефтегаз-2027", short="", series="")
    seen = listed(admin)["Нефтегаз-2027"]
    assert (seen["short"], seen["series"]) == ("Нефтегаз", "Нефтегаз")


@pytest.mark.parametrize(("city", "country", "point"), [
    ("Геленджик", "Россия", [38.07, 44.58]), ("Вудлендс, Техас", "США", [-95.49, 30.16]),
    ("орёл", "Россия", [36.08, 52.97]), ("Донецк", "Россия", [37.8, 48.02]), ("Город Без Карты", "Россия", None),
    (None, "Россия", None), ("Геленджик", None, None)])
def test_city_gets_its_place_on_the_map(admin, member, city, country, point):
    """Города, которого нет в справочнике, запись не лишает: точка встанет в середину страны."""
    add(admin, city=city, country=country)
    assert listed(member)["Буровая неделя 2027"]["point"] == point
