"""Разбор ленты линеен по числу ссылок: ключи ссылок предка (card_of) и дата из текста родителя ссылки считаются один
раз на узел страницы, а не заново для каждой ссылки. Без этого лента из тысячи ссылок без дат разбиралась секунды, из
двадцати тысяч: десятки минут, и всё это время держала поток сбора.

Счёт вызовов и знаков, а не времени: тест не зависит от скорости машины. Страницы синтетические."""

from oiltech_digest.ingestion import normalize, request_parser

LISTING = "https://example.com/news"
LINKS = 200


def _anchor(i: int) -> str:
    return f'<a href="/news/story-{i}">Operator completes the offshore well number {i} ahead of plan</a>'


def test_each_link_address_is_parsed_once_per_ancestor(monkeypatch):
    """Карточки в `<article>` прямо в `<body>`: у ссылки без даты card_of поднимается до `<body>` со всеми ссылками."""
    page = f"<html><body>{''.join(f'<article>{_anchor(i)}</article>' for i in range(LINKS))}</body></html>".encode()
    keys = []
    real = normalize.url_key
    monkeypatch.setattr(normalize, "url_key", lambda url: keys.append(url) or real(url))

    candidates = request_parser.extract_candidate_links({}, LISTING, page, limit=LINKS)

    assert len(candidates) == LINKS
    assert len(keys) <= 4 * LINKS, f"ключей адреса {len(keys)} на {LINKS} ссылок"


def test_text_of_a_shared_parent_is_read_once(monkeypatch):
    """Ссылки прямо в общем контейнере ленты: родитель у всех один, его текст и дата из него читаются один раз."""
    page = f'<html><body><div class="news">{"".join(_anchor(i) for i in range(LINKS))}</div></body></html>'.encode()
    chars = []
    real = normalize.clean_html
    monkeypatch.setattr(normalize, "clean_html", lambda text: chars.append(len(text or "")) or real(text))

    candidates = request_parser.extract_candidate_links({}, LISTING, page, limit=LINKS)

    assert len(candidates) == LINKS
    assert sum(chars) <= 4 * len(page), f"знаков текста {sum(chars)} на страницу в {len(page)} знаков"


def test_date_selector_of_a_block_is_read_once_per_block(monkeypatch):
    """Селектор даты без селектора блока: блок это вся страница, и дата у него одна. Читается она один раз на блок, а
    не обходом всего документа на каждую ссылку."""
    cards = "".join(f"<article>{_anchor(i)}</article>" for i in range(LINKS))
    page = f"<html><body><time>01.12.2026</time>{cards}</body></html>".encode()
    selected = []
    real = request_parser._nodes_by_selector
    monkeypatch.setattr(request_parser, "_nodes_by_selector",
                        lambda node, selector: selected.append(selector) or real(node, selector))

    candidates = request_parser.extract_candidate_links({"article_date_selector": "time"}, LISTING, page, limit=LINKS)

    assert len(candidates) == LINKS and {item.published_at.date().isoformat() for item in candidates} == {"2026-12-01"}
    assert selected.count("time") == 1
