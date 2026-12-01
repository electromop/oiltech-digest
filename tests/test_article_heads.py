"""Начало текста статьи без обвязки страницы: меню, шапка, колонка, контакты для прессы (article_heads).

Страницы синтетические, по вёрстке сайтов, у которых сторож вёрстки 01.12 нашёл одно начало текста у разных статей:
настоящий HTML сайтов в репо не кладём."""

from oiltech_digest.ingestion import article_fetcher, article_heads, normalize

BODY = (
    "The operator completed a pilot of the new completion system on three wells and confirmed the expected rates.",
    "Engineers compared the results with the previous equipment and reported a quarter less downtime per well.",
    "The next stage is planned for the spring, when the contractor will deliver two more sets to the field.",
)
MENU = ("Products and Services", "Unconventional Completion Technology", "Dissolvable Plugs and Collets",
        "Intelligent Pressure Control", "Drilling Solutions and Services", "About the Company and Careers")


def _paragraphs(*items: str) -> str:
    return "".join(f"<p>{item}</p>" for item in items)


def _menu(*items: str) -> str:
    return "<ul>" + "".join(f'<li><h3><a href="/section/{i}">{item}</a></h3></li>' for i, item in enumerate(items)) + "</ul>"


def _text(page: str, title: str = "") -> str:
    return article_fetcher.extract_main_text(page, title=title)


def _assert_body_first(text: str) -> None:
    assert text.startswith(BODY[0]), text[:200]
    assert all(item in text for item in BODY)
    assert not any(item in text for item in MENU)


def test_menu_in_a_header_div_is_dropped_when_the_page_has_no_article_block():
    # Vertechs: ни одного блока статьи по классу, в текст шла вся страница с меню продуктов первым.
    page = (f'<html><body><div class="header"><div class="naver">{_menu(*MENU)}</div></div>'
            f'<div class="newsdel"><div class="uiths"><h1>Delivered for offshore operations</h1></div>'
            f'<div class="txt">{_paragraphs(*BODY)}</div></div>'
            f'<div class="footer">{_menu(*MENU)}</div></body></html>')

    _assert_body_first(_text(page))


def test_article_inside_a_misparsed_header_is_kept():
    # Sinopec: второй <body> посреди страницы, и разбор кладёт <main> со статьёй внутрь <header>.
    page = (f'<html><body><header><div class="header"><div class="nav"><div class="menu">{_menu(*MENU)}</div></div>'
            f'</div><main><body><div class="portal-article-view card-article">{_paragraphs(*BODY)}</div></body>'
            f'</main><footer><p>Address of the company headquarters, phone and e-mail of the press office.</p>'
            f'</footer></header></body></html>')

    _assert_body_first(_text(page))


def test_inner_article_block_wins_over_a_wrapper_with_a_burger_menu():
    # Новатэк: побеждала обёртка wrapper-content, а в ней меню #header первым.
    burger = "".join(f"<li>{item} <ul><li><a href='/x/{i}'>{item} and more of the section</a></li></ul></li>"
                     for i, item in enumerate(MENU))
    page = (f'<html><body><div class="wrapper-content"><div id="header"><ul class="nav-burg">{burger}</ul></div>'
            f'<div class="cont"><div class="contentcolumn"><div class="text">{_paragraphs(*BODY)}</div></div>'
            f'<div class="sidebar"><ul><li><a href="/a">Press releases and events</a></li></ul></div></div>'
            f'</div></body></html>')

    _assert_body_first(_text(page))


def test_topbar_header_and_sidebar_of_a_portal_are_dropped_and_teasers_after_the_article_stay_out():
    # Automation.com: верхняя полоса с описанием общества, шапка тем и колонка с рекламным текстом стояли перед
    # статьёй, а после неё карточки соседних статей с аннотациями.
    teaser = "Article discusses some of the options available for integrating automation systems in old plants."
    page = (
        '<html><body><section id="content" class="isa-root">'
        '<div class="isa-topbar"><p>The society provides technical resources and standards to help automation '
        'professionals advance their careers and the field.</p></div>'
        f'<div class="isa-header">{_menu(*MENU)}</div>'
        '<div class="isa-sidebar"><p>We attract over a hundred thousand unique automation professionals monthly, '
        'making us the premier online destination.</p></div>'
        '<div class="isa-content-wrap"><h1>Pilot of the new completion system</h1>'
        f'<div class="isa-article-content">{_paragraphs(*BODY)}</div>'
        f'<div class="isa-article-card"><a href="/article/other">Other article title</a>'
        f'<div class="isa-article-card__summary">{teaser}</div></div>'
        '</div></section></body></html>')

    text = _text(page, "Pilot of the new completion system")

    _assert_body_first(text)
    assert teaser not in text and "professionals" not in text


def test_text_block_without_a_candidate_class_replaces_a_menu_that_won_as_content():
    # AOGR: после смены вёрстки лучшим кандидатом стал блок меню с классом content, а статья в блоке wysiwyg.
    page = (f'<html><body><div class="grey_box_content">{_menu(*MENU)}</div>'
            f'<div id="mainbody"><div class="mainbody_wrapper"><h2>Pilot of the new completion system</h2>'
            f'<div class="wysiwyg">{_paragraphs(*BODY, *BODY)}</div></div></div></body></html>')

    text = _text(page, "Pilot of the new completion system completes")

    assert text.startswith(BODY[0]) and not any(item in text for item in MENU)


def test_press_contacts_at_the_start_of_a_release_are_cut():
    # Wood Mackenzie: перед каждым релизом четыре строки контактов, у всех статей одно начало.
    contacts = "".join(f"<p>{name} {name.split()[0].lower()}@example.com +1 630 881 68{i}5</p>"
                       for i, name in enumerate(("Mark Example", "Hla Sample", "Chris Person", "Angela Name")))
    page = (f'<html><body><main id="content"><article><div class="wrap">{contacts}</div>'
            f'<div><div id="copy"><div class="editor">{_paragraphs(*BODY)}</div></div></div></article></main>'
            f'</body></html>')

    text = _text(page)

    assert text.startswith(BODY[0]) and "@example.com" not in text


def test_body_on_line_breaks_wins_over_main_with_breadcrumbs_title_and_neighbour_cards():
    # Росатом: тело статьи строками через <br>, без единого абзаца; побеждал <main> с хлебными крошками, заголовком
    # дважды, датой и карточками свежих новостей.
    cards = "".join(f'<a href="/news/{i}" class="card"><time datetime="">2{i} ноября 2026</time>'
                    f'<div>Соседняя новость номер {i} о другом событии отрасли</div></a>' for i in range(3))
    body = "<br><br>".join(
        ("17 ноября 2026 года была осуществлена синхронизация энергоблока с национальной энергосистемой страны.",
         "Реакторная установка достигла сорока процентов мощности, мощность генератора составила 370 МВт.",
         "В середине октября энергоблок был выведен на минимально контролируемый уровень мощности."))
    page = (f'<html><body><main class="service-layout"><div class="top-menu"><ul class="bread-crumbs">'
            f'<li><a href="/">Главная</a></li><li><a href="/news/">Новости</a></li></ul>'
            f'<div class="tag">Новость</div><h1>Состоялся энергопуск блока № 1 (Бангладеш)</h1>'
            f'<span class="date">18.11.2026</span><a href="/news/">Назад в каталог</a></div>'
            f'<section><article class="service-layout__content"><div class="detail-content">{body}</div></article>'
            f'<div class="widget-contents">{cards}</div></section></main></body></html>')

    text = _text(page, "Состоялся энергопуск блока № 1 (Бангладеш)")

    assert text.startswith("17 ноября 2026 года была осуществлена"), text[:200]
    assert "Главная" not in text and "Соседняя новость" not in text


def test_inner_article_block_wins_over_a_wrapper_whose_chrome_has_no_mark():
    # Обёртка выигрывает по очкам: в ней ссылки разделов, заголовок, подпись и дата без меток класса и карточки соседних
    # новостей. Весь связный текст во вложенном блоке статьи: он и берётся.
    cards = "".join(f'<a href="/news/{i}"><div>Соседняя новость номер {i} о другом событии в отрасли</div></a>'
                    for i in range(10))
    body = "<br><br>".join(BODY)
    page = (f'<html><body><main class="layout"><div class="slide"><a href="/">Main page of the site</a> '
            f'<a href="/press/">Press center and news</a><div class="tag">News item</div>'
            f'<h1>Pilot of the new completion system</h1><span>18.11.2026</span>'
            f'<a href="/press/">Back to the catalogue of news</a></div>'
            f'<section><article class="article-content"><div class="detail">{body}</div></article>'
            f'<div class="cards">{cards}</div></section></main></body></html>')

    text = _text(page, "Pilot of the new completion system")

    _assert_body_first(text)
    assert "Back to the catalogue" not in text and "Соседняя новость" not in text


def test_article_header_with_a_lead_is_not_dropped():
    lead = "The operator reported the first results of the pilot today and confirmed the plan for the next year."
    page = (f'<html><body><div class="article"><div class="post-header"><h2>Pilot results</h2><p>{lead}</p></div>'
            f'<div class="post-body">{_paragraphs(*BODY)}</div></div></body></html>')

    text = _text(page)

    assert text.startswith(lead) and all(item in text for item in BODY)


def test_lead_before_the_inner_block_keeps_the_wrapper():
    # Обёртка выигрывает по очкам (лид и тело), а вложенный блок тела без лида: правило вложенного блока не уносит лид.
    lead = "The operator reported the first results of the pilot today and confirmed the plan for the next year."
    page = (f'<html><body><div class="article-wrap"><p class="lead">{lead}</p>'
            f'<div class="article-body">{_paragraphs(*BODY)}</div></div></body></html>')

    text = _text(page)

    assert text.startswith(lead) and all(item in text for item in BODY)


def test_lead_in_inline_formatting_before_the_inner_block_keeps_the_wrapper():
    # Тело строками без абзацев, обёртка выигрывает по очкам; лид перед блоком статьи целиком в <strong>: это связный
    # текст обёртки, и правило вложенного блока его не уносит.
    lead = "The operator reported the first results of the pilot today and confirmed the plan for the next year."
    cards = "".join(f'<a href="/news/{i}"><div>Соседняя новость номер {i} о другом событии в отрасли</div></a>'
                    for i in range(10))
    page = (f'<html><body><main class="layout"><div class="intro"><strong>{lead}</strong></div>'
            f'<article class="article-content"><div class="detail">{"<br><br>".join(BODY)}</div></article>'
            f'<div class="cards">{cards}</div></main></body></html>')

    text = _text(page)

    assert lead in text and all(item in text for item in BODY)


def test_subheading_sentence_before_the_body_block_keeps_the_wrapper():
    # JPT: под заголовком h2 с выжимкой статьи, законченным предложением; это начало текста, а не обвязка.
    deck = "Buyers are looking for extra shale inventory and added another $18 billion in purchases in October alone."
    page = (f'<html><body><article class="ArticlePage-mainContent"><div class="ArticlePage-breadcrumbs">'
            f'<a href="/topic/business">Business and economics</a></div><h1>Activity accelerates in the third quarter</h1>'
            f'<h2 class="ArticlePage-subHeadline">{deck}</h2><div class="ArticlePage-byline">November 11, 2026</div>'
            f'<div class="ArticlePage-articleBody">{_paragraphs(*BODY)}</div></article></body></html>')

    text = _text(page, "Activity accelerates in the third quarter")

    assert text.startswith(deck) and all(item in text for item in BODY)


def test_link_with_a_nav_class_inside_a_sentence_stays_in_the_text():
    # BP: ссылка посреди предложения с классом ui-text-nav-link; правило обвязки про блоки, а не про ссылки в тексте.
    sentence = ('<p>The report can be obtained from the regulator by calling the office or on its website at '
                '<a class="ui-text-nav-link" href="https://www.regulator.example/">www.regulator.example</a>.</p>')
    page = f'<html><body><article>{_paragraphs(*BODY)}{sentence}</article></body></html>'

    assert "on its website at www.regulator.example." in _text(page)


def test_page_wrapper_marked_as_a_layout_setting_is_not_chrome():
    page = (f'<html><body><div class="has-sidebar with-header"><div class="content">{_paragraphs(*BODY)}</div>'
            f'</div></body></html>')

    _assert_body_first(_text(page))


def test_contacts_are_cut_only_as_whole_lines_without_sentences():
    text = "\n\n".join(("Media: press@example.com +7 495 123 4567", *BODY))
    prose_first = "\n\n".join(("Write to press@example.com. The operator confirmed the plan.", *BODY))
    short = "press@example.com +7 495 123 4567\n\nShort note."

    assert article_heads.cut_leading_contacts(text) == "\n\n".join(BODY)
    assert article_heads.cut_leading_contacts(prose_first) == prose_first
    assert article_heads.cut_leading_contacts(short) == short, "от текста осталось бы меньше порога статьи"


def test_own_article_block_returns_the_heading_even_when_the_article_is_alone():
    doc = normalize.parse_html(f"<html><body><h1>Pilot of the new completion system</h1>{_paragraphs(*BODY)}"
                               f"</body></html>")

    block, heading = article_heads.own_article_block(doc, "Pilot of the new completion system")

    assert block is None and heading is not None and heading.tag == "h1"
