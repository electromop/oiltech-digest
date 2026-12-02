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
        f'<div class="isa-article-content">{_paragraphs(*BODY, *BODY, *BODY)}</div>'
        f'<div class="isa-article-card"><a href="/article/other">Other article title</a>'
        f'<p class="isa-article-card__summary">{teaser}</p></div>'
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
    sentence = "\n\n".join(("Registration for the drilling forum is open until 15 December at events@forum.org.", *BODY))
    hotline = "\n\n".join(("Горячая линия +7 800 555-35-35 заработала для клиентов сети АЗС в Московском регионе",
                           *BODY))
    short = "press@example.com +7 495 123 4567\n\nShort note."

    assert article_heads.cut_leading_contacts(text) == "\n\n".join(BODY)
    for kept in (prose_first, sentence, hotline):
        assert article_heads.cut_leading_contacts(kept) == kept, kept[:40]
    assert article_heads.cut_leading_contacts(short) == short, "от текста осталось бы меньше порога статьи"


def test_own_article_block_returns_the_heading_even_when_the_article_is_alone():
    doc = normalize.parse_html(f"<html><body><h1>Pilot of the new completion system</h1>{_paragraphs(*BODY)}"
                               f"</body></html>")

    block, heading = article_heads.own_article_block(doc, "Pilot of the new completion system")

    assert block is None and heading is not None and heading.tag == "h1"


# ---- Находки ревью: страницы, где правила могли бы испортить статью ----

SCRIPT = "<script>" + "window.dataLayer=window.dataLayer||[];" * 40 + "gtag('config','G-1')</script>"
NEXT_DATA = ('<script id="__NEXT_DATA__" type="application/json">{"props": {"pageProps": {"body": "'
             + " ".join(BODY) * 3 + '"}}}</script>')


def test_script_text_is_not_article_text_and_does_not_unprotect_the_article_wrapper():
    # Статья в блоке с меткой колонки (две колонки вёрстки), h1 над ним, на странице счётчик или данные для скрипта:
    # текст скриптов не текст статьи, и обёртка статьи не выбрасывается как обвязка.
    for script in (SCRIPT, NEXT_DATA):
        page = (f'<html><head>{script}</head><body><ul><li><a href="/p">Products</a></li></ul>'
                f'<div class="page-title"><h1>Pilot of the new completion system</h1></div>'
                f'<div class="layout-sidebar-right"><div class="col-text">{_paragraphs(*BODY)}</div>'
                '<div class="col-right"><a href="/e">Events</a></div></div></body></html>')

        _assert_body_first(_text(page, "Pilot of the new completion system"))


def test_header_menu_with_an_inline_script_is_still_dropped():
    page = (f'<html><body><div class="header">{SCRIPT}{_menu(*MENU)}</div>'
            f'<div class="newsdel"><div class="txt">{_paragraphs(*BODY)}</div></div></body></html>')

    _assert_body_first(_text(page))


def test_short_news_and_list_release_keep_their_own_text_over_a_longer_foreign_block():
    # Новость из одного предложения и релиз списком: текст без границ предложений, но это не меню, и справка о компании
    # или аннотации соседних новостей их не подменяют.
    title = "Operator raised gas output in October by five percent"
    news = ("Operator raised gas output in October by five percent year on year to 7.1 billion cubic metres, according "
            "to the monthly operating report of the company.")
    about = ("Operator is one of the largest independent producers of gas in the country. Its gas output in October "
             "and in the year rose on new fields in the north. The company also runs a liquefaction plant and a "
             "fleet of carriers. Its shares trade on the main exchange of the country. The output of gas is sold "
             "under long contracts to the largest buyers in the region and abroad. The company plans to raise "
             "output again next year as two more fields in the north come on stream.")
    page = (f'<html><body><h1>{title}</h1><div class="article-content"><p>{news}</p></div>'
            f'<div class="company-info"><p>{about}</p></div></body></html>')
    figures = "".join(f"<li>Output of gas in the period number {i} reached {i} billion cubic metres</li>" for i in range(5))
    release = (f'<html><body><h1>{title}</h1><div class="article-content"><ul>{figures}</ul></div>'
               f'<div class="more-news">' + "".join(f'<p><a href="/n/{i}">Other</a> {item}</p>'
                                                     for i, item in enumerate(BODY * 2)) + '</div></body></html>')

    assert _text(page, title).startswith(news)
    assert _text(release, title).startswith("Output of gas in the period number 0")


def test_subheading_without_a_full_stop_and_a_short_lead_stay_before_the_body_block():
    title = "Pilot of the new completion system"
    dek = "Six new wells came on stream two months ahead of the schedule agreed with the regulator"
    lead = "The plant will make fuel of the fifth class."
    for intro in (f"<h2>{dek}</h2>", f'<p class="lead">{lead}</p>'):
        page = (f'<html><body><div class="article-wrap"><h1>{title}</h1>{intro}<div class="date">30.11.2026</div>'
                f'<div class="article-body">{_paragraphs(*BODY)}</div></div></body></html>')

        text = _text(page, title)

        assert (dek in text or lead in text) and all(item in text for item in BODY), intro


def test_article_body_split_by_an_ad_slot_keeps_its_last_part():
    last = "The company expects first gas from the new wells in the second quarter of next year, ahead of plan."
    page = (f'<html><body><h1>Pilot of the new completion system</h1><div class="article">'
            f'<div class="article-text">{_paragraphs(*BODY, *BODY)}</div><div class="ad-slot"></div>'
            f'<div class="article-text"><p>{last}</p></div></div></body></html>')

    assert last in _text(page, "Pilot of the new completion system")


def test_continuation_bigger_than_the_tail_share_keeps_the_wrapper():
    rest = ("The second stage of the programme covers four more wells in the southern part of the licence area.",
            "Engineers will reuse the same completion design, adjusted for the higher reservoir pressure there.")
    page = (f'<html><body><div class="article"><div class="article-body">{_paragraphs(*BODY)}</div>'
            f'<div class="second-part">{_paragraphs(*rest)}</div></div></body></html>')

    text = _text(page)

    assert all(item in text for item in (*BODY, *rest))


def test_article_wrapper_marked_as_a_column_is_kept_by_its_share_of_the_text():
    # Обёртка `content-sidebar-wrap` с телом статьи, h1 снаружи: в ней больше половины текста страницы.
    page = (f'<html><body><h1>Pilot of the new completion system</h1><div class="content-sidebar-wrap">'
            f'<div class="entry">{_paragraphs(*BODY)}</div><div class="widget"><a href="/x">Archive</a></div></div>'
            f'<div class="footer-widgets"><p>Short note about the site.</p></div></body></html>')

    _assert_body_first(_text(page, "Pilot of the new completion system"))


def test_chrome_mark_on_a_block_with_an_article_inside_does_not_drop_it():
    # Блок с меткой меню, в котором <article>: это обёртка, а не обвязка, хотя текста в нём меньше половины страницы.
    page = (f'<html><body><div class="menu-holder"><article class="teaser">{_paragraphs(BODY[0])}</article></div>'
            f'<div class="content">{_paragraphs(BODY[1], BODY[2], *BODY)}</div></body></html>')

    doc = normalize.parse_html(page)
    article_heads.drop_chrome_blocks(doc)
    assert doc.xpath("//div[@class='menu-holder']//article"), "блок с <article> не выброшен"


def test_navigation_role_is_chrome_and_the_article_heading_block_is_not():
    page = (f'<html><body><div role="navigation">{_menu(*MENU)}</div>'
            f'<div class="topbar-title"><h2>Pilot of the new completion system starts</h2></div>'
            f'<div class="content">{_paragraphs(*BODY)}</div></body></html>')
    doc = normalize.parse_html(page)
    _, heading = article_heads.own_article_block(doc, "Pilot of the new completion system starts")

    article_heads.drop_chrome_blocks(doc, heading)

    assert not doc.xpath("//*[@role='navigation']"), "навигация по роли выброшена"
    assert doc.xpath("//div[@class='topbar-title']/h2"), "блок с заголовком статьи остался"


def test_header_with_a_mega_menu_of_labelled_items_is_dropped():
    # Vertechs: в пунктах мегаменю сотни знаков подписей вне ссылок; это меню, а не шапка статьи с лидом.
    mega = "".join(f"<li><h3><a href='/s/{i}'>{item}</a></h3><div class='nls'><div class='nt3'>{item} for wells of every "
                   f"depth and pressure class used by the operators</div></div></li>" for i, item in enumerate(MENU))
    page = (f'<html><body><div class="header"><div class="naver"><ul>{mega}</ul></div></div>'
            f'<div class="newsdel"><div class="txt">{_paragraphs(*BODY)}</div></div></body></html>')

    _assert_body_first(_text(page))


def test_text_block_is_taken_when_no_candidate_wins():
    # AOGR: меню из блоков с классом content выброшено, остался блок подписки, он проигрывает по очкам: победителя нет,
    # и текст статьи берётся из блока абзацев про заголовок, а не всей страницей.
    title = "Pilot of the new completion system completes"
    page = (f'<html><body><div class="grey_box_content"><ul class="menu-list">'
            + "".join(f'<li><a href="/m/{i}">{item}</a></li>' for i, item in enumerate(MENU)) + '</ul></div>'
            f'<div id="mainbody"><h2>{title}</h2><div class="wysiwyg">{_paragraphs(*BODY, *BODY)}</div>'
            '<div class="article_subscribe"><p>For other great articles subscribe to the magazine and bookmark '
            'the site.</p></div></div></body></html>')

    assert _text(page, title).startswith(BODY[0])


def test_heading_with_a_header_class_stays_and_still_cuts_the_related_list():
    # СПбГУ: над списком соседних новостей заголовок с классом header-h3. Правило обвязки про блоки: заголовок оно не
    # трогает, иначе чистка хвостов теряет рубеж, и пункт списка шёл в конец текста статьи.
    lead = "The university presented the pilot results at the regional energy forum on Monday."
    related = "More than seven thousand delegates of universities take part in the congress of young scientists"
    page = (f'<html><body><main><div class="lead"><p>{lead}</p></div><article>{_paragraphs(*BODY)}</article>'
            f'<div class="divider-top"><h3 class="header-h3 header-h3--spacing">Related articles</h3>'
            f'<ul class="list"><li class="list__item"><a href="/news/1">{related}</a></li></ul></div></main>'
            f'</body></html>')

    text = _text(page)

    assert text.startswith(lead) and all(item in text for item in BODY), text[:200]
    assert related not in text


# Китайский текст: короткое предложение с китайской точкой это текст статьи (Sinopec), строка без точки или из семи
# иероглифов нет. Текст выдуманный.
ZH_BODY = (
    "本报讯 某研究院近日在实验室完成了一套新型钻头的耐磨试验，连续运行三百小时后磨损量低于设计指标，试验结果得到专家组认可。",
    "研究团队对比了五种材料配方，最终选用陶瓷复合涂层，并在模拟井下高温高压环境中反复验证，各项性能参数保持稳定。",
    "下一阶段，研究院计划在两个区块开展现场试用，同步收集钻速和寿命数据，为后续批量生产和推广应用提供依据。",
    "项目负责人表示，新型钻头有望缩短单井作业周期，降低更换频次，预计可为合作单位节约可观的作业成本。",
)
ZH_MENU = ("关于我们", "新闻动态", "产品与服务", "联系我们")


def _zh_page(*paragraphs: str) -> str:
    return (f'<html><body><ul class="menu">' + "".join(f'<li><a href="/m/{i}">{item}</a></li>'
                                                     for i, item in enumerate(ZH_MENU))
            + f'</ul><div class="article-content"><h1>新型钻头耐磨试验顺利完成</h1>{_paragraphs(*paragraphs)}</div>'
            '<div class="footer"><p>版权所有</p></div></body></html>')


def test_short_chinese_sentence_stays_in_the_middle_and_at_the_end_of_the_text():
    short, last = "与会专家合影留念。", "相关单位负责人参加了评审。"

    text = _text(_zh_page(ZH_BODY[0], short, *ZH_BODY[1:], last))

    assert text.split("\n\n") == [ZH_BODY[0], short, *ZH_BODY[1:], last]


def test_short_chinese_line_without_a_full_stop_or_with_seven_characters_is_not_text():
    text = _text(_zh_page(ZH_BODY[0], "强化现场管理 提升作业效率", "气氛热烈而融洽。", *ZH_BODY[1:]))

    assert text.split("\n\n") == list(ZH_BODY)


def test_short_chinese_sentence_counts_as_article_text_for_the_page_rules():
    root = normalize.parse_html(f"<div><p>{ZH_BODY[0]}</p><p>与会专家合影留念。</p></div>")

    totals = article_heads._text_totals(root, set())

    assert totals[root] == len(ZH_BODY[0]) + len("与会专家合影留念。")


# Вводка блоком без абзацев (Aker Solutions, JOGMEC): первой в тексте. Метка вводки рядом со стоп-словом, блок с
# картинкой, блок без предложения, блок внутри пункта и метка-часть слова вводкой не считаются.
LEAD = "The contractor has received a letter of award for a substantial contract with an operator in the North Sea."


def test_lead_block_without_paragraphs_opens_the_text():
    title = "Contractor receives a letter of award"
    page = ('<html><body><main class="article-page"><div class="hero-article"><ul class="breadcrumbs"><li>News</li>'
            f'</ul><h1>{title}</h1><div class="hero-article__ingress">{LEAD}</div></div>'
            f'<div class="rich-text-block">{_paragraphs(*BODY)}</div></main></body></html>')

    assert _text(page, title).split("\n\n") == [LEAD, *BODY]


def test_lead_marks_that_are_not_the_article_lead_stay_out_of_the_text():
    item = "The operator confirmed the plan for the next stage of the pilot."
    junk = {
        "lead-form__intro": "Get in touch with our experts on completion systems today.",
        "lead": '<img src="/rig.jpg" alt="">Photo: the drilling rig at the field during the pilot (archive).',
        "article__lead": "Updated on 12 November 2026 by the press office of the operator",
        "leadership": "Our leadership team guides the strategy and the growth of the company.",
    }
    page = ("<html><body><article>" + "".join(f'<div class="{mark}">{value}</div>' for mark, value in junk.items())
            + _paragraphs(*BODY) + f'<ul><li><div class="lead">{item}</div> Work starts in spring.</li></ul>'
            + "</article></body></html>")

    text = _text(page)

    assert not any(value.split(">")[-1][:30] in text for value in junk.values()), text[:300]
    assert text.count(item) == 1 and all(paragraph in text for paragraph in BODY)
