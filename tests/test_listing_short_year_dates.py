"""Даты карточек ленты с годом из двух цифр: прочтение по порядку ленты и запись реестра Anton Oilfield Services.

Страницы синтетические: настоящий HTML сайтов в репо не кладём."""

from datetime import datetime, timezone
import logging

from oiltech_digest.ingestion import dates, request_parser
from oiltech_digest.ingestion.source_overrides_registry import SOURCE_OVERRIDES


def _utc(year: int, month: int, day: int) -> datetime:
    return datetime(year, month, day, tzinfo=timezone.utc)


def test_year_first_dates_are_read_in_the_order_the_list_goes():
    # Anton Oilfield Services: «25-09-09» это 9 сентября 2025 года, днём первым лента шла бы вразнобой. У строки другого
    # вида даты нет.
    assert dates.listing_order_dates(["25-09-09", "24-07-04", "", "23-11-11"]) == [
        _utc(2025, 9, 9), _utc(2024, 7, 4), None, _utc(2023, 11, 11)]


def test_day_first_and_month_first_dates_are_read_by_the_same_rule():
    # «01.06.25» это 1 июня 2025 года, а не 6 января; «11.30.25» бывает только месяцем первым.
    assert dates.listing_order_dates(["01.06.25", "30.05.25"]) == [_utc(2025, 6, 1), _utc(2025, 5, 30)]
    assert dates.listing_order_dates(["11.30.25", "11.12.25", "10.05.25"]) == [
        _utc(2025, 11, 30), _utc(2025, 11, 12), _utc(2025, 10, 5)]


def test_dates_stay_as_parsed_when_the_list_does_not_settle_the_order(caplog):
    assert dates.listing_order_dates(["25-09-09"]) is None, "одна дата: годится и год первым, и день первым"
    assert dates.listing_order_dates(["01-02-03", "01-02-03"]) is None, "подходят все три прочтения"
    assert dates.listing_order_dates(["2025-09-09", "09.09.2025"]) is None, "год из четырёх цифр не трогаем"

    with caplog.at_level(logging.WARNING, logger="oiltech_digest.ingestion.dates"):
        assert dates.listing_order_dates(["25-09-09", "24-07-04", "25-11-11"]) is None, "ни одно не от новых к старым"

    assert "не идут от новых к старым" in caplog.text


def test_registry_entry_of_the_news_table_keeps_the_list_order_and_reads_two_digit_years():
    # Anton Oilfield Services: лента это таблица «дата, заголовок» от новых к старым, дата годом вперёд из двух цифр; на
    # той же странице меню разделов сайта. Карточка без даты остаётся на своём месте ленты.
    entry = SOURCE_OVERRIDES["Anton Oilfield Services / 安东石油"]
    rows = "".join(f'<tr class="results-row"><td width="100px">{day}</td><td><a href="index.php?m=content&amp;'
                   f'c=index&amp;a=show&amp;catid=82&amp;id={n}">Company news number {n} about the oilfield services '
                   f'contract</a></td></tr>' for day, n in (("25-09-09", 4714), ("", 4400), ("24-07-04", 4381),
                                                            ("23-11-11", 4213)))
    menu = "".join(f'<li><a href="index.php?m=content&amp;c=index&amp;a=lists&amp;catid={n}">{label}</a></li>'
                   for n, label in ((261, "Communication with clients and suppliers"), (88, "Notice of the board")))
    page = (f'<html><body><ul class="nav">{menu}</ul><table class="sortable"><tr class="results-row-header"><td>Date'
            f'</td><td>Title</td></tr>{rows}</table></body></html>')
    source = {key: entry.get(key) for key in ("listing_url", "listing_selector", "article_link_selector",
                                              "article_date_selector", "listing_strategy")}

    items = request_parser.extract_candidate_links(source, source["listing_url"], page.encode(), limit=12)

    assert [(item.url.rsplit("=", 1)[-1], item.published_at) for item in items] == [
        ("4714", _utc(2025, 9, 9)), ("4400", None), ("4381", _utc(2024, 7, 4)), ("4213", _utc(2023, 11, 11))]
