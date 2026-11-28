"""Витрины: фильтр «Способ сбора», шов 1, API на изолированной базе: каким путём пришла карточка. У сигнала ленты это
способ источника его статьи (RSS, листинг сайта, браузер, Telegram, LinkedIn), у находки поиска радара и материала
коллеги их происхождение. Публикации склеенных дублей не в счёт. Несколько значений сразу: любое из них; сводка
считает с фильтром так же, как список; чужое значение даёт 422; значения и подписи списка отдаёт
/api/signals/dictionaries.
"""

from pathlib import Path
import re

from fastapi.testclient import TestClient

from oiltech_digest import api
from oiltech_digest.db import collection_methods, repository
from tests.otbor_support import answer, article, colleague_material, decide
from tests.otbor_support import contour  # noqa: F401: фикстура
from tests.signal_card_support import api_get, feed_signal, radar_finding
from tests.signal_card_support import user  # noqa: F401: фикстура

STRATEGIES = ("rss", "request", "playwright", "telegram", "linkedin")


def _source(name, strategy):
    """Источник сбора со способом parse_strategy: статьи feed_signal(source=name) идут из него."""
    with repository.get_connection() as conn:
        conn.execute(
            "INSERT INTO sources (name, source_type, url, enabled, parse_strategy) VALUES (%s, 'Media', %s, TRUE, %s)",
            (name, f"https://{strategy}.example", strategy))
        conn.commit()


def _titles(user, showcase="business", **params):
    return sorted(card["title"] for card in api_get("/api/signals", user, showcase=showcase, **params))


def test_feed_signal_is_collected_the_way_its_article_source_is(user):
    for strategy in STRATEGIES:
        _source(f"Источник {strategy}", strategy)
        feed_signal(f"Статья {strategy}", "Текст.", source=f"Источник {strategy}")

    for strategy in STRATEGIES:
        assert _titles(user, collected_via=strategy) == [f"Статья {strategy}"]


def test_several_ways_at_once_take_any_of_them_and_the_summary_counts_the_same(user):
    for strategy in ("rss", "telegram", "linkedin"):
        _source(f"Источник {strategy}", strategy)
        feed_signal(f"Статья {strategy}", "Текст.", source=f"Источник {strategy}")

    chosen = {"showcase": "business", "collected_via": ["telegram", "rss"]}
    assert _titles(user, **chosen) == ["Статья rss", "Статья telegram"]
    summary = api_get("/api/signals/summary", user, **chosen)
    assert (summary["total"], summary["matching"]) == (3, 2)
    # Фильтр складывается с остальными, как они друг с другом.
    assert _titles(user, collected_via=["rss", "telegram"], q="telegram") == ["Статья telegram"]


def test_radar_takes_the_same_filter_a_finding_comes_by_the_radar_search(user, contour, monkeypatch):
    radar_finding("robot", "Робот-бурильщик", "Equinor испытала робота-бурильщика.")
    # Статья сбора, которую «Отбор» взял технологией, на радаре со способом своего источника.
    _source("Канал о бурении", "telegram")
    article("Датчик утечек на трубопроводе", "Оператор поставил датчики утечек.", source="Канал о бурении")
    decide(monkeypatch, {"Датчик утечек на трубопроводе": answer(category="technology")})

    radar = "technology"
    assert _titles(user, radar) == ["Датчик утечек на трубопроводе", "Робот-бурильщик"]
    assert _titles(user, radar, collected_via="radar") == ["Робот-бурильщик"]
    assert _titles(user, radar, collected_via="telegram") == ["Датчик утечек на трубопроводе"]
    assert _titles(user, radar, collected_via=["rss", "request", "playwright", "linkedin", "material"]) == []
    summary = api_get("/api/signals/summary", user, collected_via="radar")
    assert (summary["total"], summary["matching"]) == (2, 1)


MATERIAL = "Нефтяная компания выбрала подрядчика по ГРП"


def test_colleague_material_comes_from_the_working_group_bot(user, contour, monkeypatch):
    # Материал от бота, как его шлёт бот: сигнал происхождения material, «Отбор» взял его в бизнес-ленту.
    colleague_material(monkeypatch, MATERIAL)
    _source("Лента новостей", "rss")
    feed_signal("Статья ленты", "Текст.", source="Лента новостей")

    assert _titles(user) == [MATERIAL, "Статья ленты"]
    assert _titles(user, collected_via="material") == [MATERIAL]
    assert _titles(user, collected_via="rss") == ["Статья ленты"]
    assert _titles(user, collected_via="radar") == []
    summary = api_get("/api/signals/summary", user, showcase="business", collected_via="material")
    assert (summary["total"], summary["matching"]) == (2, 1)


def test_publications_of_merged_duplicates_do_not_change_the_way_of_the_card(user):
    _source("Лента новостей", "rss")
    _source("Канал о бурении", "telegram")
    feed_signal("Контракт на бурение", "Текст.", source="Лента новостей")
    feed_signal("Перепечатка контракта", "Текст.", source="Канал о бурении")
    finding = radar_finding("contract", "Находка того же контракта", "SLB получила контракт на бурение.")
    cards = {card["title"]: card["id"] for card in api_get("/api/signals", user, showcase="business")}
    main = cards["Контракт на бурение"]
    # Перепечатка из канала и находка поиска того же события склеены с карточкой ленты: их публикации видны в ней.
    assert repository.mark_signal_merged(cards["Перепечатка контракта"], main, "перепечатка")
    assert repository.mark_signal_merged(finding, main, "то же событие")

    [card] = api_get("/api/signals", user, showcase="business", collected_via="rss")
    assert (card["id"], card["merged_count"]) == (main, 2)
    assert _titles(user, collected_via=["telegram", "radar"]) == []
    assert _titles(user, "technology", collected_via="radar") == []
    summary = api_get("/api/signals/summary", user, showcase="business", collected_via=["telegram", "radar"])
    assert (summary["total"], summary["matching"]) == (1, 0)


def test_value_outside_the_list_is_refused_not_silently_empty(user):
    api.app.dependency_overrides[api.require_user] = lambda: user
    try:
        client = TestClient(api.app)
        for path in ("/api/signals", "/api/signals/summary"):
            # Код пишется как в списке; feed: происхождение, а не способ сбора.
            for wrong in (["ftp"], ["rss", "RSS"], ["feed"]):
                response = client.get(path, params={"showcase": "business", "collected_via": wrong})
                assert response.status_code == 422, (path, wrong, response.text)
                assert "Способ сбора" in response.json()["detail"]
        assert client.get("/api/signals", params={"collected_via": ["rss", "material"]}).status_code == 200
        # Пустое значение, как у остальных фильтров: фильтра нет.
        assert client.get("/api/signals/summary", params={"collected_via": ""}).status_code == 200
    finally:
        api.app.dependency_overrides.pop(api.require_user, None)


def test_screen_gets_the_ways_and_their_labels_with_the_dictionaries(user):
    assert api_get("/api/signals/dictionaries", user)["collected_via"] == [
        {"code": "rss", "label": "RSS"},
        {"code": "request", "label": "Листинг сайта"},
        {"code": "playwright", "label": "Браузер"},
        {"code": "telegram", "label": "Telegram"},
        {"code": "linkedin", "label": "LinkedIn"},
        {"code": "radar", "label": "Поиск радара"},
        {"code": "material", "label": "Материал коллеги"},
    ]


def test_sources_screen_names_the_ways_as_the_filter_does():
    """Экран «Источники» пишет способ источника теми же словами, что фильтр «Способ сбора» витрин."""
    source = (Path(__file__).resolve().parents[1] / "frontend/src/features/sources/sourceUtils.ts").read_text(
        encoding="utf-8")
    block = source.split("const STRATEGY_LABELS", 1)[1].split("\n};", 1)[0]

    assert dict(re.findall(r'(\w+): "([^"]+)"', block)) == {code: collection_methods.METHODS[code] for code in STRATEGIES}
