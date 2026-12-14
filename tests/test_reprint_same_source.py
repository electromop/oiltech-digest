"""Сверка перепечаток и копии одного издания: издание выкладывает ту же новость второй раз под новым адресом с почти
тем же заголовком (World Oil, 14.12: bp и Serica Energy). Такая пара идёт к судье; серия того же издания (сводка дня,
заголовки отличаются только числами) и просто похожие заголовки одного издания нет."""

from oiltech_digest.processing import reprints
from tests.test_signal_unified_store import _article, _process, user  # noqa: F401: фикстура


def _pairs():
    return {(row["a_id"], row["b_id"]) for row in reprints.find_candidates(days=14)}


def test_same_news_republished_by_one_publication_goes_to_the_judge(user):
    first = _article(91, title="bp agrees to sell North Sea business to Serica Energy for up to $3.6 billion",
                     source="World Oil")
    again = _article(92, title="bp to sell North Sea business to Serica Energy for up to $3.6 billion",
                     source="World Oil")
    for article in (first, again):
        _process(article, title_ru="bp продаст бизнес в Северном море компании Serica Energy")

    assert _pairs() == {(first, again)}


def test_daily_digest_of_one_publication_is_not_a_reprint(user):
    monday = _article(93, title="Главные новости нефтесервиса за 4 декабря", source="Нефтегаз")
    tuesday = _article(94, title="Главные новости нефтесервиса за 7 декабря", source="Нефтегаз")
    for article in (monday, tuesday):
        _process(article, title_ru="Главные новости нефтесервиса")
    # Прод 14.12: сводки разных дней с днём недели словом сходятся на 0,6.
    wednesday = _article(98, title="Главные новости среда: топ-10 от Нефтегаз.РУ", source="Нефтегаз")
    thursday = _article(99, title="Главные новости четверга: топ-10 от Нефтегаз.РУ", source="Нефтегаз")
    _process(wednesday, title_ru="Главные новости среды: топ-10 от Нефтегаз.РУ")
    _process(thursday, title_ru="Главные новости четверга: топ-10 от Нефтегаз.РУ")

    assert _pairs() == set()


def test_merely_similar_titles_of_one_publication_are_not_a_reprint(user):
    """Порог у копий одного издания выше, чем у разных изданий: две разные сделки одной компании за неделю."""
    other_title = "Halliburton wins completion contract offshore Brazil from Petrobras"
    deal = _article(95, title="Halliburton wins drilling contract offshore Norway from Equinor", source="World Oil")
    other = _article(96, title=other_title, source="World Oil")
    elsewhere = _article(97, title=other_title, source="Upstream")
    _process(deal, title_ru="Halliburton получила контракт на бурение у Норвегии от Equinor")
    for article in (other, elsewhere):
        _process(article, title_ru="Halliburton получила контракт на заканчивание у Бразилии от Petrobras")

    pairs = _pairs()
    assert (deal, other) not in pairs
    # Те же заголовки в разных изданиях: обычный порог пару пропускает.
    assert (deal, elsewhere) in pairs
