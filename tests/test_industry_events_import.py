"""Первое наполнение раздела «Конференции» файлом: поля проверяет то же правило, что у формы; без --apply ничего не
пишется, повтор не двоит записи."""

import json

import pytest

from oiltech_digest import cli
from tests.industry_events_support import PAST, admin, clock, fields, listed, publish  # noqa: F401: фикстуры


@pytest.fixture()
def run(tmp_path, capsys, isolated_db, clock):
    def command(items, *flags):
        path = tmp_path / "events.json"
        path.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
        cli.main(["import-industry-events", "--file", str(path), *flags])
        return capsys.readouterr().out

    return command


def test_dry_run_names_what_is_new_and_writes_nothing(admin, run):
    out = run([fields(), fields(**PAST)])
    assert "новых 2" in out and "ничего не записано" in out
    assert "ADIPEC 2026" in out and "Буровая неделя 2027" in out
    assert listed(admin) == {}


def test_apply_adds_events_and_links_the_past_ones(admin, run):
    publish("На ADIPEC показали буровую")
    assert "новых 2" in run([fields(), fields(**PAST)], "--apply")
    seen = listed(admin)
    assert list(seen) == ["ADIPEC 2026", "Буровая неделя 2027"] and seen["ADIPEC 2026"]["signals"] == 1


def test_second_run_leaves_what_the_admin_has_edited(admin, run):
    run([fields()], "--apply")
    event = listed(admin)["Буровая неделя 2027"]
    admin.put(f"/api/industry-events/{event['id']}", json=fields(venue="Павильон 7"))
    assert "новых 0" in run([fields()], "--apply")
    assert listed(admin)["Буровая неделя 2027"]["venue"] == "Павильон 7" and len(listed(admin)) == 1


def test_renamed_event_does_not_come_back(admin, run):
    """Администратор сменил название: по серии и датам видно, что это то же мероприятие."""
    run([fields()], "--apply")
    event = listed(admin)["Буровая неделя 2027"]
    admin.put(f"/api/industry-events/{event['id']}", json=fields(name="Буровая неделя в Москве"))
    assert "новых 0" in run([fields()], "--apply")
    assert list(listed(admin)) == ["Буровая неделя в Москве"]


def test_the_same_event_twice_in_the_file_stops_it(admin, run):
    with pytest.raises(SystemExit) as stopped:
        run([fields(), fields(name=" буровая неделя 2027")], "--apply")
    assert "дважды" in str(stopped.value)
    assert listed(admin) == {}


def test_one_wrong_record_stops_the_whole_file(admin, run):
    with pytest.raises(SystemExit) as stopped:
        run([fields(), fields(name="Форум 2027", theme="Садоводство")], "--apply")
    assert "Форум 2027" in str(stopped.value) and "Тема" in str(stopped.value)
    assert listed(admin) == {}
