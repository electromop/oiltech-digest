"""Заголовок статьи без имени сайта и раздела, которые сайт пристёгивает к og:title.

Страницы синтетические: настоящий HTML сайтов в репо не кладём."""

from oiltech_digest.ingestion import article_page, normalize
from oiltech_digest.ingestion.article_page import parse_article_page

TITLE = "Contractor delivers first gas from the offshore development in Malaysia"
SECTION = "Пресс-релизы и мероприятия"
BODY = "".join(f"<p>{text}</p>" for text in (
    "The contractor delivered first gas from the offshore development three months ahead of the plan.",
    "The field will reach its plateau next year, and the gas goes to the onshore plant through a new pipeline.",
    "Engineers reused the existing platform and cut the cost of the development by a quarter.",
))


def _title(og: str = "", h1: str = "", page_title: str = "", card: str = "", headings: str = "") -> str:
    meta = f'<meta property="og:title" content="{og}">' if og else ""
    heading = f"<h1>{h1}</h1>" if h1 else ""
    page = (f"<html><head><title>{page_title}</title>{meta}</head><body>{heading}{headings}<article>{BODY}</article>"
            "</body></html>")
    return parse_article_page(page.encode(), card)[0]


def test_site_name_after_the_title_is_dropped_by_the_heading():
    assert _title(og=f"{TITLE} | Operator Global", h1=TITLE) == TITLE
    assert _title(og=f"Partners Consulting - {TITLE}", h1=TITLE) == TITLE


def test_long_site_name_goes_with_its_section():
    # Имя сайта длиннее заголовка: длинным может быть только крайний кусок рамки.
    og = f"{TITLE} : 2026 News Releases | National Organization for Metals, Energy and Mineral Resources Security"

    assert _title(og=og, h1=TITLE) == TITLE


def test_section_before_the_title_is_dropped_by_the_card_title():
    # h1 тут название раздела: заголовок есть только в карточке ленты.
    og = f"Пресс-центр : {SECTION} | {TITLE}"

    assert _title(og=og, h1=SECTION, card=TITLE) == TITLE


def test_longer_part_wins_when_the_heading_is_the_section():
    assert _title(og=f"{SECTION} | {TITLE}", h1=SECTION, card=TITLE) == TITLE


def test_section_heading_does_not_take_the_place_of_a_longer_title():
    # Карточки нет (ручной импорт, радар), h1 это раздел: og:title с заголовком остаётся.
    og = f"{SECTION} | {TITLE}"

    assert _title(og=og, h1=SECTION) == og


def test_subtitle_longer_than_the_heading_stays():
    og = "Robotics and AI Integration - Robots, quadrupeds and cobots connected to your maintenance system | Vendor"

    assert _title(og=og, h1="Robotics and AI Integration") == og


def test_og_title_that_is_only_the_site_name_gives_way_to_the_heading():
    assert _title(og="Operator", h1=TITLE, page_title=f"{TITLE} | Operator") == TITLE
    assert _title(og="Holding Company - official website", h1=TITLE, page_title=TITLE) == TITLE


def test_longer_og_title_stays_when_the_heading_is_the_page_title():
    og = f"{TITLE}, and the partners plan two more wells next year"

    assert _title(og=og, h1="Новости и пресс-релизы компании", page_title="Новости и пресс-релизы компании") == og


def test_og_title_without_site_name_stays():
    assert _title(og=TITLE, h1=TITLE) == TITLE
    # Дефис внутри слова и двоеточие без пробела перед ним не разделители: og:title остаётся целым.
    hyphenated = "Contractor delivers first gas from the Alder-Birch development"
    assert _title(og=hyphenated, h1="Contractor delivers first gas from the Alder") == hyphenated
    colon = "Operator plc: Third quarter 2026 results and dividend announcement"
    assert _title(og=f"{colon} | Operator", h1=colon) == colon


def test_short_heading_does_not_cut_the_og_title():
    og = "Press Releases | Contractor delivers first gas"

    assert _title(og=og, h1="Press Releases") == og


def test_section_name_in_og_title_gives_way_to_the_heading_under_it():
    # og:title и h2 это название раздела, h1 нет, год отдельным h3: заголовок релиза в следующем h3.
    headings = "<h2>Press Releases</h2><h3>2026</h3><h3>Ministers reaffirm their commitment to market stability</h3>"

    assert _title(og="Press Releases", headings=headings) == "Ministers reaffirm their commitment to market stability"
    # Заголовок под разделом главнее карточки ленты; карточка нужна, когда под разделом годного заголовка нет.
    assert _title(og="Press Releases", headings=headings, card=TITLE) == "Ministers reaffirm their commitment to market stability"
    assert _title(og="Press Releases", headings="<h2>Press Releases</h2><h3>2026</h3>", card=TITLE) == TITLE


def test_section_rule_stays_silent_with_a_heading_a_real_og_title_or_a_later_section():
    def silent(og: str, h1: str, headings: str) -> bool:
        doc = normalize.parse_html(f"<html><body>{headings}</body></html>")
        return article_page._instead_of_section(doc, og, h1, card_title=TITLE) == ""

    assert silent("Press Releases", "Ministers meet in Vienna", f"<h2>Press Releases</h2><h3>{TITLE}</h3>")
    assert silent("Ministerial meeting in Vienna today", "", f"<h2>Ministerial meeting in Vienna today</h2><h3>{TITLE}</h3>")
    # Название раздела не первым заголовком: под ним может быть соседняя новость, а не заголовок этой статьи.
    assert silent("Итоги года", "", f"<h3>{TITLE}</h3><h2>Итоги года</h2><h3>Соседняя новость о буровой установке</h3>")


def _page_with(heading_html: str, menu: str = "") -> bytes:
    return (f"<html><head><title>2026 Company site</title></head><body>{menu}{heading_html}<article>{BODY}"
            "</article></body></html>").encode()


def test_first_h1_of_every_parent_is_not_glued_into_the_title():
    # CNOOC: `//h1[1]` это первый h1 у каждого родителя; к разделу над релизом приклеивались два h1 подвала, и у всех
    # релизов был заголовок «Press Releases Quick Links Address». Годный h1 страницы берётся один, первым.
    page = _page_with(f'<div><h1>{TITLE}</h1></div><div class="foot"><h1>Quick Links</h1></div><div><h1>Address</h1>'
                      '</div>')

    assert parse_article_page(page, "")[0] == TITLE


def test_short_h1_repeating_a_menu_link_is_a_section_and_the_card_title_wins():
    # CNOOC: h1 «Press Releases» это раздел, он же пункт меню слева; заголовок релиза только в карточке ленты.
    menu = '<ul class="left-menu"><li><a href="../../">Press Releases</a></li><li><a href="../news/">News</a></li></ul>'
    page = _page_with('<div><h1>Press Releases</h1></div><div class="foot"><h1>Quick Links</h1></div>', menu)

    assert parse_article_page(page, TITLE)[0] == TITLE


def test_short_h1_that_is_not_a_menu_link_stays_the_title():
    page = _page_with("<h1>Q3 2026 results</h1>")

    assert parse_article_page(page, TITLE)[0] == "Q3 2026 results"


def test_site_logo_in_h1_is_not_the_title():
    # Тема сайта держит имя сайта в <h1 class="site-title"><a href="/">…</a></h1> перед h1 статьи.
    site = "Oil and Gas Technology Review"
    page = (f"<html><head><title>{TITLE} | {site}</title></head><body><header><h1 class=\"site-title\">"
            f"<a href=\"/\">{site}</a></h1></header><div class=\"post\"><h1>{TITLE}</h1>{BODY}</div></body></html>").encode()

    assert parse_article_page(page, "")[0] == TITLE


def test_section_h1_inside_og_title_gives_way_to_the_title_under_it():
    # Новатэк: og:title «Пресс-центр : <раздел> | <заголовок>», h1 это раздел (пункт меню), заголовок в h2 под ним. Без
    # подписи карточки (починка, ручной импорт) и с подписью, в которой уже стоит раздел, заголовок без раздела.
    og = f"Пресс-центр : {SECTION} | {TITLE}"
    page = (f'<html><head><title>ПАО Компания {og}</title><meta property="og:title" content="{og}"></head><body>'
            f'<ul class="menu"><li><a href="/ru/press/releases/">{SECTION}</a></li></ul><h1>{SECTION}</h1>'
            f'<h2>{TITLE}</h2><article>{BODY}</article></body></html>').encode()

    assert [parse_article_page(page, card)[0] for card in ("", og)] == [TITLE, TITLE]


def test_h1_that_is_not_a_menu_item_is_not_taken_for_a_section():
    # h1 без пункта меню с тем же текстом разделом не считается: og:title с рамкой остаётся, как без правила.
    og = f"Пресс-центр : {SECTION} | {TITLE}"
    page = (f'<html><head><meta property="og:title" content="{og}"></head><body><h1>{SECTION}</h1><h2>{TITLE}</h2>'
            f'<article>{BODY}</article></body></html>').encode()

    assert parse_article_page(page, "")[0] == og


def test_title_h1_repeated_by_a_crumb_keeps_its_og_title_before_a_longer_company_name():
    # «<заголовок> | <длинное имя компании>»: h1 с заголовком повторяет последнюю ссылку навигации, первый h2 после него
    # это имя компании в подвале. Раздел крайним куском рамки не годится: имя компании заголовком не становится.
    title, company = "Third quarter results 2026", "Offshore Contractor Holding Group ASA"
    og = f"{title} | {company}"
    page = (f'<html><head><meta property="og:title" content="{og}"></head><body><ul class="crumbs">'
            f'<li><a href="/news/">News</a></li><li><a href="/news/q3/">{title}</a></li></ul><h1>{title}</h1>'
            f'<article>{BODY}</article><footer><h2>{company}</h2></footer></body></html>').encode()

    assert parse_article_page(page, "")[0] == og


def test_h1_in_a_hidden_block_is_not_the_title():
    # Anton Oilfield Services: в скрытом окне «сайты группы» на каждой странице h1 с именем группы, заголовок статьи в
    # h4; заголовком идёт подпись карточки ленты.
    page = ('<html><body><div class="websites-container" style="display: none"><h1>Directory of the group websites'
            '</h1><a href="https://a.example/">Inspection services</a></div>'
            f'<div class="list"><h4 class="h">{TITLE}</h4>{BODY}</div></body></html>').encode()

    assert parse_article_page(page, TITLE)[0] == TITLE


def test_h1_in_a_hidden_wrapper_of_the_whole_page_stays_the_title():
    # Страницу целиком прячут до загрузки скрипта: скрытый блок с <article> внутри не окно, его h1 это заголовок.
    page = f'<html><body><div id="app" style="display: none"><h1>{TITLE}</h1><article>{BODY}</article></div></body></html>'

    assert parse_article_page(page.encode(), "Card caption of the news item in the feed")[0] == TITLE


def test_h1_in_a_block_with_the_hidden_attribute_stays_the_title():
    # Блок с атрибутом hidden открывает скрипт страницы, и в нём настоящий h1 статьи.
    page = f'<html><body><div id="page" hidden><h1>{TITLE}</h1><article>{BODY}</article></div></body></html>'.encode()

    assert parse_article_page(page, "Card caption of the news item in the feed")[0] == TITLE
