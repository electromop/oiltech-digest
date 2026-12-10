"""Дата со слешем: порядок дня и месяца по однозначным датам той же страницы, и `<time>` из карточки другой статьи не
дата самой статьи.

Повод: лента и страницы статей одного источника пишут дату месяцем первым («11/24/2026»), а разбор читал её днём первым:
«11/05/2026» становилось 11 мая, «10/13/2026» терялось. Своей даты на странице статьи нет, а сбоку блок свежих новостей
с `<time>` у каждой карточки, и статья получала дату самой свежей соседней, каждый день новую. Страницы синтетические:
настоящий HTML сайтов в репо не кладём."""

from datetime import datetime, timezone

import pytest

from oiltech_digest.ingestion import article_page, dates, normalize, request_parser

LISTING = "https://example.com/"
ARTICLE = "https://example.com/magazine/2026/november-2026/beyond-the-straits/"


@pytest.mark.parametrize(("text", "expected"), [
    ("11/24/2026, 11/05/2026", True),  # 24 на втором месте: там день, месяц первым
    ("24/08/2026, 05/08/2026", False),  # 24 на первом месте: день первым
    ("11/05/2026, 10/06/2026", False),  # однозначных нет: как прежде, день первым
    ("11/24/2026, 24/11/2026", False),  # однозначные спорят: как прежде
    ("", False),
])
def test_page_order_of_slashed_dates_comes_from_its_unambiguous_dates(text, expected):
    assert dates.slash_month_first(text) is expected


def test_page_order_ignores_dates_in_scripts():
    page = normalize.parse_html(b"<html><body><script>var updated = '11/24/2026';</script>"
                                b"<p>Published 05/08/2026</p></body></html>")

    assert dates.page_month_first(page) is False


def _card(slug: str, when: str) -> str:
    return (f'<div class="card"><a href="/news/{slug}"><p>Contractor completes the {slug} project offshore</p></a>'
            f'<div class="when">{when}</div></div>')


def _listing_dates(*cards: str) -> dict[str, str | None]:
    body = f"<html><body><main>{''.join(cards)}</main></body></html>".encode()
    return {c.url.rsplit("/", 1)[-1]: c.published_at.date().isoformat() if c.published_at else None
            for c in request_parser.extract_candidate_links({}, LISTING, body, limit=50)}


def test_listing_that_writes_month_first_reads_every_slashed_date_month_first():
    # «10/13/2026» однозначно месяцем первым, значит и «11/05/2026» это 5 ноября, а не 11 мая.
    assert _listing_dates(_card("first-well", "11/05/2026"), _card("second-well", "10/13/2026")) == {
        "first-well": "2026-11-05", "second-well": "2026-10-13"}


def test_listing_that_writes_day_first_or_gives_no_clue_is_read_as_before():
    assert _listing_dates(_card("first-well", "05/08/2026"), _card("second-well", "24/08/2026")) == {
        "first-well": "2026-08-05", "second-well": "2026-08-24"}
    assert _listing_dates(_card("first-well", "11/05/2026"), _card("second-well", "10/06/2026")) == {
        "first-well": "2026-05-11", "second-well": "2026-06-10"}, "однозначных дат нет: день первым, как прежде"


def _article_page(own: str = "", *, sidebar_when: str = "12/09/2026", list_items: bool = False) -> bytes:
    """Страница статьи с блоком свежих новостей сбоку: у каждой карточки ссылка-заголовок на свою статью и `<time>`."""
    href = "/magazine/2026/december-2026/other-story-{}/"
    if list_items:
        cards = "".join(f'<li><h3><a href="{href.format(n)}">Other pipeline story number {n} in the region</a></h3>'
                        f"<time>{sidebar_when}</time></li>" for n in range(3))
        sidebar = f"<ul>{cards}</ul>"
    else:
        sidebar = "".join(f'<section><article><a href="{href.format(n)}"><h3>Other pipeline story number {n} in the '
                          f"region</h3></a><time>{sidebar_when}</time></article></section>" for n in range(3))
    return ("<html><body><main><article><section><h1>Beyond the straits: new routes for crude</h1>"
            f"{own}</section><p>Shipping through the region has changed as operators look for alternative routes "
            "for crude cargoes and invest in new terminals.</p><p>Analysts expect the shift to last well beyond the "
            f"current crisis and to reshape trade flows.</p></article></main><aside>{sidebar}</aside></body></html>"
            ).encode()


def _page_date(page: bytes, fallback_date: datetime | None = None) -> str | None:
    published = article_page.parse_article_page(page, "", url=ARTICLE, fallback_date=fallback_date)[1]
    return published.date().isoformat() if published else None


@pytest.mark.parametrize("list_items", [False, True])
def test_time_of_a_neighbour_card_next_to_its_headline_link_is_not_the_article_date(list_items):
    page = _article_page(list_items=list_items)

    assert _page_date(page, fallback_date=datetime(2026, 11, 5, tzinfo=timezone.utc)) == "2026-11-05", \
        "своей даты нет: дата карточки ленты, а не дата соседней новости"
    assert _page_date(page) is None


def test_own_time_next_to_the_title_still_counts_and_is_read_in_the_page_order():
    assert _page_date(_article_page("<time>11/05/2026</time>", sidebar_when="11/24/2026")) == "2026-11-05"
    assert _page_date(_article_page("<time>05/08/2026</time>", sidebar_when="24/08/2026")) == "2026-08-05"


def test_short_article_with_a_link_in_its_text_keeps_its_own_time():
    # Короткая заметка в <article> без <h1> со ссылкой в тексте: ссылка не заголовок, карточкой это не считается.
    page = (b'<html><body><h1>Field trial results announced</h1><article><time datetime="2026-11-18">18.11.2026</time>'
            b'<p>The operator published trial results, see <a href="/news/press-release-full-text">the full press '
            b"release text on the site</a>.</p></article></body></html>")

    assert _page_date(page) == "2026-11-18"
