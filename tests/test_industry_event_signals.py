"""Связь прошедших мероприятий с публикациями: принятые сигналы и остальные публикации, пересчёт при правке записи и раз
в сутки шагом планировщика. Правило «называет или нет» проверяют тесты test_industry_event_links.py."""

from datetime import date

from psycopg import errors as pg_errors
import pytest

from oiltech_digest import cli
from oiltech_digest.db import industry_event_signals
from tests.industry_events_support import (PAST, add, admin, clock, evidence, fields, listed, member,  # noqa: F401
                                           publish, reprint, sql, story)


def _signals(client, name="ADIPEC 2026"):
    response = client.get(f"/api/industry-events/{listed(client)[name]['id']}/signals")
    assert response.status_code == 200, response.text
    return response.json()["signals"]


def _step(capsys):
    cli.main(["link-industry-events"])
    return capsys.readouterr().out


def test_past_event_shows_its_signals_and_the_number_of_other_publications(admin, member):
    strong = publish("На ADIPEC показали буровую", score=82, band="strong")
    weak = publish("Рынок сервиса", body="Договор подписан на ADIPEC 2026.", score=30, band="weak", day=date(2026, 11, 20))
    publish("На ADIPEC обсудили моду", shown=False)
    publish("Буровая установка без выставки")
    add(admin, **PAST)
    seen = listed(member)["ADIPEC 2026"]
    assert (seen["past"], seen["signals"], seen["others"], seen["linking"]) == (True, 2, 1, False)
    assert [signal["id"] for signal in _signals(member)] == [strong, weak]


def test_signal_tells_what_happened_where_it_was_published_and_when(admin):
    number = publish("На ADIPEC показали буровую", source="Вестник сервиса", day=date(2026, 11, 4))
    add(admin, **PAST)
    [signal] = _signals(admin)
    assert signal == {"id": number, "title": "На ADIPEC показали буровую", "summary": "Суть: На ADIPEC показали буровую",
                      "step": "strong", "score": 80.0, "showcase": "business", "source": "Вестник сервиса",
                      "date": "2026-11-04"}


def test_signals_go_from_strong_to_weak_and_by_score_inside_a_step(admin):
    order = [publish(f"ADIPEC новость {score}", score=score, band=band)
             for score, band in ((75, "strong"), (90, "strong"), (66, "useful"), (55, "watch"), (20, "weak"))]
    add(admin, **PAST)
    assert [signal["id"] for signal in _signals(admin)] == [order[1], order[0], *order[2:]]


def test_find_of_the_search_counts_and_a_merged_copy_does_not_double_the_card(admin):
    main = publish("ADIPEC: контракт на сервис")
    copy = publish("Контракт на сервис заключён на ADIPEC")
    sql("UPDATE signals SET merged_into_signal_id = %s WHERE id = %s", (main, copy))
    found = evidence("Rig contract", fact="The contract was signed at ADIPEC 2026.", publisher="Rig Journal")
    add(admin, **PAST)
    assert {signal["id"] for signal in _signals(admin)} == {main, found}
    assert (listed(admin)["ADIPEC 2026"]["signals"], listed(admin)["ADIPEC 2026"]["others"]) == (2, 0)
    [radar] = [signal for signal in _signals(admin) if signal["id"] == found]
    assert (radar["source"], radar["showcase"]) == ("Rig Journal", "technology")


def test_reprint_without_its_own_card_counts_for_the_card_it_stands_in(admin):
    """Перепечатке карточку не заводят. Выставка названа только в ней, а сигнал есть: карточка главной статьи."""
    main = publish("Контракт на сервис подписан")
    reprint("Контракт на сервис подписан на ADIPEC 2026", of=main)
    add(admin, **PAST)
    assert [signal["id"] for signal in _signals(admin)] == [main]
    assert (listed(admin)["ADIPEC 2026"]["signals"], listed(admin)["ADIPEC 2026"]["others"]) == (1, 0)


def test_publication_of_two_cards_is_one_publication(admin):
    """Своя карточка статьи отклонена, но статья стоит и в видимой карточке: «в ленты не вошла» о ней сказать нельзя."""
    shown = publish("Контракт на сервис подписан")
    publish("Подробности контракта с выставки ADIPEC", shown=False)
    [(article_id,)] = sql("SELECT origin_article_id FROM signals WHERE otbor_decision = 'reject'")
    sql("INSERT INTO signal_evidence (signal_id, article_id, source_url, title) VALUES (%s, %s, 'https://news.example/two', 'Подробности')",
        (shown, article_id))
    add(admin, **PAST)
    assert (listed(admin)["ADIPEC 2026"]["signals"], listed(admin)["ADIPEC 2026"]["others"]) == (1, 0)
    sql("UPDATE signals SET otbor_decision = 'reject'")
    assert (listed(admin)["ADIPEC 2026"]["signals"], listed(admin)["ADIPEC 2026"]["others"]) == (0, 1)


def test_story_of_a_colleague_without_a_link_counts_too(admin):
    told = story("Новый долотный сервис", summary="Видел на стенде ADIPEC: сервис показали вживую.")
    story("Обед с заказчиком", summary="Говорили о планах.")
    add(admin, **PAST)
    [signal] = _signals(admin)
    assert (signal["id"], signal["source"], signal["date"]) == (told, "Материал коллеги", "2026-11-06")
    assert (listed(admin)["ADIPEC 2026"]["signals"], listed(admin)["ADIPEC 2026"]["others"]) == (1, 0)


def test_event_with_only_a_month_is_searched_over_the_whole_month(admin, clock, capsys):
    publish("На форуме «Энергия Сахалина» подписан контракт", day=date(2026, 11, 20))
    add(admin, name="Энергия Сахалина 2026", starts_on=None, ends_on=None, month="2026-11", variants=["Энергия Сахалина"])
    seen = listed(admin)["Энергия Сахалина 2026"]
    assert (seen["past"], seen["signals"], seen["linking"]) == (True, 1, False)
    publish("Итоги форума «Энергия Сахалина»", day=date(2026, 12, 2))
    sql("UPDATE industry_events SET linked_at = now() - interval '1 day'")
    assert "Энергия Сахалина 2026" in _step(capsys)
    assert listed(admin)["Энергия Сахалина 2026"]["signals"] == 2


def test_trial_finds_are_not_seen_anywhere(admin):
    found = evidence("Rig contract", fact="Signed at ADIPEC 2026.")
    sql("UPDATE signals SET selector = 'otbor_trial' WHERE id = %s", (found,))
    add(admin, **PAST)
    assert (listed(admin)["ADIPEC 2026"]["signals"], listed(admin)["ADIPEC 2026"]["others"]) == (0, 0)


def test_card_hidden_from_the_feeds_becomes_one_of_the_other_publications(admin):
    number = publish("На ADIPEC показали буровую")
    add(admin, **PAST)
    assert (listed(admin)["ADIPEC 2026"]["signals"], listed(admin)["ADIPEC 2026"]["others"]) == (1, 0)
    sql("UPDATE signals SET otbor_decision = 'reject' WHERE id = %s", (number,))
    assert (listed(admin)["ADIPEC 2026"]["signals"], listed(admin)["ADIPEC 2026"]["others"]) == (0, 1)
    assert _signals(admin) == []


def test_new_spelling_is_searched_right_after_the_edit(admin):
    publish("Итоги форума в Абу-Даби", body="Абу-Дабийская нефтяная выставка собрала сервисные компании.")
    event = add(admin, **PAST)
    assert listed(admin)["ADIPEC 2026"]["signals"] == 0
    changed = fields(**{**PAST, "variants": ["ADIPEC", "Абу-Дабийская нефтяная выставка"]})
    assert admin.put(f"/api/industry-events/{event['id']}", json=changed).status_code == 200
    assert listed(admin)["ADIPEC 2026"]["signals"] == 1


def test_letter_yo_does_not_hide_a_publication(admin):
    publish("Форум Озёрная нефть открылся", day=date(2026, 11, 3))
    add(admin, **{**PAST, "name": "Озерная нефть 2026", "series": "", "short": "", "variants": ["Озерная нефть"]})
    assert listed(admin)["Озерная нефть 2026"]["signals"] == 1


def test_step_finds_publications_that_came_later_once_a_day(admin, clock, capsys):
    add(admin, **PAST)
    publish("ADIPEC: итоги выставки", day=date(2026, 12, 1))
    assert "нет мероприятий" in _step(capsys)
    assert listed(admin)["ADIPEC 2026"]["signals"] == 0
    sql("UPDATE industry_events SET linked_at = now() - interval '21 hours'")
    out = _step(capsys)
    assert "ADIPEC 2026" in out and "1" in out
    assert listed(admin)["ADIPEC 2026"]["signals"] == 1


def test_step_waits_for_the_first_day_and_stops_half_a_year_after_the_end(admin, clock, capsys):
    add(admin)
    add(admin, **PAST)
    yesterday = "UPDATE industry_events SET linked_at = now() - interval '1 day'"
    sql(yesterday)
    clock["day"] = date(2027, 4, 11)
    out = _step(capsys)
    assert "ADIPEC 2026" in out and "Буровая неделя" not in out
    sql(yesterday)
    clock["day"] = date(2027, 5, 5)
    out = _step(capsys)
    assert "Буровая неделя 2027" in out and "ADIPEC" not in out


def test_failed_search_of_one_event_leaves_the_others_searched_and_the_step_failed(admin, monkeypatch, capsys):
    publish("На ADIPEC показали буровую")
    add(admin, **PAST)
    add(admin, name="Gastech 2026", starts_on="2026-09-14", ends_on="2026-09-17", month=None, variants=["Gastech"])
    sql("DELETE FROM industry_event_links")
    sql("UPDATE industry_events SET linked_at = NULL")
    search = industry_event_signals.candidates

    def candidates(names, since, until):
        if "gastech" in names.lower():
            raise pg_errors.QueryCanceled("canceling statement due to statement timeout")
        return search(names, since, until)

    monkeypatch.setattr(industry_event_signals, "candidates", candidates)
    with pytest.raises(SystemExit) as stopped:
        cli.main(["link-industry-events"])
    assert "Gastech 2026" in str(stopped.value)
    assert "ADIPEC 2026, публикаций 1" in capsys.readouterr().out
    assert listed(admin)["ADIPEC 2026"]["signals"] == 1


def test_edit_during_the_search_is_not_overwritten_by_its_result(admin, monkeypatch):
    publish("На ADIPEC показали буровую")
    publish("Форум сервиса прошёл в Абу-Даби")
    event = add(admin, **PAST)
    search = industry_event_signals.candidates
    renamed = {**fields(**PAST), "variants": ["Форум сервиса"]}

    def candidates(names, since, until):
        found = list(search(names, since, until))
        if "adipec" in names.lower():
            monkeypatch.setattr(industry_event_signals, "candidates", search)
            assert admin.put(f"/api/industry-events/{event['id']}", json=renamed).status_code == 200
        return found

    monkeypatch.setattr(industry_event_signals, "candidates", candidates)
    sql("UPDATE industry_events SET linked_at = NULL")
    cli.main(["link-industry-events"])
    assert [signal["title"] for signal in _signals(admin)] == ["Форум сервиса прошёл в Абу-Даби"]


def test_upcoming_event_has_no_signals_yet(admin):
    publish("Программа ADIPEC 2027 объявлена", day=date(2026, 12, 20))
    add(admin, **{**PAST, "name": "ADIPEC 2027", "starts_on": "2027-11-01", "ends_on": "2027-11-04"})
    seen = listed(admin)["ADIPEC 2027"]
    assert (seen["past"], seen["signals"], seen["others"], seen["linking"]) == (False, 0, 0, False)


def test_search_changes_neither_cards_nor_articles(admin, capsys):
    publish("На ADIPEC показали буровую")
    publish("На ADIPEC обсудили моду", shown=False)
    snapshot = "SELECT md5(string_agg(t::text, '|' ORDER BY t.id)) FROM {} t"
    before = [sql(snapshot.format(table)) for table in ("signals", "articles", "article_cards", "sources")]
    add(admin, **PAST)
    sql("UPDATE industry_events SET linked_at = NULL")
    _step(capsys)
    assert [sql(snapshot.format(table)) for table in ("signals", "articles", "article_cards", "sources")] == before


def test_signals_of_an_unknown_event_are_404(admin):
    assert admin.get("/api/industry-events/999/signals").status_code == 404


@pytest.mark.parametrize("gone", ["articles", "industry_events"])
def test_deleted_publication_or_event_leaves_no_links(admin, gone):
    publish("На ADIPEC показали буровую")
    add(admin, **PAST)
    if gone == "articles":
        sql("UPDATE signals SET origin_article_id = NULL")
        sql("DELETE FROM article_cards")
    sql(f"DELETE FROM {gone}")
    assert sql("SELECT count(*) FROM industry_event_links") == [(0,)]
