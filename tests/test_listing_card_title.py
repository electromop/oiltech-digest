"""Ссылка ленты обнимает всю карточку: раздел, заголовок, анонс и дату. Заголовком кандидата становится заголовок
карточки, а не весь её текст: у страницы статьи своего заголовка может не быть, и тогда он идёт в базу.

Страницы синтетические: настоящий HTML сайтов в репо не кладём."""

from oiltech_digest.ingestion import request_parser
from oiltech_digest.ingestion.article_page import parse_article_page

TITLE = "Drilling Contractor Wins Landmark Offshore Contract in the Gulf"
TEASER = "Abu Dhabi, November 4, 2026. The contractor signed three agreements with the operator..."
CARD = (f'<a href="/en/news/news-detail-101.htm" class="fix"><div class="img_"><img src="/u/1.jpg" alt="{TITLE}">'
        f'</div><div class="intro"><div class="tag">Group News</div><div class="tit">{TITLE}</div>'
        f'<div class="con">{TEASER}</div><div class="time">Nov 12, 2026</div></div></a>')
SOURCE = {"article_link_selector": 'a[href*="/news/news-detail-"]'}
OWN = (
    "The contractor signed three agreements with the operator covering drilling, completion and well services.",
    "The largest of them is the biggest single award in the company history and runs for five years offshore.",
    "Work starts in the first quarter, with local teams and new equipment delivered to the field next spring.",
)


def _candidates(*cards: str) -> list:
    html = f"<html><body><div class='list'>{''.join(cards)}</div></body></html>".encode()
    return request_parser.extract_candidate_links(SOURCE, "https://example.com/en/news/", html, limit=5)


def test_card_wrapping_link_takes_the_title_from_its_image_caption():
    [candidate] = _candidates(CARD)

    assert candidate.title == TITLE


def test_heading_inside_the_link_is_the_title_without_section_teaser_and_date():
    card = (f'<a href="/en/news/news-detail-102.htm"><span>Press release</span><h3>{TITLE}</h3>'
            f'<p>{TEASER}</p><time>05 Nov 2026</time></a>')

    [candidate] = _candidates(card)

    assert candidate.title == TITLE


def test_higher_heading_wins_over_a_longer_subheading():
    card = (f'<a href="/en/news/news-detail-105.htm"><h3>{TITLE}</h3>'
            f'<h4>Three agreements cover drilling, completion and well services for five years</h4></a>')

    [candidate] = _candidates(card)

    assert candidate.title == TITLE


def test_shorter_caption_does_not_cut_a_link_that_is_only_the_title():
    # Ссылка это сам заголовок, а подпись картинки короче: заголовок остаётся целым.
    card = f'<a href="/en/news/news-detail-106.htm"><img src="/u/6.jpg" alt="{TITLE[:25]}">{TITLE}</a>'

    [candidate] = _candidates(card)

    assert candidate.title == TITLE


def test_image_caption_missing_from_the_link_text_is_not_taken():
    # Подпись описывает картинку, а не новость: заголовком остаётся текст ссылки.
    card = f'<a href="/en/news/news-detail-103.htm"><img src="/u/3.jpg" alt="Offshore platform at sunset">{TITLE}</a>'

    [candidate] = _candidates(card)

    assert candidate.title == TITLE


def test_card_title_around_an_image_link_is_not_replaced_by_a_shorter_caption():
    # Ссылка-картинка: заголовок берётся из карточки вокруг неё, и обрезанная подпись картинки его не вытесняет.
    card = (f'<div class="tile"><a href="/en/news/news-detail-104.htm"><img src="/u/4.jpg" alt="{TITLE[:30]}"></a>'
            f'<h3>{TITLE}</h3></div>')

    [candidate] = _candidates(card)

    assert candidate.title == TITLE


def test_article_page_without_its_own_title_gets_the_card_title():
    # Ни og:title, ни текста в h1 (там пустой логотип): заголовок статьи идёт из карточки ленты.
    [candidate] = _candidates(CARD)
    page = (f"<html><head><title>{TITLE}-News-Group</title></head><body><h1 class='logo'></h1>"
            f"<div class='box'><div class='title'>{TITLE}</div>{''.join(f'<p>{p}</p>' for p in OWN)}</div>"
            f"</body></html>").encode()

    title, _, text = parse_article_page(page, candidate.title, url=candidate.url)

    assert title == TITLE
    assert OWN[0] in text
