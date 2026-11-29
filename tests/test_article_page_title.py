"""Заголовок статьи без имени сайта и раздела, которые сайт пристёгивает к og:title.

Страницы синтетические: настоящий HTML сайтов в репо не кладём."""

from oiltech_digest.ingestion.article_page import parse_article_page

TITLE = "Contractor delivers first gas from the offshore development in Malaysia"
BODY = "".join(f"<p>{text}</p>" for text in (
    "The contractor delivered first gas from the offshore development three months ahead of the plan.",
    "The field will reach its plateau next year, and the gas goes to the onshore plant through a new pipeline.",
    "Engineers reused the existing platform and cut the cost of the development by a quarter.",
))


def _title(og: str = "", h1: str = "", page_title: str = "", card: str = "") -> str:
    meta = f'<meta property="og:title" content="{og}">' if og else ""
    heading = f"<h1>{h1}</h1>" if h1 else ""
    page = f"<html><head><title>{page_title}</title>{meta}</head><body>{heading}<article>{BODY}</article></body></html>"
    return parse_article_page(page.encode(), card)[0]


def test_site_name_after_the_title_is_dropped_by_the_heading():
    assert _title(og=f"{TITLE} | Shell Global", h1=TITLE) == TITLE
    assert _title(og=f"{TITLE} : 2026 News Releases | Organization for Energy Security", h1=TITLE) == TITLE
    assert _title(og=f"Partners Consulting - {TITLE}", h1=TITLE) == TITLE


def test_section_before_the_title_is_dropped_by_the_card_title():
    # h1 тут название раздела: заголовок есть только в карточке ленты.
    og = f"Пресс-центр : Пресс-релизы и мероприятия | {TITLE}"

    assert _title(og=og, h1="Пресс-релизы и мероприятия", card=TITLE) == TITLE


def test_longer_part_wins_when_the_heading_is_the_section():
    og = f"Пресс-релизы и мероприятия компании | {TITLE}"

    assert _title(og=og, h1="Пресс-релизы и мероприятия компании", card=TITLE) == TITLE


def test_og_title_that_is_only_the_site_name_gives_way_to_the_heading():
    assert _title(og="Operator", h1=TITLE, page_title=f"{TITLE} | Operator") == TITLE
    assert _title(og="Holding Company - official website", h1=TITLE, page_title=TITLE) == TITLE


def test_og_title_without_site_name_stays():
    assert _title(og=TITLE, h1=TITLE) == TITLE
    # Дефис внутри слова и двоеточие без пробела перед ним не разделители: og:title остаётся целым.
    hyphenated = "Contractor delivers first gas from the Rosmari-Marjoram development"
    assert _title(og=hyphenated, h1="Contractor delivers first gas from the Rosmari") == hyphenated
    colon = "Operator plc: Third quarter 2026 results and dividend announcement"
    assert _title(og=f"{colon} | Operator", h1=colon) == colon


def test_short_heading_does_not_cut_the_og_title():
    og = "Press Releases | Contractor delivers first gas"

    assert _title(og=og, h1="Press Releases") == og
