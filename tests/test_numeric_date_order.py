"""Порядок дня и месяца в числовой дате публикации.

Дата через точку («05.11.2026») пишется днём первым, а разбор читал её месяцем первым: 5 ноября становилось 11 мая, и
такую прошедшую дату рубеж будущего не отсекал. Дату со слешем одни сайты пишут днём первым («24/08/2026»), другие
месяцем первым («11/24/2026»): порядок видно по однозначным датам той же страницы. Страницы синтетические: настоящий
HTML сайтов в репо не кладём."""

import pytest

from oiltech_digest.ingestion import dates, normalize, request_parser
from tests.test_article_page import _day, _page_with_neighbour_cards

LISTING = "https://example.com/"


@pytest.mark.parametrize(("raw", "expected"), [
    ("05.11.2026", "2026-11-05T00:00:00+00:00"),
    (" 05.11.2026 14:30", "2026-11-05T14:30:00+00:00"),
    ("14:00 05.11.2026", "2026-11-05T14:00:00+00:00"),
    ("Thu, 05.11.2026", "2026-11-05T00:00:00+00:00"),
    ("05.11.26", "2026-11-05T00:00:00+00:00"),
    ("05/11/2026", "2026-05-11T00:00:00+00:00"),  # слеш без подсказки страницы: месяц первым, как прежде
    ("2026-05-11", "2026-05-11T00:00:00+00:00"),
    ("2026-05-11T10:00:00+03:00", "2026-05-11T10:00:00+03:00"),
    ("2026.05.11", "2026-05-11T00:00:00+00:00"),
])
def test_dotted_date_is_read_day_first_wherever_it_stands(raw, expected):
    assert dates.parse_datetime(raw).isoformat() == expected


def _listing_dates(source: dict, body: bytes) -> dict[str, str | None]:
    return {c.url.rsplit("/", 1)[-1]: c.published_at.date().isoformat() if c.published_at else None
            for c in request_parser.extract_candidate_links(source, LISTING, body, limit=50)}


def _selector_listing(*dated: tuple[str, str]) -> bytes:
    cards = "".join(f'<div class="card"><a href="/news/{slug}">Contractor completes the {slug} project offshore</a>'
                    f'<span class="when">{when}</span></div>' for slug, when in dated)
    return f"<html><body>{cards}</body></html>".encode()


SELECTORS = {"listing_selector": "div.card", "article_date_selector": "span.when"}


def test_date_selector_reads_a_dotted_date_day_first():
    body = _selector_listing(("first-well", "05.11.2026"), ("second-well", "05/11/2026"))

    assert _listing_dates(SELECTORS, body) == {"first-well": "2026-11-05", "second-well": "2026-05-11"}


def test_dotted_date_in_the_time_attribute_is_read_day_first():
    own = '<time datetime="05.11.2026">5 ноября 2026</time>'

    assert _day(_page_with_neighbour_cards(own)) == "2026-11-05"


@pytest.mark.parametrize(("text", "expected"), [
    ("11/24/2026, 10/13/2026, 11/05/2026", True),  # две разные однозначные, месяц первым
    ("24/08/2026, 13/08/2026, 05/08/2026", False),  # две разные однозначные, день первым
    ("11/24/2026, 11/05/2026", None),  # одна однозначная: мало
    ("11/24/2026, 11/24/2026", None),  # одна и та же дата дважды
    ("11/24/2026, 10/13/2026, 24/11/2026", None),  # однозначные спорят
    ("11/05/2026, 10/06/2026", None),  # однозначных нет
    ("", None),
])
def test_page_order_needs_two_unambiguous_dates_and_no_contrary_one(text, expected):
    assert dates.slash_month_first(text) is expected


def test_page_order_ignores_dates_in_scripts():
    page = normalize.parse_html(b"<html><body><script>var a = '11/24/2026', b = '10/13/2026';</script>"
                                b"<p>Published 05/08/2026</p></body></html>")

    assert dates.page_month_first(page) is None


def _card(slug: str, when: str) -> str:
    return (f'<div class="card"><a href="/news/{slug}"><p>Contractor completes the {slug} project offshore</p></a>'
            f'<div class="when">{when}</div></div>')


def _cards_dates(*cards: str, footer: str = "") -> dict[str, str | None]:
    return _listing_dates({}, f"<html><body><main>{''.join(cards)}</main>{footer}</body></html>".encode())


def test_listing_that_writes_month_first_reads_every_slashed_date_month_first():
    # «10/13» и «10/22» однозначно месяцем первым, значит и «11/05/2026» это 5 ноября, а не 11 мая.
    assert _cards_dates(_card("first-well", "11/05/2026"), _card("second-well", "10/13/2026"),
                        _card("third-well", "10/22/2026")) == {
        "first-well": "2026-11-05", "second-well": "2026-10-13", "third-well": "2026-10-22"}


def test_listing_that_writes_day_first_or_gives_no_clue_is_read_as_before():
    assert _cards_dates(_card("first-well", "05/08/2026"), _card("second-well", "24/08/2026")) == {
        "first-well": "2026-08-05", "second-well": "2026-08-24"}
    assert _cards_dates(_card("first-well", "11/05/2026"), _card("second-well", "10/06/2026")) == {
        "first-well": "2026-05-11", "second-well": "2026-06-10"}, "однозначных дат нет: день первым, как прежде"


def test_one_stray_american_date_does_not_turn_a_european_listing():
    footer = "<footer>Prices as of 11/24/2026</footer>"

    assert _cards_dates(_card("first-well", "05/08/2026"), _card("second-well", "04/08/2026"), footer=footer) == {
        "first-well": "2026-08-05", "second-well": "2026-08-04"}


def test_date_selector_reads_a_slashed_date_in_the_order_of_its_listing():
    # Лента пишет днём первым («24/08», «13/08»): и голая «05/08/2026» в селекторе даты это 5 августа, а не 8 мая.
    body = _selector_listing(("first-well", "05/08/2026"), ("second-well", "24/08/2026"), ("third-well", "13/08/2026"))

    assert _listing_dates(SELECTORS, body) == {
        "first-well": "2026-08-05", "second-well": "2026-08-24", "third-well": "2026-08-13"}


def _article(own: str, others: str) -> bytes:
    return (f"<html><body><h1>Beyond the straits: new routes for crude</h1>{own}<p>Shipping through the region has "
            f"changed as operators look for alternative routes.</p><footer>{others}</footer></body></html>").encode()


def test_article_page_reads_its_own_slashed_date_in_the_page_order():
    american = _article("<time>11/05/2026</time>", "Updated 11/24/2026, archive from 10/13/2026")
    european = _article('<time datetime="05/08/2026">05/08/2026</time>', "Updated 24/08/2026, archive from 13/08/2026")

    assert (_day(american), _day(european)) == ("2026-11-05", "2026-08-05")
